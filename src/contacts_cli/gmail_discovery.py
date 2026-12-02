"""Live metadata source using the independently verified query/label request shapes."""

import json
import re

from googleapiclient.errors import HttpError

from .api import execute
from .discovery_requests import labels_request, message_request, page_request, sending_request
from .errors import SyncError
from .participant_discovery import InvalidPageToken, MissingMessage
from .participants import sending_identity


def http_failure(error):
    """Inspect only the actual HTTP cause, never a user-facing string or arbitrary 400."""
    cause = error.__cause__
    if not isinstance(cause, HttpError):
        return None, {}
    try:
        details = json.loads(cause.content).get("error", {})
    except (ValueError, TypeError, AttributeError):
        details = {}
    return cause.resp.status, details if isinstance(details, dict) else {}


def invalid_page_token(details):
    message = details.get("message", "")
    if not isinstance(message, str):
        return False
    # Conservative: Gmail must explicitly name the page token and its invalidity.
    # Generic invalidArgument/badRequest is not sufficient evidence.
    return bool(
        re.search(r"page[ _-]?token", message, re.I)
        and re.search(r"invalid|expired", message, re.I)
    )


class GmailParticipantSource:
    def __init__(self, api):
        self.gmail = api.gmail
        self.account, self.own_addresses = sending_identity(execute(sending_request(self.gmail)))

    def resolve_label(self, name):
        from .discovery_requests import exact_label

        return exact_label(execute(labels_request(self.gmail)), name)

    def list_page(self, settings, page_token):
        try:
            return execute(page_request(self.gmail, settings, page_token))
        except SyncError as exc:
            status, details = http_failure(exc)
            if page_token is not None and status == 400 and invalid_page_token(details):
                raise InvalidPageToken("Gmail rejected the saved page token.") from exc
            raise

    def read_message(self, message_id):
        try:
            return execute(message_request(self.gmail, message_id))
        except SyncError as exc:
            status, _ = http_failure(exc)
            if status == 404:
                raise MissingMessage("Gmail message no longer exists.") from exc
            raise

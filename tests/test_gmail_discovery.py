"""Live adapter errors and deadlines through actual Google client requests, offline."""

import json
from collections import deque
from types import SimpleNamespace

import httplib2
import pytest
from googleapiclient.discovery import build

from contacts_cli import api as api_module
from contacts_cli.deadline import DEADLINE, DeadlineHTTP, ReadTimeout, remaining
from contacts_cli.errors import SyncError
from contacts_cli.gmail_discovery import GmailParticipantSource
from contacts_cli.participant_discovery import InvalidPageToken, MissingMessage
from contacts_cli.participants import DiscoverySettings

from .participant_fixture import FakeDiscoveryHTTP


class FailingHTTP(FakeDiscoveryHTTP):
    def __init__(self):
        super().__init__()
        self.failures = deque()
        self.attempts = 0

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        self.attempts += 1
        if self.failures:
            status, message = self.failures.popleft()
            return httplib2.Response({"status": str(status)}), json.dumps(
                {"error": {"message": message}}
            ).encode()
        return super().request(uri, method, body, headers, **kwargs)


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    http = FailingHTTP()
    gmail = build("gmail", "v1", http=http, static_discovery=True, cache_discovery=False)
    source = GmailParticipantSource(SimpleNamespace(gmail=gmail))
    settings = DiscoverySettings(
        source.account, source.own_addresses, query=http.source.data["query"]
    )
    return source, http, settings


@pytest.mark.parametrize("message", ["Invalid pageToken", "Page token has expired"])
def test_explicit_token_rejection_is_mapped(source, message):
    api, http, settings = source
    http.failures.append((400, message))
    with pytest.raises(InvalidPageToken):
        api.list_page(settings, "old-token")


@pytest.mark.parametrize(
    "status,message,token",
    [
        (400, "Invalid query", "old-token"),
        (400, "Invalid argument", "old-token"),
        (403, "Invalid pageToken", "old-token"),
        (400, "Invalid pageToken", None),
        (401, "Expired authorization token", "old-token"),
    ],
)
def test_other_errors_do_not_restart_pagination(source, status, message, token):
    api, http, settings = source
    http.failures.append((status, message))
    with pytest.raises(SyncError) as error:
        api.list_page(settings, token)
    assert not isinstance(error.value, InvalidPageToken)


def test_missing_message_not_missing_list(source):
    api, http, settings = source
    http.failures.append((404, "Not Found"))
    with pytest.raises(MissingMessage):
        api.read_message("gone")
    http.failures.append((404, "Not Found"))
    with pytest.raises(SyncError) as error:
        api.list_page(settings, None)
    assert not isinstance(error.value, MissingMessage)


def test_actual_sdk_retries_are_bounded_for_transient_reads(source, monkeypatch):
    api, http, settings = source
    # Real SDK requests with sleep suppressed: the 500 response is transient.
    monkeypatch.setattr("googleapiclient.http.time.sleep", lambda *_: None)
    http.failures.extend([(500, "backend error")] * 4)
    start = http.attempts
    with pytest.raises(SyncError):
        api.list_page(settings, None)
    assert http.attempts - start == 4


def test_production_transport_runs_inside_shared_deadline(source, monkeypatch):
    api, http, settings = source
    wrapper = DeadlineHTTP(http)
    api.gmail._http = wrapper
    observed = []

    def execute(request, **kwargs):
        observed.append((DEADLINE.get(), remaining(), kwargs))
        raise ReadTimeout("synthetic exhausted read")

    monkeypatch.setattr(api_module, "execute_measured", execute)
    try:
        with pytest.raises(ReadTimeout):
            api.list_page(settings, None)
        assert observed[0][0][1] == 15
        assert 0 < observed[0][1] <= 15
        assert observed[0][2] == {"num_retries": 3}
        assert DEADLINE.get() is None
    finally:
        wrapper.close()

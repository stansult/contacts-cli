"""Resumable discovery coordinator against an injected read-only source.

Transport is supplied by the command. The production metadata source was independently
probed before integration; this coordinator also supports isolated offline sources.
"""

from dataclasses import dataclass
from typing import Protocol

from .core import address_key
from .errors import SyncError
from .participants import DiscoverySettings, extract_participants

LARGE_SCAN_MESSAGES = 500


class InvalidPageToken(SyncError):
    """Source positively identified an expired/invalid pagination token, not any HTTP 400."""


class MissingMessage(SyncError):
    """A queued message returned a confirmed not-found response."""


class ParticipantSource(Protocol):
    account: str

    def list_page(self, settings: DiscoverySettings, page_token: str | None) -> dict: ...
    def read_message(self, message_id: str) -> dict: ...


@dataclass(frozen=True)
class DiscoveryResult:
    scan_id: str
    reason: str
    snapshot: dict
    candidates: list[dict]
    warnings: list[dict]
    outcomes: list[dict]
    exit_code: int = 0

    @property
    def automatic_save_allowed(self):
        """Necessary discovery condition only; downstream review still owns write consent."""
        uncertain = any(x["status"] in {"pending", "unverified"} for x in self.outcomes)
        return self.reason == "complete" and self.snapshot["clean"] and not uncertain


def discover(session, source, *, event=None, pause=None, confirm_large=None, allow_large=False):
    """Resume pending messages first, then list further pages without participant exclusions.

    Source exceptions stop the run with the last transaction intact. Source adapters own
    bounded transport retries; this coordinator never retries an arbitrary read failure.
    A positively identified expired token permits one listing restart per invocation.
    """
    if address_key(source.account) != session.settings.account:
        raise SyncError("Discovery source account differs from the saved scan; no messages read.")
    event = event or (lambda *_: None)
    large_accepted, crossing_reported, restarted = allow_large, False, False
    estimate_reported = False
    initial = session.snapshot()
    event(
        "resume"
        if initial["inspected"] or initial["pending"] or initial["generation"]
        else "start",
        initial,
    )

    def result(reason, exit_code=0):
        snapshot = session.snapshot()
        event(reason, snapshot)
        return DiscoveryResult(
            session.scan_id,
            reason,
            snapshot,
            session.candidates(),
            session.warnings(),
            session.outcomes(),
            exit_code,
        )

    while True:
        try:
            snapshot = session.snapshot()
            if snapshot["complete"]:
                return result("complete")
            estimate = snapshot["estimate"]
            if estimate is not None and not estimate_reported:
                event("estimate", snapshot)
                estimate_reported = True
            if estimate is not None and estimate >= LARGE_SCAN_MESSAGES and not large_accepted:
                if confirm_large is None or not confirm_large(estimate):
                    return result("paused")
                large_accepted = True
            if (
                snapshot["inspected"] >= LARGE_SCAN_MESSAGES
                and not crossing_reported
                and not large_accepted
            ):
                event("large_actual", snapshot)
                crossing_reported = True
            message_id = session.pending()
            event("progress", snapshot)
            if message_id is not None:
                try:
                    message = source.read_message(message_id)
                except MissingMessage:
                    session.record_message(
                        message_id, [], ["Message no longer available; omitted"], missing=True
                    )
                else:
                    observations, warnings = extract_participants(
                        message, message_id, session.settings
                    )
                    session.record_message(message_id, observations, warnings)
                event("progress", session.snapshot())
                continue
            token = snapshot["cursor"]
            try:
                page = source.list_page(session.settings, token)
            except InvalidPageToken:
                if token is None or restarted:
                    raise
                session.restart_listing()
                restarted = True
                event("restart_listing", session.snapshot())
                continue
            session.enqueue_page(token, page)
        except KeyboardInterrupt:
            # The second interrupt in the pause callback escapes, releasing the session lock.
            event("interrupted", session.snapshot())
            choice = pause() if pause is not None else "exit"
            if choice == "continue":
                event("continuing", session.snapshot())
                continue
            if choice == "review":
                return result("partial")
            if choice == "exit":
                return result("paused", exit_code=130)
            raise SyncError("Invalid discovery pause choice; progress remains saved.") from None

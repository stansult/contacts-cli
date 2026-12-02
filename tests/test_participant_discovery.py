"""Coordinator outcomes with independently checked synthetic pagination and headers."""

from collections import deque
from copy import deepcopy

import pytest

from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.errors import SyncError
from contacts_cli.participant_discovery import InvalidPageToken, MissingMessage, discover
from contacts_cli.participants import DiscoverySettings

from .participant_fixture import FakeParticipantSource


@pytest.fixture
def setup_scan(tmp_path):
    source = FakeParticipantSource()
    settings = DiscoverySettings(
        source.account, tuple(source.data["own_addresses"]), query=source.data["query"]
    )
    store = DiscoveryStore(tmp_path / "scan.sqlite3")
    return store, store.create(settings), source, settings


def test_fixture_contract_is_independent(setup_scan):
    _, _, source, settings = setup_scan
    first = source.list_page(settings, None)
    assert first["nextPageToken"] == "page2" and len(first["messages"]) == 2
    second = source.list_page(settings, "page2")
    assert second["messages"][0]["id"] == "m2"  # Intentional duplicate across pages.
    assert "nextPageToken" not in second
    first["messages"].clear()
    assert len(source.list_page(settings, None)["messages"]) == 2  # Caller mutation isolated.
    assert any(x["name"] == "Cc" for x in source.read_message("m2")["payload"]["headers"])
    with pytest.raises(MissingMessage):
        source.read_message("gone")
    with pytest.raises(InvalidPageToken):
        source.list_page(settings, "expired")
    source.failures[("message", "m1")] = deque([KeyboardInterrupt()])
    with pytest.raises(KeyboardInterrupt):
        source.read_message("m1")
    assert source.read_message("m1")["id"] == "m1"


def test_complete_enumeration_reads_known_senders_with_new_recipients(setup_scan):
    store, scan, source, settings = setup_scan
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert result.reason == "complete" and result.automatic_save_allowed
    assert result.snapshot["inspected"] == 4
    addresses = [x["email"].lower() for x in result.candidates]
    assert "john@example.com" in addresses and "jane+tag@example.com" in addresses
    assert "jane.doe@example.com" in addresses and "owner@example.com" not in addresses
    assert [x for x in source.calls if x[0] == "message"] == [
        ("message", f"m{i}") for i in range(1, 5)
    ]
    assert all(call[2] == settings.query for call in source.calls if call[0] == "page")
    jane = result.candidates[0]
    assert jane["names"] == ["Jane Doe", "Different Name"] and jane["occurrences"] == 3


def test_partial_review_then_resume_skips_committed_reads(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("message", "m2")] = deque([KeyboardInterrupt()])
    with store.session(scan, settings.account) as session:
        result = discover(session, source, pause=lambda: "review")
    assert result.reason == "partial" and not result.automatic_save_allowed
    assert result.snapshot["inspected"] == 1
    calls_before = len(source.calls)
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert result.snapshot["inspected"] == 4
    assert ("message", "m1") not in source.calls[calls_before:]


def test_noninteractive_interrupt_retains_pending_and_does_not_review(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("page", None)] = deque([KeyboardInterrupt()])
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
        assert result.reason == "paused" and not result.automatic_save_allowed
        assert not result.snapshot["enumerated"]
        assert discover(session, source).snapshot["clean"]


def test_continue_after_interrupt_and_second_interrupt_escape(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("message", "m2")] = deque([KeyboardInterrupt()])
    with store.session(scan, settings.account) as session:
        assert discover(session, source, pause=lambda: "continue").snapshot["clean"]
    other = store.create(settings)
    source.failures[("message", "m1")] = deque([KeyboardInterrupt()])

    def second_interrupt():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt), store.session(other, settings.account) as session:
        discover(session, source, pause=second_interrupt)
    with store.session(other, settings.account) as session:
        assert session.pending() == "m1"


def test_expired_page_restarts_listing_without_rereading(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("page", "page2")] = deque([InvalidPageToken("expired")])
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert result.snapshot["generation"] == 1 and result.snapshot["clean"]
    assert source.calls.count(("message", "m1")) == 1
    assert source.calls.count(("page", None, settings.query, None)) == 2


def test_repeated_expiration_stops_without_looping(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("page", "page2")] = deque(
        [InvalidPageToken("expired"), InvalidPageToken("expired")]
    )
    with store.session(scan, settings.account) as session:
        with pytest.raises(InvalidPageToken):
            discover(session, source)
        assert session.snapshot()["inspected"] == 0  # Listing now precedes header inspection.
        assert not session.snapshot()["complete"]


def test_arbitrary_bad_request_is_not_treated_as_expired_page(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("page", "page2")] = deque([SyncError("HTTP 400 invalid query")])
    with store.session(scan, settings.account) as session:
        with pytest.raises(SyncError, match="invalid query"):
            discover(session, source)
        assert session.snapshot()["generation"] == 0


def test_failed_header_read_is_not_processed_and_retry_is_resumable(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("message", "m2")] = deque([SyncError("read timed out")])
    with store.session(scan, settings.account) as session:
        with pytest.raises(SyncError, match="timed out"):
            discover(session, source)
        assert session.pending() == "m2" and session.snapshot()["inspected"] == 1
        assert discover(session, source).snapshot["clean"]


def test_missing_message_is_a_gap_not_a_clean_success(setup_scan):
    store, scan, source, settings = setup_scan
    del source.messages["m2"]
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert result.snapshot["complete"] and result.snapshot["missing"] == 1
    assert not result.automatic_save_allowed
    assert result.warnings[0]["message"] == "m2"


def test_malformed_header_retains_valid_other_headers_but_requires_review(setup_scan):
    store, scan, source, settings = setup_scan
    source.messages["m2"]["payload"]["headers"][0]["value"] = "broken"
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert "john@example.com" in [x["email"] for x in result.candidates]
    assert result.snapshot["gaps"] == 1 and not result.automatic_save_allowed


@pytest.mark.parametrize(
    "allow,decision,expected",
    [
        (False, None, "paused"),
        (False, False, "paused"),
        (False, True, "complete"),
        (True, None, "complete"),
    ],
)
def test_listed_threshold_requires_consent_before_headers(
    setup_scan, monkeypatch, allow, decision, expected
):
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    store, scan, source, settings = setup_scan
    source.pages[""]["resultSizeEstimate"] = 500
    asks = []

    def confirm(estimate):
        asks.append(estimate)
        return decision

    with store.session(scan, settings.account) as session:
        result = discover(
            session, source, allow_large=allow, confirm_large=None if decision is None else confirm
        )
    assert result.reason == expected
    if expected == "paused":
        assert not any(c[0] == "message" for c in source.calls)
    if allow:
        assert asks == []


def test_low_estimate_prompts_once_before_headers(setup_scan):
    store, scan, source, settings = setup_scan
    source.pages = {
        "": {"messages": [{"id": f"x{i}"} for i in range(502)], "resultSizeEstimate": 1}
    }
    source.messages = {
        f"x{i}": {
            "id": f"x{i}",
            "payload": {"headers": [{"name": "From", "value": "a@example.com"}]},
        }
        for i in range(502)
    }
    events = []
    asks = []
    with store.session(scan, settings.account) as session:
        result = discover(
            session,
            source,
            event=lambda event, state: events.append(event),
            confirm_large=lambda count: asks.append(count) or True,
        )
    assert asks == [502]
    assert "large_actual" not in events
    assert result.snapshot["inspected"] == 502


def test_resume_completed_scan_does_no_new_reads(setup_scan):
    store, scan, source, settings = setup_scan
    with store.session(scan, settings.account) as session:
        first = discover(session, source)
    source.calls.clear()
    with store.session(scan, settings.account) as session:
        second = discover(session, source)
    assert second.candidates == first.candidates and source.calls == []


def test_wrong_source_account_does_no_reads(setup_scan):
    store, scan, source, settings = setup_scan
    source.account = "other@example.com"
    with (
        store.session(scan, settings.account) as session,
        pytest.raises(SyncError, match="account"),
    ):
        discover(session, source)
    assert source.calls == []


def test_resume_after_prior_save_rebuilds_discovery_not_writes(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("message", "m2")] = deque([KeyboardInterrupt()])
    with store.session(scan, settings.account) as session:
        discover(session, source, pause=lambda: "review")
        session.record_outcome("candidate-1", "verified", "people/c123")
        session.record_outcome("candidate-2", "unverified")
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert result.snapshot["complete"] and not result.automatic_save_allowed
    assert result.outcomes[0]["target"] == "people/c123"
    assert all(x[0] in {"page", "message"} for x in source.calls)


def test_new_mail_on_restarted_list_is_not_a_snapshot(setup_scan):
    store, scan, source, settings = setup_scan
    source.failures[("page", "page2")] = deque([SyncError("offline")])
    with store.session(scan, settings.account) as session:
        with pytest.raises(SyncError):
            discover(session, source)
    source.pages[""]["messages"].insert(0, {"id": "new"})
    source.messages["new"] = deepcopy(source.messages["m4"])
    source.messages["new"]["id"] = "new"
    source.failures[("page", "page2")] = deque([InvalidPageToken("expired")])
    with store.session(scan, settings.account) as session:
        result = discover(session, source)
    assert result.snapshot["inspected"] == 5
    assert source.calls.count(("message", "m1")) == 1

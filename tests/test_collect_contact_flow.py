"""Automatic review and saved-scan choices at the real CLI boundary."""

import re
from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.participants import DiscoverySettings, extract_participants
from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text

discovery_api = fixture_discovery_api


def partial_scan(http):
    store = DiscoveryStore()
    settings = DiscoverySettings(
        http.source.account,
        tuple(http.source.data["own_addresses"]),
        query=http.source.data["query"],
    )
    scan = store.create(settings)
    with store.session(scan, settings.account) as session:
        session.enqueue_page(None, {"messages": [{"id": "m1"}, {"id": "m2"}]})
        observations, warnings = extract_participants(http.source.messages["m1"], "m1", settings)
        session.record_message("m1", observations, warnings)
        before = deepcopy(
            (session.snapshot(), session.candidates(), session.warnings(), session.outcomes())
        )
    return store, scan, before


@pytest.mark.parametrize("choice", ["", "r", "q", {"eof": True}])
def test_open_partial_without_reading_messages(discovery_api, monkeypatch, choice):
    api, http, closed = discovery_api
    store, scan, before = partial_scan(http)
    reviewing = choice in ("", "r")
    stream, replies = terminal(monkeypatch, [choice, "q"] if reviewing else [choice])
    assert cli.main(["collect-contact", "--resume", scan]) == 0
    replies.assert_finished()
    assert len(http.calls) == 1  # Only account verification; no list/header/People calls.
    assert closed == [True] and not api.write_started
    with store.session(scan, http.source.account) as session:
        assert (
            session.snapshot(),
            session.candidates(),
            session.warnings(),
            session.outcomes(),
        ) == before
    text = screen_text(stream.getvalue())
    assert ("Choose candidates:" in text) == reviewing
    assert "Continue scanning" in text
    assert "Matching messages listed" not in text
    if reviewing:
        assert "\n\n\n" not in text
        block = re.split(
            r"\n\[\d{2}:\d{2}:\d{2}\] Choose candidates:",
            text.split("Enter = review saved participants):", 1)[1],
            maxsplit=1,
        )[0]
        assert len(re.findall(r"\[\d{2}:\d{2}:\d{2}\]", block)) == 1
        assert block.count("Contact saving coming soon.") == 1


def test_continue_partial_retains_workload_gate(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, scan, before = partial_scan(http)
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 2)
    stream, replies = terminal(monkeypatch, ["c", "q"])
    assert cli.main(["collect-contact", "--resume", scan]) == 0
    replies.assert_finished()
    assert len(http.calls) == 1
    assert "Reading these messages may take a while" in screen_text(stream.getvalue())
    with store.session(scan, http.source.account) as session:
        assert session.snapshot() == before[0]


@pytest.mark.parametrize(
    "source,value", [("search", "from:example.com"), ("label", "Example/People")]
)
def test_new_scan_enters_review_automatically(discovery_api, monkeypatch, source, value):
    if source == "search":
        value = discovery_api[1].source.data["query"]
    stream, replies = terminal(monkeypatch, ["q"])
    assert cli.main(["collect-contact", "--" + source, value]) == 0
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Choose candidates:" in text
    assert text.count("Contact saving coming soon.") == 1
    assert "Discovery only:" not in text
    assert "no contacts will be created" not in text


def test_bare_command_shows_short_usage_without_access(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("bare command connected"))
    assert cli.main(["collect-contact"]) == 2
    text = capsys.readouterr().out
    assert "--search" in text and "--label" in text and "--resume" in text
    assert "--exclude" not in text and len(text.splitlines()) < 12
    assert not (tmp_path / ".contacts-cli").exists()


def test_continue_reads_only_pending_message_then_reviews(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, scan, _ = partial_scan(http)
    stream, replies = terminal(monkeypatch, ["bad", "c", "q"])
    assert cli.main(["collect-contact", "--resume", scan]) == 0
    replies.assert_finished()
    assert len(http.calls) == 2  # Identity and the one pending message.
    assert "/messages/m2?" in http.calls[-1]
    with store.session(scan, http.source.account) as session:
        assert session.snapshot()["complete"]
        assert session.snapshot()["inspected"] == 2
    text = screen_text(stream.getvalue())
    assert "Choose r, c, q." in text
    assert "Choose candidates:" in text


def test_partial_picker_defaults_to_review(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, scan, before = partial_scan(http)
    stream, replies = terminal(monkeypatch, ["1", "", "q"])
    assert cli.main(["collect-contact", "--resume"]) == 0
    replies.assert_finished()
    assert len(http.calls) == 1
    with store.session(scan, http.source.account) as session:
        assert session.snapshot() == before[0]
    assert "Discovery is incomplete; these are saved participants." in screen_text(
        stream.getvalue()
    )


def test_partial_choice_interrupt_releases_lock(discovery_api, monkeypatch):
    _, http, closed = discovery_api
    store, scan, before = partial_scan(http)
    terminal(monkeypatch, [])

    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    assert cli.main(["collect-contact", "--resume", scan]) == 130
    assert len(http.calls) == 1 and closed == [True]
    with store.session(scan, http.source.account) as session:
        assert session.snapshot() == before[0]


def test_removed_review_flag_is_not_an_alias(monkeypatch):
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("obsolete option connected"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["collect-contact", "--search", "from:example.com", "--review"])
    assert exc.value.code == 2

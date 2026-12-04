"""Offer existing discovery without silently reusing stale mailbox results."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from contacts_cli import cli
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.participants import DiscoverySettings
from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text

discovery_api = fixture_discovery_api


def settings(http, **changes):
    return DiscoverySettings(
        http.source.account,
        tuple(http.source.data["own_addresses"]),
        query=http.source.data["query"],
        **changes,
    )


def seed(http, *, complete=True, updated=100, config=None):
    store = DiscoveryStore()
    config = config or settings(http)
    scan = store.create(config)
    if complete:
        with store.session(scan, config.account) as session:
            session.enqueue_page(None, {"messages": []})
    with store.transaction() as db:
        db.execute("UPDATE scans SET updated=? WHERE id=?", (updated, scan))
    return store, scan


def test_matching_scan_cancel_does_not_create_or_read_messages(discovery_api, monkeypatch):
    _, http, closed = discovery_api
    store, _ = seed(http)
    before = store.list_scans()
    stream, answers = terminal(monkeypatch, ["q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert "A saved scan matches this search" in text
    assert store.list_scans() == before
    assert len(http.calls) == 1 and closed == [True]


def test_matching_contract(discovery_api):
    from contacts_cli.scan_reuse import matching_scans

    _, http, _ = discovery_api
    store, same = seed(http)
    base = settings(http)
    for other in [
        replace(base, query=base.query + " "),
        replace(base, account="other@example.com", own_addresses=("other@example.com",)),
        replace(base, own_addresses=(base.account, "another@example.com")),
        replace(base, exclusions=("skip@example.com",)),
        replace(base, exclude_other=True),
    ]:
        seed(http, config=other)
    assert [r["id"] for r in matching_scans(store, base)] == [same]


@pytest.mark.parametrize("year,expected", [(2026, "December 2"), (2027, "December 2, 2026")])
def test_scan_date_includes_year_only_when_different(year, expected):
    from contacts_cli.scan_reuse import scan_date

    stamp = datetime(2026, 12, 2, 12, tzinfo=UTC).timestamp()
    assert scan_date(stamp, now=datetime(year, 12, 3, tzinfo=UTC)) == expected


@pytest.mark.parametrize("complete", [True, False])
def test_review_saved_never_lists_messages_or_creates_scan(discovery_api, monkeypatch, complete):
    _, http, _ = discovery_api
    store, scan = seed(http, complete=complete)
    before = store.list_scans()
    stream, answers = terminal(monkeypatch, ["r"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert f"Saved scan: {scan}" in text
    assert "Choose an option (Enter = review saved participants)" not in text
    assert store.list_scans() == before and len(http.calls) == 1
    assert ("Continue scanning" in text) == (not complete)


@pytest.mark.parametrize("choice", ["n", ""])
def test_start_fresh_preserves_old_scan(discovery_api, monkeypatch, choice):
    _, http, _ = discovery_api
    store, scan = seed(http)
    before = store.list_scans()[0]
    stream, answers = terminal(monkeypatch, [choice, "q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    rows = store.list_scans()
    assert len(rows) == 2
    assert next(r for r in rows if r["id"] == scan) == before
    assert any("/messages/" in call for call in http.calls)
    assert "Starting participant discovery" in screen_text(stream.getvalue())


def test_continue_incomplete_reuses_id_without_second_prompt(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, scan = seed(http, complete=False)
    stream, answers = terminal(monkeypatch, ["c", "q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    assert len(store.list_scans()) == 1 and store.list_scans()[0]["id"] == scan
    assert store.list_scans()[0]["inspected"] > 0
    assert "Enter = review saved participants" not in screen_text(stream.getvalue())


@pytest.mark.parametrize("choice", ["q", {"eof": True}])
def test_prompt_cancel_or_eof_preserves_scan(discovery_api, monkeypatch, choice):
    _, http, _ = discovery_api
    store, _ = seed(http)
    before = store.list_scans()
    _, answers = terminal(monkeypatch, [choice])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    assert store.list_scans() == before and len(http.calls) == 1


def test_noninteractive_always_starts_fresh(discovery_api, capsys):
    _, http, _ = discovery_api
    store, _ = seed(http)
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    assert len(store.list_scans()) == 2
    assert "A saved scan matches" not in capsys.readouterr().out


def test_latest_match_and_filtered_older_picker(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, older = seed(http, updated=100)
    _, latest = seed(http, updated=200)
    _, unrelated = seed(http, updated=300, config=replace(settings(http), query="unrelated"))
    stream, answers = terminal(monkeypatch, ["o", "2", "r"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.index(latest) < text.index(older)
    assert unrelated not in text and f"Saved scan: {older}" in text
    assert len(store.list_scans()) == 3 and len(http.calls) == 1


def test_label_matches_resolved_id_even_after_rename(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    config = replace(settings(http), query=None, label_id="Label_1", label_name="Previous name")
    store, scan = seed(http, config=config)
    stream, answers = terminal(monkeypatch, ["r"])
    assert cli.main(["collect-contact", "--label", "Example/People"]) == 0
    answers.assert_finished()
    assert f"Saved scan: {scan}" in screen_text(stream.getvalue())
    assert len(store.list_scans()) == 1
    assert not any("/messages" in call for call in http.calls)


def test_exclusion_sets_are_normalized(discovery_api):
    from contacts_cli.scan_reuse import matching_scans

    _, http, _ = discovery_api
    base = replace(settings(http), exclusions=("A@EXAMPLE.COM", "*@OTHER.COM", "a@example.com"))
    store, scan = seed(http, config=base)
    equivalent = replace(base, exclusions=("*@other.com", "a@example.com"))
    assert [r["id"] for r in matching_scans(store, equivalent)] == [scan]


def test_local_year_boundary():
    from datetime import timedelta, timezone

    from contacts_cli.scan_reuse import scan_date

    local = timezone(timedelta(hours=-8))
    stamp = datetime(2027, 1, 1, 1, tzinfo=UTC).timestamp()
    assert scan_date(stamp, now=datetime(2027, 1, 1, 10, tzinfo=local)) == "December 31, 2026"


def test_invalid_completed_continue_reprompts(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, _ = seed(http)
    stream, answers = terminal(monkeypatch, ["c", "q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    assert "Choose r, n, q." in screen_text(stream.getvalue())
    assert len(store.list_scans()) == 1 and len(http.calls) == 1


def test_review_populated_scan_preserves_results_and_only_checks_account(
    discovery_api, monkeypatch
):
    _, http, _ = discovery_api
    command = ["collect-contact", "--search", http.source.data["query"]]
    assert cli.main(command) == 0
    store = DiscoveryStore()
    before = store.list_scans()
    prior_calls = len(http.calls)
    stream, answers = terminal(monkeypatch, ["r", "q"])
    assert cli.main(command) == 0
    answers.assert_finished()
    assert "7 candidates" in screen_text(stream.getvalue())
    assert store.list_scans() == before and len(http.calls) == prior_calls + 1


def test_apply_does_not_choose_a_saved_scan_automatically(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, _ = seed(http)
    _, answers = terminal(monkeypatch, ["q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"], "--apply"]) == 0
    answers.assert_finished()
    assert len(store.list_scans()) == 1 and len(http.calls) == 1


def test_other_picker_cancel_stops_without_scan_mutation(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, _ = seed(http)
    seed(http)
    before = store.list_scans()
    stream, answers = terminal(monkeypatch, ["o", "q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    assert store.list_scans() == before and len(http.calls) == 1
    assert screen_text(stream.getvalue()).count("Cancelled;") == 1


@pytest.mark.parametrize("columns,lines", [(38, 12), (90, 24), (140, 65)])
def test_matching_picker_view_preserves_all_matching_ids(
    discovery_api, monkeypatch, columns, lines
):
    import os

    from tests.transcript_capture import save_capture

    _, http, _ = discovery_api
    store, _ = seed(http, complete=False)
    for i in range(11):
        seed(http, complete=i % 2 == 0, updated=i + 200)
    before = store.list_scans()
    stream, answers = terminal(monkeypatch, ["o", "q"] if lines == 65 else ["o", "v", "q"])
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert all(row["id"] in text for row in before)
    assert store.list_scans() == before and len(http.calls) == 1
    save_capture(
        os.environ.get("CONTACTS_CLI_SCAN_REUSE_TRANSCRIPTS"),
        f"matches-{columns}-{lines}",
        text,
        {},
    )


def test_seed_fixture_and_latest_order(discovery_api):
    from contacts_cli.collect_contact import scan_complete
    from contacts_cli.scan_reuse import matching_scans

    _, http, _ = discovery_api
    store, old = seed(http, complete=False, updated=200)
    _, new = seed(http, complete=True, updated=300)
    rows = matching_scans(store, settings(http))
    assert [r["id"] for r in rows] == [new, old]
    assert scan_complete(rows[0]) and not scan_complete(rows[1])
    assert all(r["inspected"] == r["candidates"] == 0 for r in rows)


def test_summary_singular_omissions_and_one_timestamp(monkeypatch):
    import re

    from contacts_cli.scan_reuse import offer_scan

    row = {
        "id": "a" * 32,
        "inspected": 1,
        "candidates": 1,
        "gaps": 1,
        "updated": datetime(2026, 12, 2, 12, tzinfo=UTC).timestamp(),
    }
    stream, answers = terminal(monkeypatch, ["q"])
    from contacts_cli.output import OperationalOutput

    with OperationalOutput():
        selected, action = offer_scan(
            [row], lambda _: pytest.fail("unoffered picker"), lambda _: False
        )
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert selected == row and action == "q"
    assert "1 message inspected; 1 candidate; incomplete; last updated" in text
    assert "Omissions were recorded" in text
    assert len(re.findall(r"\[\d{2}:\d{2}:\d{2}\]", text)) == 1


def test_no_matching_settings_starts_without_reuse_prompt(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store, _ = seed(http, config=replace(settings(http), exclusions=("skip@example.com",)))
    stream, answers = terminal(monkeypatch, ["q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    answers.assert_finished()
    assert len(store.list_scans()) == 2
    assert "A saved scan matches" not in screen_text(stream.getvalue())

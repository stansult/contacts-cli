"""Local scan selection precedes authorization; exercise real CLI and saved records."""

import os
import sys
from pathlib import Path

import pytest

from contacts_cli import cli
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.participants import DiscoverySettings
from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.transcript_capture import Answers, TranscriptStream, save_capture, screen_text

discovery_api = fixture_discovery_api


def saved_scan(store, name, updated, *, complete=False, account="owner@example.com"):
    scan = store.create(DiscoverySettings(account, (account,), query=name))
    if complete:
        with store.session(scan, account) as session:
            session.enqueue_page(None, {"messages": []})
    with store.transaction() as db:
        db.execute("UPDATE scans SET updated=? WHERE id=?", (1700000000 + updated * 3600, scan))
    return scan


def terminal(monkeypatch, answers):
    stream = TranscriptStream()
    for key in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, key, stream)
    replies = Answers(stream, answers)
    monkeypatch.setattr("builtins.input", replies)
    monkeypatch.setenv("COLUMNS", "90")
    monkeypatch.setenv("LINES", "24")
    return stream, replies


def test_picker_orders_groups_and_uses_continuous_numbers(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    store = DiscoveryStore()
    old = saved_scan(store, "old incomplete", 10)
    done = saved_scan(store, "recent complete", 50, complete=True)
    new = saved_scan(store, "new incomplete", 20)
    saved_scan(store, "old complete", 5, complete=True)
    stream, answers = terminal(monkeypatch, ["", "all", "1-2", "0", "3"])
    assert cli.main(["collect-contact", "--resume"]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.index(new) < text.index(old) < text.index(done)
    assert f"  3. {done}" in text
    assert "Incomplete scans" in text and "Completed scans — view saved results" in text
    assert "Choose one scan number" in text
    assert "This scan is complete. Showing saved results" in text
    assert len(http.calls) == 1  # Identity only; no message or contact reads.
    save_capture(os.environ.get("CONTACTS_CLI_PICKER_TRANSCRIPTS"), "mixed-selection", text, {})


@pytest.mark.parametrize("answers", [["q"], [{"eof": True}]])
def test_picker_cancel_never_connects(tmp_path, monkeypatch, answers):
    monkeypatch.chdir(tmp_path)
    store = DiscoveryStore()
    saved_scan(store, "saved", 1)
    before = store.list_scans()
    stream, replies = terminal(monkeypatch, answers)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("cancel connected"))
    assert cli.main(["collect-contact", "--resume"]) == 0
    replies.assert_finished()
    assert "Cancelled" in screen_text(stream.getvalue())
    assert store.list_scans() == before


def test_picker_empty_is_local_and_creates_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stream, replies = terminal(monkeypatch, [])
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("empty picker connected"))
    assert cli.main(["collect-contact", "--resume"]) == 0
    assert "No saved discovery scans" in screen_text(stream.getvalue())
    assert not Path(".contacts-cli/scans").exists()
    replies.assert_finished()


def test_noninteractive_picker_requires_id_before_access(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("noninteractive picker connected"))
    assert cli.main(["collect-contact", "--resume"]) == 1
    assert "--resume SCAN_ID" in capsys.readouterr().err
    assert not Path(".contacts-cli/scans").exists()


@pytest.mark.parametrize("extra", [["--exclude", "x@example.com"], ["--resume"], ["--search", "x"]])
def test_picker_invalid_combinations_are_preflight(tmp_path, monkeypatch, extra):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("invalid picker connected"))
    with pytest.raises(SystemExit) as error:
        result = cli.main(["collect-contact", "--resume", *extra])
        raise SystemExit(result)
    assert error.value.code in {1, 2}


def test_picker_pages_keep_numbers_and_cancel_locally(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = DiscoveryStore(tmp_path / "custom.sqlite3")
    for i in range(12):
        saved_scan(store, f"synthetic scan {i}", i, complete=i < 4)
    stream, answers = terminal(monkeypatch, [{"pages": "all"}, "v", "q"])
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("viewer connected"))
    assert cli.main(["collect-contact", "--resume", "--scan-store", str(store.path)]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Page 1 of" in text and "  12." in text
    assert text.count("Choose one scan number") >= 3
    assert "Choose one scan number (q = cancel; no default): Choose one" not in text
    save_capture(os.environ.get("CONTACTS_CLI_PICKER_TRANSCRIPTS"), "pages-full-cancel", text, {})


def test_single_scan_does_not_choose_itself(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved_scan(DiscoveryStore(), "one scan", 1)
    stream, answers = terminal(monkeypatch, ["", "q"])
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("default selection connected"))
    assert cli.main(["collect-contact", "--resume"]) == 0
    answers.assert_finished()
    assert "Enter has no default" in screen_text(stream.getvalue())


def test_picker_selected_incomplete_scan_resumes_normally(discovery_api, monkeypatch):
    _, http, closed = discovery_api
    scan = saved_scan(DiscoveryStore(), http.source.data["query"], 1)
    stream, answers = terminal(
        monkeypatch, ["1", "c", "q"]
    )  # continue discovery, then close candidate review
    assert cli.main(["collect-contact", "--resume"]) == 0
    answers.assert_finished()
    with DiscoveryStore().session(scan, http.source.account) as session:
        assert session.snapshot()["inspected"] == 4
        assert session.snapshot()["complete"]
    assert closed == [True]
    text = screen_text(stream.getvalue())
    assert "Discovery finished: 4 messages inspected." in text
    assert text.count("Incomplete scans:") == 1


def test_picker_wrong_account_still_blocks_message_reads(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    saved_scan(DiscoveryStore(), "wrong account", 1, account="other@example.com")
    stream, answers = terminal(monkeypatch, ["1"])
    assert cli.main(["collect-contact", "--resume"]) == 1
    assert len(http.calls) == 1
    assert "different Gmail account" in screen_text(stream.getvalue())
    answers.assert_finished()


def test_picker_ctrl_c_exits_without_connecting(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved_scan(DiscoveryStore(), "saved", 1)
    terminal(monkeypatch, [])

    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("interrupt connected"))
    assert cli.main(["collect-contact", "--resume"]) == 130


def test_picker_fixture_completion_and_timestamp_contract(tmp_path):
    store = DiscoveryStore(tmp_path / "scans.sqlite3")
    incomplete = saved_scan(store, "pending", 1)
    complete = saved_scan(store, "finished", 2, complete=True)
    rows = {row["id"]: row for row in store.list_scans()}
    assert rows[complete]["updated"] > rows[incomplete]["updated"]
    for scan, expected in ((incomplete, False), (complete, True)):
        with store.session(scan, "owner@example.com") as session:
            assert session.snapshot()["complete"] == expected
            assert session.snapshot()["inspected"] == 0


def test_picker_combined_height_exposes_pages_and_avoids_repetition(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = DiscoveryStore()
    for i in range(8):
        saved_scan(store, f"scan {i}", i, complete=i >= 3)
    stream, answers = terminal(monkeypatch, [{"pages": "all"}, "q"])
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("viewer connected"))
    assert cli.main(["collect-contact", "--resume"]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    initial = text.split("Choose one scan number", 1)[0]
    assert "  p   View pages" in initial
    assert len(initial.splitlines()) <= 24
    assert initial.count("Account: owner@example.com") == 1
    assert "— incomplete" not in text and "— complete" not in text
    assert "Page 2 of" in text and "  8." in text
    save_capture(os.environ.get("CONTACTS_CLI_PICKER_TRANSCRIPTS"), "combined-height", text, {})


def test_small_picker_has_one_account_and_no_redundant_status(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = DiscoveryStore()
    saved_scan(store, "unfinished", 1)
    saved_scan(store, "finished", 2, complete=True)
    stream, answers = terminal(monkeypatch, ["q"])
    assert cli.main(["collect-contact", "--resume"]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("Account: owner@example.com") == 1
    assert "— incomplete" not in text and "— complete" not in text
    assert "View pages" not in text


def test_observed_name_overflow_uses_singular(monkeypatch):
    from types import SimpleNamespace

    from contacts_cli.discovery_ui import show_discovered_candidates

    stream, _ = terminal(monkeypatch, [])
    show_discovered_candidates(
        SimpleNamespace(
            candidates=[{"number": 1, "email": "person@example.com", "names": ["A", "B", "C"]}],
            snapshot={"clean": True},
        )
    )
    text = screen_text(stream.getvalue())
    assert "1 more name" in text and "1 more names" not in text


@pytest.mark.parametrize(
    "columns,lines,long_query,paged,visible_per_group",
    [
        (100, 24, False, True, 1),
        (120, 40, False, False, None),
        (160, 65, False, False, None),
        (45, 24, True, True, 1),
        (60, 40, True, True, 1),
        (100, 65, True, False, None),
    ],
)
def test_picker_geometry_counts_real_scans(
    tmp_path, monkeypatch, columns, lines, long_query, paged, visible_per_group
):
    import re

    monkeypatch.chdir(tmp_path)
    store = DiscoveryStore()
    scans = []
    for i in range(8):
        query = f"scan {i}" + (" OR from:company.example.com" * 5 if long_query else "")
        scans.append(saved_scan(store, query, i, complete=i >= 3))
    stream, answers = terminal(monkeypatch, [{"pages": "all"}, "v", "q"] if paged else ["q"])
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("picker connected"))
    assert cli.main(["collect-contact", "--resume"]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    initial = text.split("Choose one scan number", 1)[0]
    assert "Incomplete scans: 3 scans" in initial
    assert "Completed scans — view saved results: 5 scans" in initial
    assert ("  p   View pages" in initial) == paged
    blocks = initial.split("Incomplete scans: 3 scans", 1)[1].split(
        "Completed scans — view saved results: 5 scans", 1
    )
    for block, total in zip(blocks, (3, 5), strict=True):
        visible = len(re.findall(r"^\s+\d+\. [0-9a-f]{32}$", block, re.M))
        hidden = sum(int(n) for n in re.findall(r"… (\d+) more scans?", block))
        assert visible + hidden == total
        assert visible == (visible_per_group or total)
    for scan in scans:
        assert scan in text  # pages/full view never lose hidden entries
    save_capture(
        os.environ.get("CONTACTS_CLI_PICKER_TRANSCRIPTS"),
        f"geometry-{columns}-{lines}-{long_query}",
        text,
        {},
    )

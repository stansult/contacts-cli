"""Live-discovered presentation and workload regressions; no account access."""

import shlex
import sys
from copy import deepcopy
from types import SimpleNamespace

import pytest

from contacts_cli import discovery_ui, progress
from contacts_cli.collect_contact import local_command
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.participant_discovery import discover
from contacts_cli.participants import DiscoverySettings
from tests.participant_fixture import FakeParticipantSource


def source_with_messages(total, *, estimate=201):
    source = FakeParticipantSource()
    source.pages = {}
    source.messages = {}
    for start in range(0, max(total, 1), 100):
        page = {
            "messages": [{"id": f"m{i}"} for i in range(start, min(total, start + 100))],
            "resultSizeEstimate": estimate,
        }
        if start + 100 < total:
            page["nextPageToken"] = str(start + 100)
        source.pages[str(start) if start else ""] = page
    for i in range(total):
        source.messages[f"m{i}"] = {
            "id": f"m{i}",
            "payload": {"headers": [{"name": "From", "value": f"Person {i} <shared@example.com>"}]},
        }
    return source


def session_setup(tmp_path, source):
    store = DiscoveryStore(tmp_path / "store with spaces.sqlite3")
    settings = DiscoverySettings(source.account, (source.account,), query="example.com")
    scan = store.create(settings)
    return store, scan, settings


def test_count_fixture_has_actual_pages_and_headers():
    source = source_with_messages(601)
    ids = [x["id"] for p in source.pages.values() for x in p["messages"]]
    assert len(source.pages) == 7 and len(ids) == len(set(ids)) == 601
    assert len(source.pages[""]["messages"]) == 100
    assert source.pages[""]["resultSizeEstimate"] == 201
    assert "nextPageToken" not in source.pages["600"]
    assert set(ids) == set(source.messages)


@pytest.mark.parametrize("total", [500, 601])
def test_precount_finds_real_threshold_before_any_headers(tmp_path, total):
    source = source_with_messages(total)
    store, scan, settings = session_setup(tmp_path, source)
    asks = []
    with store.session(scan, settings.account) as session:
        result = discover(session, source, confirm_large=lambda n: asks.append(n) or False)
        assert result.reason == "paused"
        assert result.snapshot["listed"] == 500 and result.snapshot["inspected"] == 0
    assert asks == [500]
    assert [c[0] for c in source.calls] == ["page"] * 5


def test_small_count_ignores_overestimate_and_preserves_queue(tmp_path):
    source = source_with_messages(7, estimate=10000)
    store, scan, settings = session_setup(tmp_path, source)
    events = []
    with store.session(scan, settings.account) as session:
        result = discover(
            session,
            source,
            confirm_large=lambda _: pytest.fail("small scan prompt"),
            event=lambda kind, state: events.append((kind, deepcopy(state))),
        )
    assert result.snapshot["inspected"] == 7
    assert any(k == "workload" and s["listed"] == 7 and s["enumerated"] for k, s in events)
    assert not any(k in {"estimate", "large_actual"} for k, _ in events)


def test_counted_ids_survive_decline_resume_without_relisting(tmp_path):
    source = source_with_messages(501)
    store, scan, settings = session_setup(tmp_path, source)
    with store.session(scan, settings.account) as session:
        discover(session, source, confirm_large=lambda _: False)
    before = len(source.calls)
    with store.session(scan, settings.account) as session:
        result = discover(session, source, confirm_large=lambda _: True)
    assert result.snapshot["inspected"] == 501
    assert source.calls[before][0] == "message"
    assert len([c for c in source.calls if c[0] == "page"]) == 6
    assert len([c for c in source.calls if c[0] == "message"]) == 501


def test_completed_scan_output_and_singular(tmp_path, capsys):
    source = source_with_messages(1)
    store, scan, settings = session_setup(tmp_path, source)
    with store.session(scan, settings.account) as session:
        discovery_ui.review_discovery(session, source, interactive=False)
    assert "Discovery finished: 1 message inspected." in capsys.readouterr().out
    source.calls.clear()
    with store.session(scan, settings.account) as session:
        discovery_ui.review_discovery(session, source, interactive=False)
    text = capsys.readouterr().out
    assert "This scan is complete. Showing saved results; no messages reread." in text
    assert "Saved results: 1 message inspected." in text
    assert "Resuming discovery" not in text and "Discovery finished" not in text
    assert source.calls == []


def test_partial_review_has_progress_and_duration_without_resume_command(
    tmp_path, capsys, monkeypatch
):
    source = source_with_messages(3)
    store, scan, settings = session_setup(tmp_path, source)
    now = [0.0]
    init = progress.StageProgress.__init__
    monkeypatch.setattr(
        progress.StageProgress,
        "__init__",
        lambda self, *a, **kw: init(self, *a, clock=lambda: now[0], background=False, **kw),
    )
    original = source.read_message

    def read(message_id):
        if message_id == "m1":
            now[0] = 62.7
            raise KeyboardInterrupt
        return original(message_id)

    source.read_message = read
    monkeypatch.setattr(discovery_ui, "_choice", lambda *args: "r")
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source, interactive=True)
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert result.reason == "partial"
    assert "Discovery paused: 1 message inspected; 1 unique candidate (took" in text
    assert "took 1m 2.7s" in text
    assert "Resume:" not in text and "--scan-store" not in text


@pytest.mark.parametrize("mixed", [False, True])
def test_scan_accounts_are_shared_only_when_equal(tmp_path, capsys, mixed):
    store = DiscoveryStore(tmp_path / "scans.sqlite3")
    for account in ["a@example.com", "b@example.com" if mixed else "a@example.com"]:
        store.create(DiscoverySettings(account, (account,), query="example.com"))
    local_command(SimpleNamespace(list_scans=True), store)
    text = capsys.readouterr().out
    assert text.count("Account:") == (2 if mixed else 1)
    if mixed:
        assert "a@example.com" in text and "b@example.com" in text


@pytest.mark.parametrize("mode", ["repository", "installed"])
def test_resume_command_is_executable_and_quoted(tmp_path, monkeypatch, mode):
    from contacts_cli import collect_contact

    root = tmp_path / "some directory"
    root.mkdir()
    launcher = root / "contacts-cli"
    launcher.write_text("#!/bin/sh\n")
    monkeypatch.setattr(sys, "argv", [str(launcher)])
    monkeypatch.setattr(
        collect_contact, "repository_launcher", lambda: launcher if mode == "repository" else None
    )
    source = source_with_messages(1)
    store, scan, settings = session_setup(tmp_path, source)
    with store.session(scan, settings.account) as session:
        command = discovery_ui.resume_command(
            session, invocation=collect_contact.command_invocation()
        )
    words = shlex.split(command)
    assert words[0] == str(launcher.resolve())
    assert words[1:] == [
        "collect-contact",
        "--resume",
        scan,
        "--scan-store",
        str(store.path.resolve()),
    ]


def test_observed_names_preview_and_detail_pages(tmp_path, monkeypatch):
    from contacts_cli.list_view import ListViews
    from tests.transcript_capture import TranscriptStream, screen_text

    names = [f"Person {i:03d} with a deliberately long observed display name" for i in range(180)]
    result = SimpleNamespace(
        snapshot={"clean": True},
        candidates=[{"number": 1, "email": "notifications@example.com", "names": names}],
    )
    stream = TranscriptStream()
    for key in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, key, stream)
    monkeypatch.setenv("COLUMNS", "60")
    monkeypatch.setenv("LINES", "16")

    def answer():
        text = screen_text(stream.getvalue())
        prompt = text.splitlines()[-1]
        if "Choose" in prompt:
            return "n 1" if "Page 1 of" not in text else "q"
        return "" if "Enter/q" in prompt else "n"

    monkeypatch.setattr("builtins.input", answer)
    with ListViews():
        discovery_ui.show_discovered_candidates(result)
        initial = screen_text(stream.getvalue())
        assert len(initial.splitlines()) < 12
        assert "Observed names:" in initial and "178 more names" in initial
        assert "Person 179" not in initial and "multiple names to review" not in initial
        discovery_ui.review_observed_names(result)
    text = screen_text(stream.getvalue())
    assert "Person 179" in text
    assert "Page 1 of" in text
    assert all(len(line) <= 59 for line in text.splitlines() if "Person " in line)
    assert result.candidates[0]["names"] == names


def test_precount_page_budget_requires_consent_without_reading_headers(tmp_path):
    source = source_with_messages(1)
    source.pages = {
        str(i) if i else "": {"messages": [{"id": "m0"}], "nextPageToken": str(i + 1)}
        for i in range(12)
    }
    store, scan, settings = session_setup(tmp_path, source)
    asks = []
    with store.session(scan, settings.account) as session:
        result = discover(session, source, confirm_large=lambda n: asks.append(n) or False)
    assert result.reason == "paused" and result.snapshot["listed"] == 1
    assert asks == [1]
    assert [call[0] for call in source.calls] == ["page"] * 10


def test_interrupted_count_resumes_saved_cursor_before_headers(tmp_path):
    from collections import deque

    source = source_with_messages(201)
    source.failures[("page", "100")] = deque([KeyboardInterrupt()])
    store, scan, settings = session_setup(tmp_path, source)
    with store.session(scan, settings.account) as session:
        paused = discover(session, source)
    assert paused.snapshot["listed"] == 100 and paused.snapshot["inspected"] == 0
    before = len(source.calls)
    with store.session(scan, settings.account) as session:
        completed = discover(session, source)
    assert source.calls[before][:2] == ("page", "100")
    assert completed.snapshot["inspected"] == 201
    assert len([c for c in source.calls if c == ("message", "m0")]) == 1


def test_unknown_workload_noninteractive_requires_explicit_consent(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("contacts_cli.participant_discovery.PRECOUNT_MAX_PAGES", 1)
    source = source_with_messages(201)
    store, scan, settings = session_setup(tmp_path, source)
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source, interactive=False)
    assert result.exit_code == 1 and result.snapshot["inspected"] == 0
    assert "--allow-large-scan" in capsys.readouterr().out
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source, interactive=False, allow_large=True)
    assert result.snapshot["inspected"] == 201


def test_empty_scan_reports_zero_without_consent(tmp_path, capsys):
    source = source_with_messages(0)
    store, scan, settings = session_setup(tmp_path, source)
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source, interactive=False)
    assert result.reason == "complete" and result.snapshot["inspected"] == 0
    assert "Matching messages listed: 0" in capsys.readouterr().out


def test_redirected_names_are_not_truncated(capsys):
    names = [f"Observed name {i}" for i in range(180)]
    result = SimpleNamespace(
        snapshot={"clean": True},
        candidates=[{"number": 1, "email": "shared@example.com", "names": names}],
    )
    discovery_ui.show_discovered_candidates(result)
    text = capsys.readouterr().out
    assert all(name in text for name in names)
    assert "more names" not in text

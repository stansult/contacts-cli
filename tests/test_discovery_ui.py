"""Offline discovery interactions, not the future contact review/save workflow."""

import json
import os
import sys
from collections import deque
from datetime import datetime
from pathlib import Path

import pytest

from contacts_cli import discovery_ui, output, progress
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.errors import SyncError
from contacts_cli.participants import DiscoverySettings

from .participant_fixture import FakeParticipantSource
from .transcript_capture import Answers, TranscriptStream, save_capture, screen_text

CASES = json.loads(
    Path(__file__).with_name("fixtures").joinpath("discovery-review.json").read_text()
)


def new_scan(tmp_path):
    source = FakeParticipantSource()
    settings = DiscoverySettings(
        source.account, tuple(source.data["own_addresses"]), query=source.data["query"]
    )
    store = DiscoveryStore(tmp_path / "discovery.sqlite3")
    return store, store.create(settings), settings, source


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_discovery_transcript(case, tmp_path, monkeypatch):
    store, scan, settings, source = new_scan(tmp_path)
    if case.get("interrupt"):
        source.failures[("message", case["interrupt"])] = deque([KeyboardInterrupt()])
    if case.get("large"):
        monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    if case.get("malformed"):
        source.messages["m2"]["payload"]["headers"][0]["value"] = "broken"
    stream = TranscriptStream()
    for name in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, name, stream)
    answers = Answers(stream, case["answers"])
    monkeypatch.setattr("builtins.input", answers)
    monkeypatch.setattr(
        output, "local_now", lambda: datetime.fromisoformat("2000-01-01T12:00:00+00:00")
    )
    init = progress.StageProgress.__init__

    def no_background(self, *args, **kwargs):
        init(self, *args, **kwargs, background=False)

    monkeypatch.setattr(progress.StageProgress, "__init__", no_background)
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source)
        if result.reason != "paused":
            discovery_ui.show_discovered_candidates(result)
    answers.assert_finished()
    assert result.reason == case["reason"]
    assert result.snapshot["inspected"] == case["inspected"]
    text = screen_text(stream.getvalue())
    assert "saved and verified" not in text.lower()
    if case.get("malformed"):
        assert "gaps" in text and not result.automatic_save_allowed
    if result.reason == "paused":
        assert f"collect-contact --resume {scan}" in text
    if result.reason == "partial":
        assert "incomplete" in text and not result.automatic_save_allowed
    assert all(c[0] in {"page", "message"} for c in source.calls)
    save_capture(
        os.environ.get("CONTACTS_CLI_DISCOVERY_TRANSCRIPTS"),
        case["id"],
        stream.getvalue().replace(scan, "<scan-id>"),
        {
            "scenario": case,
            "snapshot": {
                k: v for k, v in result.snapshot.items() if k not in {"id", "created", "updated"}
            },
            "calls": source.calls,
        },
    )


def test_noninteractive_large_scan_never_prompts_or_reads_headers(tmp_path, monkeypatch, capsys):
    store, scan, settings, source = new_scan(tmp_path)
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("noninteractive prompt"))
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source, interactive=False)
    assert result.exit_code == 1 and result.snapshot["inspected"] == 0
    assert "--allow-large-scan" in capsys.readouterr().out


def test_noninteractive_interrupt_exit_code_130(tmp_path, monkeypatch):
    store, scan, settings, source = new_scan(tmp_path)
    source.failures[("message", "m1")] = deque([KeyboardInterrupt()])
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("noninteractive prompt"))
    with store.session(scan, settings.account) as session:
        result = discovery_ui.review_discovery(session, source, interactive=False)
    assert result.exit_code == 130 and not result.automatic_save_allowed


def test_read_error_shows_saved_scan_and_preserves_pending(tmp_path, capsys):
    store, scan, settings, source = new_scan(tmp_path)
    source.failures[("message", "m1")] = deque([SyncError("temporary failure")])
    with store.session(scan, settings.account) as session:
        with pytest.raises(SyncError):
            discovery_ui.review_discovery(session, source, interactive=False)
        assert session.pending() == "m1"
    assert f"collect-contact --resume {scan}" in capsys.readouterr().out

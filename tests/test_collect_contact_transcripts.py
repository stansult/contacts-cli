"""Full entry-point discovery transcripts against the strict metadata HTTP fixture."""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from googleapiclient.discovery import build

from contacts_cli import cli, output, progress
from contacts_cli.discovery_store import DiscoveryStore

from .participant_fixture import FakeDiscoveryHTTP
from .transcript_capture import Answers, TranscriptStream, save_capture, screen_text

CASES = json.loads(
    Path(__file__).with_name("fixtures").joinpath("collect-contact-review.json").read_text()
)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_collect_contact_transcript(case, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    http = FakeDiscoveryHTTP()
    if case.get("large"):
        monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    if case.get("long"):
        http.source.messages["m1"]["payload"]["headers"][1]["value"] = ", ".join(
            f"Person {i} <person{i}@example.com>" for i in range(20)
        )
    if case.get("observed_names"):
        for message in http.source.messages.values():
            message["payload"]["headers"] = [
                {"name": "From", "value": "owner@example.com"},
                {
                    "name": "To",
                    "value": ", ".join(
                        f"Observed Person {i:03d} <shared@example.com>" for i in range(70)
                    ),
                },
            ]
    original = http.request
    interrupted = []

    def request(uri, *args, **kwargs):
        if (
            case.get("interrupt")
            and "/messages/" + case["interrupt"] + "?" in uri
            and not interrupted
        ):
            interrupted.append(True)
            raise KeyboardInterrupt
        return original(uri, *args, **kwargs)

    http.request = request
    api = SimpleNamespace(
        gmail=build("gmail", "v1", http=http, static_discovery=True, cache_discovery=False),
        close=lambda: None,
    )
    monkeypatch.setattr(cli, "connect", lambda _: api)
    stream = TranscriptStream()
    for key in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, key, stream)
    answers = Answers(stream, case["answers"])

    def answer():
        value = answers()
        if case.get("observed_names") and value == "n 1":
            answers.paging = True
        return value

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr(
        output, "local_now", lambda: datetime.fromisoformat("2000-01-01T12:00:00+00:00")
    )
    monkeypatch.setenv("LINES", "24")
    monkeypatch.setenv("COLUMNS", "90")
    original_init = progress.StageProgress.__init__

    def no_background(self, *args, **kwargs):
        original_init(self, *args, **kwargs, background=False)

    monkeypatch.setattr(progress.StageProgress, "__init__", no_background)
    source = (
        ["--label", "Example/People"]
        if case["mode"] == "label"
        else ["--search", http.source.data["query"]]
    )
    assert cli.main(["collect-contact", *source]) == case["expected"], screen_text(
        stream.getvalue()
    )
    answers.assert_finished()
    raw = stream.getvalue()
    text = screen_text(raw)
    assert "No contacts" in text or "no contacts" in text
    assert not re.search(r"^\[12:00:00\]   [cyrq]   ", text, re.M), (
        "menu rows must not have timestamps"
    )
    assert not re.search(r"^Names:", text, re.M), (
        "name alternatives must align beneath their candidate"
    )
    assert "Choose an option (Enter = close): Choose an option" not in text
    if case.get("long"):
        assert "person19@example.com" in text
        assert text.count("Discovered participants:") == 2  # compact then one expanded view
    if case.get("observed_names"):
        assert "68 more names" in text and "Observed Person 069" in text
        assert "Page 1 of" in text
        assert "multiple names to review" not in text
    if case.get("interrupt"):
        assert "Discovery paused" in text
    store = DiscoveryStore()
    scan = store.list_scans()[0]["id"]
    raw = raw.replace(scan, "<scan-id>").replace(str(tmp_path), "<workspace>")
    save_capture(
        os.environ.get("CONTACTS_CLI_COLLECT_TRANSCRIPTS"),
        case["id"],
        raw,
        {"case": case, "read_requests": len(http.calls)},
    )

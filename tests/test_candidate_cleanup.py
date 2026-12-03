"""Regression checks for one editable preview and concise review transitions."""

import shlex

import pytest

from contacts_cli import cli, collect_contact
from contacts_cli.candidate_review_ui import review_candidates
from tests.test_candidate_review import settings
from tests.test_candidate_review_cli import result
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text


def test_selected_contacts_have_one_preview_and_enter_closes(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1,2", ""])
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("Proposed contacts:") == 1
    assert "Contacts in review:" not in text
    assert "Preview proposed contacts" not in text
    assert "no contacts saved" in text


def test_number_opens_name_and_unavailable_actions_are_not_suggested(monkeypatch):
    stream, replies = terminal(monkeypatch, ["2", "1", "d", "2", "t", "Chosen name", ""])
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Name for proposed contact #2" in text
    assert "Chosen name" in text
    assert "Choose displayed contact number 2, or r, q." in text
    assert "Choose c," not in text
    assert "Combine proposed contacts" not in text
    assert "Undo last" not in text


def test_one_group_has_one_heading_and_one_names_explanation(monkeypatch):
    items = [
        {"number": i, "email": f"p{i}@example.com", "names": ["First", "Second"]} for i in (1, 2)
    ]
    stream, replies = terminal(monkeypatch, ["q"])
    review_candidates(result(items), settings("subject:example"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("2 candidates") == 1
    assert "review after selection" not in text
    assert text.count("2 observed names") == 2
    assert text.count("Choose names after selecting candidates.") == 1


@pytest.mark.parametrize(
    "launcher", ["/tmp/contacts checkout/contacts-cli", "/tmp/installed bin/contacts-cli"]
)
def test_usage_examples_use_runnable_quoted_launcher(monkeypatch, capsys, launcher):
    monkeypatch.setattr(collect_contact, "command_invocation", lambda: [launcher])
    assert cli.main(["collect-contact"]) == 2
    text = capsys.readouterr().out
    commands = [shlex.split(line.strip()) for line in text.splitlines() if line.startswith("  ")]
    assert len(commands) == 3
    assert all(command[:2] == [launcher, "collect-contact"] for command in commands)
    assert commands[-1][-1] == "--resume"


def test_returning_from_name_review_does_not_repeat_unchanged_preview(monkeypatch):
    stream, replies = terminal(monkeypatch, ["2", "2", "", ""])
    review_candidates(result(), settings())
    replies.assert_finished()
    assert screen_text(stream.getvalue()).count("Proposed contacts:") == 1


@pytest.mark.parametrize("columns,lines", [(45, 16), (90, 24), (120, 65)])
def test_single_group_pages_keep_heading_numbers_and_names(monkeypatch, columns, lines):
    items = [
        {"number": i, "email": f"person{i}@example.com", "names": ["First", "Second"]}
        for i in range(1, 15)
    ]
    answers = [{"pages": "all"}, "14", "14", "2", ""] if lines < 65 else ["14", "14", "2", ""]
    stream, replies = terminal(monkeypatch, answers)
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    review_candidates(result(items), settings("subject:example"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Discovered candidates:" not in text
    assert "14. person14@example.com" in text
    assert "14. Second" in text
    assert "Name for proposed contact #14" in text
    assert text.count("Choose names after selecting candidates.") == 1

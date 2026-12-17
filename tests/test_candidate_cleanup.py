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
    stream, replies = terminal(monkeypatch, ["1,2", "", "q"])
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("Proposed contacts:") == 1
    assert "Contacts in review:" not in text
    assert "Preview proposed contacts" not in text
    assert "no contacts saved" in text


def test_number_opens_name_and_unavailable_actions_are_not_suggested(monkeypatch):
    stream, replies = terminal(monkeypatch, ["2", "1", "u", "2", "t", "Chosen name", "q"])
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Edit contact:" in text
    assert "Chosen name" in text
    assert "Choose a displayed contact number or an available option." in text
    assert "Choose c," not in text
    assert "Combine selected proposals into one contact" not in text
    assert "Undo last" not in text


def test_one_group_has_one_heading_and_one_names_explanation(monkeypatch):
    items = [
        {"number": i, "email": f"p{i}@example.com", "names": ["First", "Second"]} for i in (1, 2)
    ]
    stream, replies = terminal(monkeypatch, ["q"])
    review_candidates(result(items), settings("subject:example"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("2 email addresses found") == 1
    assert "review after selection" not in text
    assert text.count("2 observed names") == 2
    assert "Choose names after selecting candidates." not in text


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
    stream, replies = terminal(monkeypatch, ["2", "2", "", "q"])
    review_candidates(result(), settings())
    replies.assert_finished()
    assert screen_text(stream.getvalue()).count("Proposed contacts:") == 1


@pytest.mark.parametrize("columns,lines", [(45, 16), (90, 24), (120, 65)])
def test_single_group_pages_keep_heading_numbers_and_names(monkeypatch, columns, lines):
    items = [
        {"number": i, "email": f"person{i}@example.com", "names": ["First", "Second"]}
        for i in range(1, 15)
    ]
    answers = [{"pages": "all"}, "14", "14", "2", "q"] if lines < 65 else ["14", "14", "2", "q"]
    stream, replies = terminal(monkeypatch, answers)
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    review_candidates(result(items), settings("subject:example"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Discovered candidates:" not in text
    assert "14. person14@example.com" in text
    assert "14. Second" in text
    assert "Edit contact:" in text
    assert "Choose names after selecting candidates." not in text


@pytest.mark.parametrize("combined", [False, True])
def test_layout_controls_are_contextual(monkeypatch, combined):
    stream, replies = terminal(monkeypatch, ["1,2"] + (["c"] if combined else []) + ["q"])
    review_candidates(result(), settings(), save_plan=lambda *_: pytest.fail("save"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    final = text.rsplit("Proposed contacts:", 1)[-1] if combined else text
    assert (
        "Continue with 1 combined contact" if combined else "Continue with 2 separate contacts"
    ) in final
    assert ("Undo combination" in final) == combined
    assert "Undo last" not in text


def test_separate_default_explained_once_before_menu(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1,2", "invalid", "q"])
    review_candidates(result(), settings(), save_plan=lambda *_: pytest.fail("unexpected save"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("Proposed contacts:") == 1
    assert text.index("Proposed contacts:") < text.index("Continue with 2 separate contacts")


@pytest.mark.parametrize("columns,lines", [(38, 12), (90, 24), (140, 65)])
def test_candidate_group_pages_keep_heading_with_candidates(monkeypatch, columns, lines):
    import re

    from contacts_cli.candidate_review_ui import show_candidates
    from contacts_cli.list_view import ListViews, list_pages

    items = [
        {
            "number": i,
            "email": f"p{i}@{'company' if i % 2 else 'other'}.example",
            "names": ["First", "Second"],
        }
        for i in range(1, 15)
    ]
    terminal(monkeypatch, [])
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    with ListViews() as views:
        show_candidates(items, settings("to:company.example"))
        pages = list_pages(views.views, columns - 1, lines - 5)
    if not pages:
        assert lines == 65
        return
    emails = []
    for page in pages:
        text = "\n".join(page)
        emails.extend(re.findall(r"p\d+@(?:company|other)\.example", text))
        assert not page[-1].startswith(("Other participants", "Matching search"))
        if "@other.example" in text:
            assert "Other participants" in text
        if "@company.example" in text:
            assert "Matching search" in text
    assert sorted(emails) == sorted(x["email"] for x in items)


def test_continue_and_undo_layout(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1,2", "c", "u", "q"])
    review_candidates(result(), settings(), save_plan=lambda *_: pytest.fail("unexpected save"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("Continue with 2 separate contacts") == 2
    assert (
        text.index("Continue with 2 separate contacts")
        < text.index("Combine into one contact")
        < text.index("Edit a contact")
    )
    assert text.index("Continue with 1 combined contact") < text.index("Undo combination")
    assert "Choose a displayed contact number" not in text

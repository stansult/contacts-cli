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


@pytest.mark.parametrize("combined", [False, True])
def test_continue_menu_counts_separate_or_combined_proposals(capsys, combined):
    from contacts_cli.candidate_review import CandidatePlan
    from contacts_cli.candidate_review_ui import review_menu
    from tests.test_candidate_review import candidates

    plan = CandidatePlan(candidates(), [1, 2])
    if combined:
        plan.combine([1, 2])
    review_menu(plan, saving=True)
    text = capsys.readouterr().out
    assert (
        "Continue with this 1 proposed contact"
        if combined
        else "Continue with these 2 proposed contacts"
    ) in text
    assert ("Combine selected proposals into one contact" in text) == (not combined)


def test_separate_default_explained_once_before_menu(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1,2", "invalid", "q"])
    review_candidates(result(), settings(), save_plan=lambda *_: pytest.fail("unexpected save"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert text.count("Each proposal is a separate contact unless you combine them.") == 1
    assert text.count("Existing contacts will be checked before saving.") == 1
    assert text.index("Each proposal is a separate contact") < text.index(
        "Continue with these 2 proposed contacts"
    )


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

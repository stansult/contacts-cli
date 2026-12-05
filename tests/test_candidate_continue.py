"""Continue resolves pending names without a warning/menu loop or hidden saves."""

import os
from copy import deepcopy

import pytest

from contacts_cli.candidate_review_ui import review_candidates
from contacts_cli.shared_information import SharedSource
from tests.test_candidate_review import settings
from tests.test_candidate_review_cli import result
from tests.test_scan_picker import terminal
from tests.transcript_capture import save_capture, screen_text


def items():
    return [
        {"number": 1, "email": "one@example.com", "names": ["Known Name"]},
        {"number": 3, "email": "three@example.com", "names": ["Third Name", "Other Third"]},
        {"number": 7, "email": "seven@example.com", "names": ["Seventh Name", "Other Seventh"]},
    ]


def review(monkeypatch, replies, *, shared=False):
    source = result(items())
    before = deepcopy(source)
    stream, answers = terminal(monkeypatch, replies)
    saved = []
    loaded = []

    def save(plan, people):
        assert all(p.resolved for p in plan.proposals.values())
        saved.append((deepcopy(plan), people))
        return 0

    def load():
        loaded.append(True)
        return SharedSource({"organizations": [{"name": "Example"}]}, "Shared file", False)

    review_candidates(source, settings(), save_plan=save, shared_loader=load if shared else None)
    answers.assert_finished()
    assert source == before
    text = screen_text(stream.getvalue())
    save_capture(
        os.environ.get("CONTACTS_CLI_CONTINUE_TRANSCRIPTS"),
        os.environ.get("PYTEST_CURRENT_TEST", "continue").split("::")[-1],
        text,
        {},
    )
    assert "Resolve names for proposed contacts before continuing." not in text
    return text, saved, loaded


def test_combined_proposal_resolves_then_advances_without_second_continue(monkeypatch):
    text, saved, _ = review(monkeypatch, ["all", "c", "s", "t", "Example Team"])
    assert len(saved) == 1
    plan, people = saved[0]
    assert len(plan.proposals) == 1 and plan.proposals[1].name == "Example Team"
    assert len(people[0]["emailAddresses"]) == 3
    assert (
        text.count("contacts to save:") + text.count("Contact to save:") == 2
    )  # Initial and combined, no redraw after name.
    assert text.count("Edit contact: 1 contact") == 1


def test_only_unresolved_names_are_reviewed_in_display_order(monkeypatch):
    text, saved, _ = review(monkeypatch, ["all", "s", "1", "l"])
    assert len(saved) == 1
    plan, _ = saved[0]
    assert plan.proposals[1].name == "Known Name"
    assert plan.proposals[7].resolved and plan.proposals[7].name is None
    assert text.count("Edit contact:") == 2
    assert text.count("contacts to save:") + text.count("Contact to save:") == 1


def test_return_without_choice_restores_only_menu(monkeypatch):
    text, saved, _ = review(monkeypatch, ["all", "s", "", "q"])
    assert not saved
    assert text.count("contacts to save:") + text.count("Contact to save:") == 1
    assert text.count("Review save changes") == 2
    assert text.count("Edit contact:") == 1


def test_return_retains_prior_decisions_and_retry_skips_resolved_names(monkeypatch):
    text, saved, _ = review(monkeypatch, ["all", "s", "t", "Chosen Name", "", "s", "l"])
    assert len(saved) == 1 and saved[0][0].proposals[3].name == "Chosen Name"
    assert text.count("Edit contact:") == 3
    assert saved[0][0].proposals[7].resolved
    assert (
        text.count("contacts to save:") + text.count("Contact to save:") == 2
    )  # One refreshed preview on return after edits.


@pytest.mark.parametrize("cancel", ["q", {"eof": True}])
def test_cancel_name_review_never_advances(monkeypatch, cancel):
    text, saved, loaded = review(monkeypatch, ["all", "s", cancel], shared=True)
    assert not saved and not loaded
    assert "Cancelled" in text


def test_shared_information_opens_after_last_name_choice(monkeypatch):
    text, saved, loaded = review(monkeypatch, ["all", "s", "l", "l", "a", "all", "q"], shared=True)
    assert loaded == [True] and not saved
    assert text.index("Edit contact:") < text.index("Information to copy")
    assert text.count("contacts to save:") + text.count("Contact to save:") == 1


def test_resolved_proposal_advances_without_name_prompt(monkeypatch):
    text, saved, _ = review(monkeypatch, ["1", "s"])
    assert len(saved) == 1 and "Name for proposed contact" not in text


def test_direct_name_edit_still_returns_to_proposal_preview(monkeypatch):
    text, saved, _ = review(monkeypatch, ["3", "3", "l", "q"])
    assert not saved
    assert text.count("contacts to save:") + text.count("Contact to save:") == 2
    assert "No personal name" in text

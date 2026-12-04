"""Company-only proposals remain separate from person identity and model data."""

from copy import deepcopy

import pytest

from contacts_cli.candidate_review import CandidatePlan
from contacts_cli.candidate_review_ui import review_candidates
from contacts_cli.collection_reconcile import find_matches
from contacts_cli.errors import SyncError
from contacts_cli.shared_information import SharedAssignments, SharedSource, shared_entries
from tests.test_candidate_review import candidates, settings
from tests.test_candidate_review_cli import result
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text


def test_company_choice_emits_no_person_name_and_preserves_emails():
    plan = CandidatePlan(candidates(), [1, 2])
    plan.combine([1, 2])
    plan.choose_company(1, " Example Company ")
    person = plan.people()[0]
    assert "names" not in person
    assert person["organizations"] == [{"name": "Example Company"}]
    assert len(person["emailAddresses"]) == 2 and plan.proposals[1].resolved
    assert (
        find_matches(
            person, [{"resourceName": "people/c1", "organizations": [{"name": "Example Company"}]}]
        )
        == []
    )


@pytest.mark.parametrize("invalid", ["", "   ", "bad\ncompany"])
def test_company_choice_validates_before_changing_plan(invalid):
    plan = CandidatePlan(candidates(), [1])
    before = deepcopy(plan.proposals)
    with pytest.raises(SyncError):
        plan.choose_company(1, invalid)
    assert plan.proposals == before


def test_person_or_blank_choice_replaces_proposal_company():
    plan = CandidatePlan(candidates(), [1])
    for name in ["Person Name", None]:
        plan.choose_company(1, "Company")
        plan.choose_name(1, name)
        assert "organizations" not in plan.people()[0]


def test_combine_same_company_and_undo_preserve_choice():
    plan = CandidatePlan(candidates(), [1, 2])
    plan.choose_company(1, "Company")
    plan.choose_company(2, "company")
    plan.combine([1, 2])
    assert plan.people()[0]["organizations"] == [{"name": "Company"}]
    plan.choose_name(1, "Other Name")
    plan.undo()
    assert all(
        p.company.casefold() == "company" and p.name is None for p in plan.proposals.values()
    )


def test_combine_different_companies_requires_fresh_choice():
    plan = CandidatePlan(candidates(), [1, 2])
    plan.choose_company(1, "One")
    plan.choose_company(2, "Two")
    plan.combine([1, 2])
    assert not plan.proposals[1].resolved
    assert "One" not in plan.proposals[1].alternatives


def test_same_shared_company_augments_once_and_retains_distinct_roles():
    plan = CandidatePlan(candidates(), [1])
    plan.choose_company(1, "Company")
    data = {
        "organizations": [
            {"name": "company", "title": "First"},
            {"name": "Company", "title": "Second"},
        ]
    }
    assignments = SharedAssignments(shared_entries(data), plan)
    assert assignments.people(plan)[1]["organizations"] == [
        {"name": "Company", "title": "First"},
        {"name": "Company", "title": "Second"},
    ]
    materialized = assignments.people(plan)
    materialized[1]["organizations"][0]["title"] = "Changed outside plan"
    assert assignments.people(plan)[1]["organizations"][0]["title"] == "First"
    assert data["organizations"][0]["title"] == "First"
    assert plan.people()[0]["organizations"] == [{"name": "Company"}]
    assignments.assign([1, 2], [])
    assert assignments.people(plan)[1]["organizations"] == [{"name": "Company"}]


def test_company_menu_and_preview(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1", "1", "o", "", "Example Company", "q"])
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Use a company instead of a contact name" in text
    assert "Company: Example Company" in text
    assert "expected nonblank text" in text


def test_interactive_model_selection_after_combining(monkeypatch):
    calls = []
    source = SharedSource({"organizations": [{"name": "Model Company"}]}, "Model contact", True)
    stream, replies = terminal(
        monkeypatch, ["1,2", "c", "all", "m", "Model Example", "all", "", "q"]
    )
    review_candidates(
        result(), settings(), model_loader=lambda value: calls.append(value) or source
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert calls == ["Model Example"]
    assert "Shared information for 1 proposed contact" in text
    assert "Recipients: the proposed contact (#1)" in text


def test_interactive_model_enter_returns_without_loading(monkeypatch):
    _, replies = terminal(monkeypatch, ["1", "m", "", "q"])
    review_candidates(
        result(), settings(), model_loader=lambda _: pytest.fail("blank model loaded")
    )
    replies.assert_finished()


def test_other_shared_company_preserves_proposal_company_and_recipient_scope():
    plan = CandidatePlan(candidates(), [1, 2])
    plan.choose_company(1, "Company")
    plan.choose_company(2, "Company")
    assignments = SharedAssignments(shared_entries({"organizations": [{"name": "Other"}]}), plan)
    assignments.assign([1], [1])
    assert assignments.people(plan)[1]["organizations"] == [{"name": "Company"}, {"name": "Other"}]
    assert assignments.people(plan)[2]["organizations"] == [{"name": "Company"}]


@pytest.mark.parametrize("point", ["company", "model"])
def test_new_prompt_cancellation_never_saves(monkeypatch, point):
    answers = ["1", "1", "o", "q"] if point == "company" else ["1", "m", "q"]
    _, replies = terminal(monkeypatch, answers)
    review_candidates(
        result(),
        settings(),
        model_loader=lambda _: pytest.fail("cancelled model loaded"),
        save_plan=lambda *_: pytest.fail("cancelled review saved"),
    )
    replies.assert_finished()

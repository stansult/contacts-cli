"""Company identity and copied fields share one draft, without implicit cross-effects."""

from copy import deepcopy

import pytest

from contacts_cli.candidate_review_ui import CancelReview, review_candidates
from contacts_cli.collection_draft import CollectionDraft
from contacts_cli.collection_editor import company_name, edit_contact
from contacts_cli.collection_reconcile import find_matches
from contacts_cli.errors import SyncError
from contacts_cli.shared_information import SharedSource
from tests.test_candidate_review import candidates, settings
from tests.test_candidate_review_cli import result
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text


def test_company_choice_is_not_person_identity():
    plan = CollectionDraft(candidates(), [1, 2])
    plan.combine([1, 2])
    plan.set_company(1, "Example", company_only=True)
    person = plan.people()[0]
    assert "names" not in person and len(person["emailAddresses"]) == 2
    assert person["organizations"] == [{"name": "Example"}]
    assert (
        find_matches(
            person, [{"resourceName": "people/c1", "organizations": [{"name": "Example"}]}]
        )
        == []
    )


@pytest.mark.parametrize("invalid", ["", "   ", "bad\ncompany"])
def test_invalid_company_cannot_mutate_draft(invalid):
    plan = CollectionDraft(candidates(), [1])
    before = deepcopy(plan.proposals)
    with pytest.raises(SyncError):
        plan.set_company(1, invalid)
    assert plan.proposals == before


@pytest.mark.parametrize("name", ["Person Name", None])
def test_name_edits_preserve_company_and_copied_fields(name):
    plan = CollectionDraft(candidates(), [1])
    plan.set_company(1, "Company", company_only=True)
    plan.copy_information([1], {"urls": [{"value": "https://example.com"}]})
    plan.choose_name(1, name)
    person = plan.people()[0]
    assert person["organizations"] == [{"name": "Company"}]
    assert person["urls"] == [{"value": "https://example.com"}]
    assert ("names" in person) == (name is not None)


def test_person_company_does_not_clear_name():
    plan = CollectionDraft(candidates(), [1])
    before = plan.proposals[1].name
    plan.set_company(1, "Company")
    assert plan.proposals[1].name == before


def test_company_menu_back_invalid_text_and_preview(monkeypatch):
    stream, replies = terminal(
        monkeypatch,
        ["1", "e", "o", "t", "", "b", "o", "t", "bad\x00company", "Example Company", "q"],
    )
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Company: Example Company" in text and "unsupported control character" in text
    assert "Company components" not in text


def test_interactive_copy_after_combining(monkeypatch):
    calls = []
    source = SharedSource({"organizations": [{"name": "Model Company"}]}, "Saved contact", True)
    stream, replies = terminal(monkeypatch, ["1,2", "c", "a", "Model Example", "all", "q"])
    review_candidates(
        result(), settings(), model_loader=lambda value: calls.append(value) or source
    )
    replies.assert_finished()
    assert calls == ["Model Example"]
    text = screen_text(stream.getvalue())
    assert "Model Company" in text and "Shared information for" not in text


def test_copy_blank_lookup_returns_without_loading(monkeypatch):
    _, replies = terminal(monkeypatch, ["1", "a", "", "q"])
    review_candidates(result(), settings(), model_loader=lambda _: pytest.fail("blank lookup"))
    replies.assert_finished()


@pytest.mark.parametrize("option", ["t", "o"])
def test_typed_back_keeps_combination_and_information(monkeypatch, option):
    plan = CollectionDraft(candidates(), [1, 2])
    plan.combine([1, 2])
    plan.set_company(1, "Old", company_only=True)
    before = deepcopy(plan.proposals)
    answers = ["t", "", ""] if option == "t" else ["o", "t", "", "b", ""]
    _, replies = terminal(monkeypatch, answers)
    assert not edit_contact(plan, 1)
    replies.assert_finished()
    assert plan.proposals == before


@pytest.mark.parametrize("choice", ["", "b", "q"])
def test_company_suggestion_back_or_cancel_preserves_plan(monkeypatch, choice):
    plan = CollectionDraft(candidates(), [1, 2])
    plan.combine([1, 2])
    before = deepcopy(plan.proposals)
    source = SharedSource({"organizations": [{"name": "Company"}]}, "Person (c1)", True)
    received = []

    def suggestions(emails):
        received.extend(emails)
        return [(source, source.data["organizations"][0])]

    _, replies = terminal(monkeypatch, [choice])
    if choice == "q":
        with pytest.raises(CancelReview):
            company_name(plan, 1, suggestions, None)
    else:
        assert company_name(plan, 1, suggestions, None) is None
    replies.assert_finished()
    assert received == ["jane@outside.example", "jane@company.example"]
    assert plan.proposals == before


def test_source_failure_propagates_without_mutating(monkeypatch):
    plan = CollectionDraft(candidates(), [1])
    before = deepcopy(plan.proposals)
    _, replies = terminal(monkeypatch, ["s", "company"])

    def loader(_):
        raise SyncError("Authorization failed")

    with pytest.raises(SyncError, match="Authorization failed"):
        company_name(plan, 1, None, loader)
    replies.assert_finished()
    assert plan.proposals == before


@pytest.mark.parametrize("choice", ["q", {"eof": True}])
def test_search_results_cancel_does_not_mean_back(monkeypatch, choice):
    from contacts_cli.collection_editor import manual_source, search_result

    calls = []
    _, replies = terminal(monkeypatch, ["Example", choice])

    def loader(query):
        calls.append(query)
        return search_result(
            [{"resourceName": "people/c1", "organizations": [{"name": "Example"}]}],
            company_only=True,
        )

    with pytest.raises(CancelReview):
        manual_source(loader)
    replies.assert_finished()
    assert calls == ["Example"]

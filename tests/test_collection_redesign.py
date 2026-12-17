"""The short paths and navigation contract of collection's single review screen."""

from copy import deepcopy

from contacts_cli.candidate_review_ui import review_candidates
from contacts_cli.shared_information import SharedSource
from tests.test_candidate_review import settings
from tests.test_candidate_review_cli import result
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text


def test_company_choice_is_only_a_name_and_returns_to_main_review(monkeypatch):
    source = SharedSource(
        {
            "organizations": [{"name": "Example Company", "title": "Manager"}],
            "userDefined": [{"key": "Pipeline ID", "value": "private-id"}],
            "phoneNumbers": [{"value": "+12025550199"}],
        },
        "Person (c123)",
        True,
    )
    saved = []
    stream, replies = terminal(monkeypatch, ["1,2", "c", "e", "o", "1", "s"])
    review_candidates(
        result(),
        settings(),
        company_suggestions=lambda _: [(source, source.data["organizations"][0])] * 2,
        company_loader=lambda _: source,
        save_plan=lambda plan, people: saved.append(deepcopy(people)) or 0,
    )
    replies.assert_finished()
    assert saved[0][0]["organizations"] == [{"name": "Example Company"}]
    assert "names" not in saved[0][0]
    assert "phoneNumbers" not in saved[0][0] and "userDefined" not in saved[0][0]
    text = screen_text(stream.getvalue())
    assert "Companies: 1 company" in text
    assert "Model information" not in text and "Company components" not in text
    assert "Continue with 1 combined contact" in text


def test_copy_back_returns_to_source_without_changing_destination(monkeypatch):
    source = SharedSource(
        {"userDefined": [{"key": "Status", "value": "Ready"}]}, "Saved source", True
    )
    loaded = []
    saved = []
    stream, replies = terminal(monkeypatch, ["1,2", "a", "2", "first", "b", "second", "all", "s"])
    review_candidates(
        result(),
        settings(),
        model_loader=lambda value: loaded.append(value) or source,
        save_plan=lambda plan, people: saved.append(deepcopy(people)) or 0,
    )
    replies.assert_finished()
    assert loaded == ["first", "second"]
    assert "userDefined" not in saved[0][0]
    assert saved[0][1]["userDefined"] == source.data["userDefined"]
    assert screen_text(stream.getvalue()).count("Copy information to contacts:") == 1


def test_copy_conflict_back_is_atomic_across_destinations():
    import pytest

    from contacts_cli.collection_decisions import BackToDraft
    from contacts_cli.collection_draft import CollectionDraft

    plan = CollectionDraft(result().candidates, [1, 2])
    old = {"biographies": [{"value": "Existing notes", "contentType": "TEXT_PLAIN"}]}
    new = {"biographies": [{"value": "Different notes", "contentType": "TEXT_PLAIN"}]}
    plan.copy_information([2], old)
    before = deepcopy(plan.people())
    reviewed = []

    def back(conflict):
        reviewed.append(conflict)
        raise BackToDraft

    with pytest.raises(BackToDraft):
        plan.copy_information([1, 2], new, resolver=back)
    assert len(reviewed) == 1 and reviewed[0].field == "biographies"
    assert reviewed[0].saved == old["biographies"]
    assert plan.people() == before


def test_remove_copied_entry_preserves_identity_and_other_fields():
    from contacts_cli.collection_draft import CollectionDraft
    from contacts_cli.shared_information import shared_entries

    plan = CollectionDraft(result().candidates, [1])
    original = deepcopy(plan.people()[0])
    fields = {
        "urls": [{"value": "https://example.com", "type": "work"}],
        "userDefined": [{"key": "Status", "value": "Active"}],
    }
    plan.copy_information([1], fields)
    plan.remove_information(1, [entry for entry in shared_entries(fields) if entry.field == "urls"])
    assert plan.people()[0] == {**original, "userDefined": fields["userDefined"]}


def test_copy_conflict_back_returns_to_field_selection(monkeypatch):
    from contacts_cli.collection_draft import CollectionDraft
    from contacts_cli.collection_editor import copy_fields

    plan = CollectionDraft(result().candidates, [1])
    plan.copy_information([1], {"biographies": [{"value": "Old", "contentType": "TEXT_PLAIN"}]})
    before = deepcopy(plan.people())
    source = SharedSource(
        {"biographies": [{"value": "New", "contentType": "TEXT_PLAIN"}]}, "Source", False
    )
    stream, replies = terminal(monkeypatch, ["all", "b", ""])
    assert not copy_fields(plan, [1], source)
    replies.assert_finished()
    assert plan.people() == before
    assert screen_text(stream.getvalue()).count("Choose information (Enter = back)") == 2

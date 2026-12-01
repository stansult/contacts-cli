"""Review groups immediately without changing plan dependencies or preview ordering."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.field_edit import FieldChange, build_plans
from contacts_cli.field_edit_ui import selected_changes
from contacts_cli.merge_conflicts import Conflict, choose_replacement_target

from .test_contact_resolution import setup
from .test_field_edit import edit_file


@pytest.mark.parametrize("cancel", [False, True])
def test_individual_group_finishes_before_next_group(
    api, server, monkeypatch, tmp_path, capsys, cancel
):
    other, _, baseline = setup(api, server, monkeypatch, [])
    people = [server.person, other]
    for person in people:
        person["emailAddresses"] = [{"value": "group@example.com", "type": "work"}]
        person["phoneNumbers"] = [{"value": "+12025550142", "type": "work"}]
    original = deepcopy(people)
    edits = {
        "emailAddresses": [{"value": "group@example.com", "type": "home"}],
        "phoneNumbers": [{"value": "+12025550142", "type": "home"}],
    }
    answers = iter(["all", "i", "k", "q"] if cancel else ["all", "i", "k", "r", "r", "y"])
    seen = []

    def answer():
        seen.append(capsys.readouterr().out)
        assert server.writes == baseline  # Review never saves early.
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    assert (
        cli.main(
            [
                "add-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--file",
                edit_file(tmp_path, edits),
            ]
        )
        == 0
    )
    assert "Review email differences" in seen[1]
    assert "Contact: Jane Example" in seen[2] and "Email: group@example.com" in seen[2]
    assert "Contact: Other Example" in seen[3] and "Email: group@example.com" in seen[3]
    if cancel:
        assert people == original and server.writes == baseline
    else:
        assert "Review phone differences" in seen[4]
        assert [p["emailAddresses"][0]["type"] for p in people] == ["work", "home"]
        assert [p["phoneNumbers"][0]["type"] for p in people] == ["home", "home"]
        assert server.writes == baseline + 2


def test_selected_groups_follow_proposals_not_saved_field_order(capsys):
    people = {i: {"resourceName": f"people/c{i}"} for i in (1, 2)}
    bodies = {i: {"userDefined": [{"key": "Preserve", "value": "yes"}]} for i in people}
    choices = {}
    for i in people:
        for field, entry in [
            ("emailAddresses", {"value": "group@example.com"}),
            ("phoneNumbers", {"value": "+12025550142"}),
            ("userDefined", {"key": "New", "value": "yes"}),
        ]:
            choices[len(choices) + 1] = FieldChange(i, field, entry)
    selected = list(choices)
    plans = build_plans(choices, selected, bodies, remove=False, resolver=lambda *args: "k")
    selected_changes(people, bodies, plans, choices=choices, selected=selected)
    text = capsys.readouterr().out
    assert (
        text.index("Email additions:")
        < text.index("Phone additions:")
        < text.index("Custom field additions:")
    )


def test_saved_phone_choice_hides_canonical_without_mutating_data(monkeypatch, capsys):
    saved = [
        {
            "value": "+1 202-555-0142 ext. 42",
            "type": "work",
            "canonicalForm": "+12025550142",
            "metadata": {"primary": True},
        },
        {"value": "+12025550142 x42", "type": "home", "canonicalForm": "+12025550142"},
    ]
    original = deepcopy(saved)
    conflict = Conflict(
        "phoneNumbers", [0, 1], saved, {"value": "+12025550142 x42", "type": "reviewed"}, []
    )
    monkeypatch.setattr("builtins.input", lambda: "2")
    assert choose_replacement_target(conflict) == ("r", 1)
    text = capsys.readouterr().out
    assert "Canonical form" not in text
    assert "(primary)" in text
    assert "+1 202-555-0142 ext. 42" in text and "+12025550142 x42" in text
    assert saved == original


@pytest.mark.parametrize("subset", [False, True])
def test_remaining_group_reviews_before_next_and_dependencies_keep_order(monkeypatch, subset):
    from contacts_cli.field_change_groups import review_field_groups

    bodies = {
        i: {
            "urls": [{"value": "https://example.com", "type": "work"}],
            "emailAddresses": [{"value": "same@example.com", "type": "work"}],
        }
        for i in (1, 2, 3)
    }
    people = {i: {"resourceName": f"people/c{i}"} for i in bodies}
    choices = {
        i: FieldChange(i, "urls", {"value": "https://example.com", "type": "home"}) for i in bodies
    }
    choices.update(
        {
            i + 3: FieldChange(i, "emailAddresses", {"value": "same@example.com", "type": "home"})
            for i in bodies
        }
    )
    # Same-target sequential edits are never reviewed using independent snapshots.
    choices[7] = FieldChange(1, "emailAddresses", {"value": "same@example.com", "type": "other"})
    events = []
    answers = iter(["1-2", "r", "r"] if subset else ["i", "r"])

    def group_answer():
        events.append("group")
        return next(answers)

    def resolve(contact, conflict):
        events.append((contact, conflict.field, conflict.saved[0]["type"]))
        return "b" if conflict.field == "urls" else "r"

    monkeypatch.setattr("builtins.input", group_answer)
    decisions = review_field_groups(choices, list(choices), people, bodies, resolver=resolve)
    expected = [(3, "urls", "work")] if subset else [(i, "urls", "work") for i in bodies]
    start = 2 if subset else 1
    assert events[start : start + len(expected)] == expected
    assert events[-1] == "group"  # Email group is shown only after URL individual review.
    plans = build_plans(
        choices, list(choices), bodies, remove=False, resolver=resolve, decisions=decisions
    )
    assert events[-2:] == [(1, "emailAddresses", "work"), (1, "emailAddresses", "home")]
    assert plans[1]["emailAddresses"][0]["type"] == "other"
    assert len(plans[3]["urls"]) == 2


def test_subset_order_ignores_unchanged_saved_fields(capsys):
    people = {i: {"resourceName": f"people/c{i}"} for i in (1, 2)}
    bodies = {
        i: {
            "userDefined": [{"key": "Saved", "value": "yes"}],
            "urls": [
                {"value": "https://example.com/second", "type": "work"},
                {"value": "https://example.com/first", "type": "work"},
            ],
        }
        for i in people
    }
    choices = {}
    for i in people:
        for url in ("first", "second"):
            choices[len(choices) + 1] = FieldChange(
                i, "urls", {"value": f"https://example.com/{url}", "type": "home"}
            )
    plans = build_plans(choices, [1, 2, 3], bodies, remove=False, resolver=lambda *args: "r")
    selected_changes(people, bodies, plans, choices=choices, selected=[1, 2, 3])
    text = capsys.readouterr().out
    assert text.index("https://example.com/first") < text.index("https://example.com/second")
    assert "Saved: yes" not in text

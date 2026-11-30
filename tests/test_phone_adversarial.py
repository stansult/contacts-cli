"""Adversarial phone identity and selected-plan interactions."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup


@pytest.mark.parametrize("action", ["add", "remove"])
def test_saved_national_spelling_uses_known_canonical_identity(action, api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    original = {"value": "(202) 555-0142", "canonicalForm": "+12025550142", "type": "work"}
    server.person["phoneNumbers"] = [deepcopy(original)]
    value = "202-555-0142 - WORK" if action == "add" else "202-555-0142"
    assert cli.main([f"{action}-phone", "--contact", "c123", f"--{action}", value, "--apply"]) == 0
    assert server.person["phoneNumbers"] == ([original] if action == "add" else [])
    assert server.writes == baseline + (action == "remove")


def test_two_input_spellings_one_stored_identity_conflicting_labels_block(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [{"value": "2025550142", "canonicalForm": "+12025550142"}]
    assert (
        cli.main(
            [
                "add-phone",
                "--contact",
                "c123",
                "--add",
                "2025550142 - home",
                "--add",
                "+12025550142 - work",
                "--apply",
            ]
        )
        == 1
    )
    assert server.writes == baseline


def test_two_input_spellings_one_stored_identity_one_change(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [{"value": "2025550142", "canonicalForm": "+12025550142"}]
    assert (
        cli.main(
            [
                "add-phone",
                "--contact",
                "c123",
                "--add",
                "2025550142 - work",
                "--add",
                "+12025550142 - WORK",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"] == [
        {"value": "2025550142", "canonicalForm": "+12025550142", "type": "work"}
    ]
    assert server.writes == baseline + 1


@pytest.mark.parametrize("action", ["add", "remove"])
def test_ambiguous_saved_country_mapping_never_guessed(action, api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [
        {"value": "2025550142", "canonicalForm": "+12025550142"},
        {"value": "2025550142", "canonicalForm": "+442025550142"},
    ]
    assert (
        cli.main([f"{action}-phone", "--contact", "c123", f"--{action}", "2025550142", "--apply"])
        == 1
    )
    assert server.writes == baseline


@pytest.mark.parametrize("action", ["add", "remove"])
def test_known_spelling_extension_cannot_cross_extensions(action, api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    values = [
        {"value": "(202) 555-0142 ext. 0042", "canonicalForm": "+12025550142", "type": "work"},
        {"value": "(202) 555-0142 ext. 43", "canonicalForm": "+12025550142", "type": "work"},
    ]
    server.person["phoneNumbers"] = deepcopy(values)
    value = "2025550142 x0042" + (" - WORK" if action == "add" else "")
    assert cli.main([f"{action}-phone", "--contact", "c123", f"--{action}", value, "--apply"]) == 0
    assert server.person["phoneNumbers"] == (values if action == "add" else values[1:])
    assert server.writes == baseline + (action == "remove")


@pytest.mark.parametrize("action", ["add", "remove"])
def test_complete_number_resolves_ambiguous_national_spelling(action, api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    values = [
        {"value": "2025550142", "canonicalForm": "+12025550142", "type": "work"},
        {"value": "2025550142", "canonicalForm": "+442025550142", "type": "work"},
    ]
    server.person["phoneNumbers"] = deepcopy(values)
    value = "+12025550142" + (" - WORK" if action == "add" else "")
    assert cli.main([f"{action}-phone", "--contact", "c123", f"--{action}", value, "--apply"]) == 0
    assert server.person["phoneNumbers"] == (values if action == "add" else values[1:])
    assert server.writes == baseline + (action == "remove")


def test_second_contact_alias_conflict_fails_before_any_prompt(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, [])
    server.person["phoneNumbers"] = []
    other["phoneNumbers"] = [{"value": "2025550142", "canonicalForm": "+12025550142"}]
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("preflight must precede prompts"))
    assert (
        cli.main(
            [
                "add-phone",
                "--name",
                "Example",
                "--add",
                "2025550142 - home",
                "--add",
                "+12025550142 - work",
            ]
        )
        == 1
    )
    assert server.writes == baseline


def test_consolidating_one_group_preserves_unselected_duplicates(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch, ["1", "r", "y"])
    values = [
        {"value": "2025550142", "canonicalForm": "+12025550142", "type": "home"},
        {"value": "+1 202 555 0142", "type": "work", "metadata": {"primary": True}},
        {"value": "+442079460958", "type": "home"},
        {"value": "+44 20 7946 0958", "type": "office"},
    ]
    server.person["phoneNumbers"] = deepcopy(values)
    assert (
        cli.main(
            [
                "add-phone",
                "--contact",
                "c123",
                "--add",
                "2025550142 - revised",
                "--add",
                "+442079460958 - revised",
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"] == [dict(values[1], type="revised"), *values[2:]]
    assert server.writes == baseline + 1


@pytest.mark.parametrize("apply", [False, True])
def test_kept_conflicts_do_not_block_new_numbers(api, server, monkeypatch, apply):
    other, _, baseline = setup(api, server, monkeypatch, None if apply else ["all", "s", "y"])
    for person in (server.person, other):
        person["phoneNumbers"] = [{"value": "123", "type": "old"}]
    assert (
        cli.main(
            [
                "add-phone",
                "--name",
                "Example",
                "--add",
                "123 - revised",
                "--add",
                "456 - new",
                *(["--apply"] if apply else []),
            ]
        )
        == 0
    )
    for person in (server.person, other):
        assert person["phoneNumbers"] == [
            {"value": "123", "type": "old"},
            {"value": "456", "type": "new"},
        ]
    assert server.writes == baseline + 2


def test_selected_subset_size_guard_does_not_reject_large_unselected_plan(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch, ["1", "y"])
    # Independently compute the existing guard's list-entry count from the fixture.
    count = sum(len(v) for v in server.person.values() if isinstance(v, list))
    server.person["phoneNumbers"] += [{"value": str(9000 + i)} for i in range(499 - count)]
    assert sum(len(v) for v in server.person.values() if isinstance(v, list)) == 499
    assert (
        cli.main(
            ["add-phone", "--contact", "c123", "--add", "+442079460958", "--add", "+442079460959"]
        )
        == 0
    )
    assert server.person["phoneNumbers"][-1]["value"] == "+442079460958"
    assert server.writes == baseline + 1


def test_shared_email_review_keeps_email_wording(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "a", "y"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "old"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - new"]) == 0
    out = capsys.readouterr()
    text = out.out + out.err
    assert "Existing email: shared@example.com" in text
    assert "Apply selected email changes" in text
    assert "Existing phone:" not in text
    assert server.writes == baseline + 2


def test_known_alias_rerun_preserves_generated_metadata(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = []
    args = ["add-phone", "--contact", "c123", "--add", "(202) 555-0142 - work", "--apply"]
    assert cli.main(args) == 0
    server.person["phoneNumbers"][0].update(
        canonicalForm="+12025550142", formattedType="Work", metadata={"primary": True}
    )
    before = deepcopy(server.person)
    assert cli.main(args) == 0
    assert server.person == before
    assert server.writes == baseline + 1


def test_canonical_only_extension_is_not_removed_by_base_input(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    values = [{"value": "2025550142", "canonicalForm": "+12025550142 ext. 42"}]
    server.person["phoneNumbers"] = deepcopy(values)
    assert cli.main(["remove-phone", "--contact", "c123", "--remove", "2025550142", "--apply"]) == 0
    assert server.person["phoneNumbers"] == values
    assert server.writes == baseline

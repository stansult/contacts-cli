"""Partial email JSON preserves omitted information and individual occurrences."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.duplicate import copy_body
from contacts_cli.errors import ContactFailure, SyncError
from contacts_cli.field_edit import apply_edit, selector_matches, verify_edit
from contacts_cli.field_inputs import load_field_edits
from contacts_cli.field_values import merge_values
from tests.test_contact_resolution import setup
from tests.test_field_edit import edit_file
from tests.test_fixture_contract import fetch

EMAIL = {"value": "Mixed@example.com", "type": "work", "displayName": "Example"}


def test_email_mixed_fixture_preserves_duplicates_and_unrelated_phone(server):
    before = deepcopy(server.person)
    body = {
        "metadata": {"sources": [{"etag": before["metadata"]["sources"][0]["etag"]}]},
        "emailAddresses": [EMAIL, EMAIL],
        "userDefined": [{"key": "Status", "value": "Active"}],
    }
    path = "/v1/people/c123:updateContact?updatePersonFields=emailAddresses,userDefined"
    assert fetch(server, path, "PATCH", body)[0] == 200
    assert server.person["emailAddresses"] == [EMAIL, EMAIL]
    assert server.person["phoneNumbers"] == before["phoneNumbers"]
    assert fetch(server, path, "PATCH", body)[0] == 400  # stale source etag


def test_case_only_already_satisfied_duplicates_are_noop():
    old = {"emailAddresses": [deepcopy(EMAIL), deepcopy(EMAIL)]}
    details = []
    result, changes, _ = merge_values(
        old, {"emailAddresses": [{"value": "MIXED@example.com"}]}, details=details
    )
    assert result == old and not changes and not details


def test_fill_and_replace_preserve_spelling_primary_and_omitted_properties():
    old = {
        "emailAddresses": [
            {
                "value": "Mixed@example.com",
                "displayName": "Keep",
                "metadata": {"sourcePrimary": True},
            }
        ]
    }
    after, _, _ = merge_values(
        old, {"emailAddresses": [{"value": "mixed@example.com", "type": "work"}]}
    )
    assert after["emailAddresses"][0] == {**old["emailAddresses"][0], "type": "work"}
    updated, _, _ = merge_values(
        after,
        {"emailAddresses": [{"value": "MIXED@example.com", "type": "home"}]},
        resolver=lambda c: "r",
    )
    assert updated["emailAddresses"][0] == {**old["emailAddresses"][0], "type": "home"}


def test_ambiguous_replacement_only_selected_occurrence():
    old = {"emailAddresses": [deepcopy(EMAIL), {**EMAIL, "type": "home"}]}
    details = []
    after, _, _ = merge_values(
        old,
        {"emailAddresses": [{"value": "mixed@example.com", "type": "new"}]},
        resolver=lambda c: ("r", 1),
        details=details,
    )
    assert len(details[0].saved) == 2
    assert after["emailAddresses"] == [EMAIL, {**EMAIL, "type": "new"}]


@pytest.mark.parametrize("choice", ["k", "b"])
def test_keep_and_keep_both_preserve_saved_entries(choice):
    old = {"emailAddresses": [deepcopy(EMAIL), deepcopy(EMAIL)]}
    incoming = {"value": "mixed@example.com", "type": "home"}
    after, _, _ = merge_values(old, {"emailAddresses": [incoming]}, resolver=lambda c: choice)
    assert after["emailAddresses"] == old["emailAddresses"] + ([incoming] if choice == "b" else [])


@pytest.mark.parametrize(
    "selector,expected",
    [
        ({"value": "MIXED@example.com"}, True),
        ({"type": "work"}, True),
        ({"type": "WORK"}, False),
        ({"displayName": "Example"}, True),
        ({"displayName": "example"}, False),
        ({"value": "mixed@example.com", "type": "home"}, False),
    ],
)
def test_email_selector_and_case_rules(selector, expected):
    assert selector_matches("emailAddresses", selector, EMAIL) is expected


@pytest.mark.parametrize(
    "remove,entry",
    [
        (False, {"type": "work"}),
        (False, {"value": "bad"}),
        (False, {"value": "a@example.com", "type": ""}),
        (False, {"value": "a@example.com", "displayName": None}),
        (False, {"value": "a@example.com", "metadata": {"primary": True}}),
        (True, {}),
        (True, {"value": "*@example.com"}),
        (True, {"value": "bad"}),
        (True, {"type": ""}),
        (True, {"formattedType": "Work"}),
    ],
)
def test_invalid_email_json_before_auth(remove, entry, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("authorized"))
    path = edit_file(tmp_path, {"emailAddresses": [entry]})
    assert (
        cli.main(["remove-field" if remove else "add-field", "--contact", "c123", "--file", path])
        == 1
    )


def test_partial_removal_labels_validate(tmp_path):
    from pathlib import Path

    path = Path(
        edit_file(tmp_path, {"emailAddresses": [{"type": "work"}, {"displayName": "Example"}]})
    )
    assert load_field_edits(path, remove=True)[0]["emailAddresses"] == [
        {"type": "work"},
        {"displayName": "Example"},
    ]


def test_mixed_add_subset_and_rerun(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch, ["1-2", "y"])
    before_other = deepcopy(other)
    before_phone = deepcopy(server.person["phoneNumbers"])
    path = edit_file(
        tmp_path,
        {
            "emailAddresses": [{"value": "new@example.com"}],
            "userDefined": [{"key": "Source", "value": "Test"}],
        },
    )
    args = ["add-field", "--contact", "c123", "--contact", "c456", "--file", path]
    assert cli.main(args) == 0
    patches = [c for c in server.calls if c[0] == "PATCH"]
    assert len(patches) == 1
    assert set(patches[0][2]["updatePersonFields"][0].split(",")) == {
        "emailAddresses",
        "userDefined",
    }
    assert other == before_other and server.person["phoneNumbers"] == before_phone
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.writes == baseline + 1


def test_case_duplicate_inputs_offered_once(api, server, monkeypatch, tmp_path, capsys):
    setup(api, server, monkeypatch, ["n"])
    path = edit_file(
        tmp_path, {"emailAddresses": [{"value": "new@example.com"}, {"value": "NEW@example.com"}]}
    )
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert "Proposed field additions: 1 proposed edit" in capsys.readouterr().out


def test_remove_one_email_duplicate_with_overlapping_selectors(api, server, monkeypatch, tmp_path):
    setup(api, server, monkeypatch, ["2", "y"])
    server.person["emailAddresses"] = [
        deepcopy(EMAIL),
        deepcopy(EMAIL),
        {"value": "other@example.com"},
    ]
    before = deepcopy(server.person)
    path = edit_file(
        tmp_path, {"emailAddresses": [{"value": "mixed@example.com"}, {"type": "work"}]}
    )
    assert cli.main(["remove-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["emailAddresses"] == [EMAIL, {"value": "other@example.com"}]
    assert server.person["phoneNumbers"] == before["phoneNumbers"]


def test_partial_email_clear(api, server, monkeypatch):
    setup(api, server, monkeypatch, ["1", "y"])
    server.person["emailAddresses"] = [deepcopy(EMAIL), {"value": "other@example.com"}]
    assert cli.main(["remove-field", "--contact", "c123", "--clear", "emailAddresses"]) == 0
    assert server.person["emailAddresses"] == [{"value": "other@example.com"}]


def test_mixed_conflict_cancel(api, server, monkeypatch, tmp_path):
    setup(api, server, monkeypatch, ["all", "r", "q"])
    server.person["emailAddresses"] = [deepcopy(EMAIL)]
    before = deepcopy(server.person)
    path = edit_file(
        tmp_path,
        {
            "emailAddresses": [{"value": "mixed@example.com", "type": "home"}],
            "urls": [{"value": "https://example.com"}],
        },
    )
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person == before


@pytest.mark.parametrize("fault", ["missing", "extra", "label", "unrelated"])
def test_email_verification_rejects_corruption(api, server, fault):
    original = deepcopy(server.person)
    schemas = api.people._rootDesc["schemas"]
    before = copy_body(original, schemas)
    expected = {**before, "emailAddresses": [deepcopy(EMAIL), deepcopy(EMAIL)]}
    saved = deepcopy(original)
    saved["emailAddresses"] = deepcopy(expected["emailAddresses"])
    if fault == "missing":
        saved["emailAddresses"].pop()
    elif fault == "extra":
        saved["emailAddresses"].append(deepcopy(EMAIL))
    elif fault == "label":
        saved["emailAddresses"][0]["type"] = "wrong"
    else:
        saved["phoneNumbers"] = []
    with pytest.raises(SyncError):
        verify_edit(original, before, expected, saved, schemas)


def test_email_stale_preview_refuses_write(api, server):
    original = api.get_contact("people/c123")
    before = copy_body(original, api.people._rootDesc["schemas"])
    server.person["emailAddresses"] = [deepcopy(EMAIL)]
    with pytest.raises(ContactFailure, match="changed since preview"):
        apply_edit(api, original, before, {**before, "emailAddresses": [EMAIL]})
    assert server.writes == 0


@pytest.mark.parametrize(
    "answers,labels,writes",
    [
        (["all", "r", "y"], ["home", "home"], 2),
        (["all", "i", "k", "r", "y"], ["work", "home"], 1),
        (["all", "r", "q"], ["work", "work"], 0),
        (["all", "r", "n", "all", "k"], ["work", "work"], 0),
    ],
)
def test_grouped_email_review(api, server, monkeypatch, tmp_path, answers, labels, writes):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for p in (server.person, other):
        p["emailAddresses"] = [deepcopy(EMAIL)]
    path = edit_file(tmp_path, {"emailAddresses": [{"value": "mixed@example.com", "type": "home"}]})
    assert cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path]) == 0
    assert [p["emailAddresses"][0]["type"] for p in (server.person, other)] == labels
    assert server.writes == baseline + writes


def test_ambiguous_email_cli_replace_one(api, server, monkeypatch, tmp_path, capsys):
    setup(api, server, monkeypatch, ["r", "2", "y"])
    server.person["emailAddresses"] = [deepcopy(EMAIL), {**EMAIL, "type": "home"}]
    path = edit_file(tmp_path, {"emailAddresses": [{"value": "mixed@example.com", "type": "new"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["emailAddresses"] == [EMAIL, {**EMAIL, "type": "new"}]
    assert "Only the chosen entry changes" in capsys.readouterr().out


def test_noninteractive_email_conflict_stops_before_mixed_write(api, server, monkeypatch, tmp_path):
    setup(api, server, monkeypatch)
    server.person["emailAddresses"] = [deepcopy(EMAIL)]
    before = deepcopy(server.person)
    path = edit_file(
        tmp_path,
        {
            "urls": [{"value": "https://example.com/new"}],
            "emailAddresses": [{"value": "mixed@example.com", "type": "new"}],
        },
    )
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 1
    assert server.person == before


def test_email_shared_identity_is_not_independent():
    from contacts_cli.field_change_groups import independent_edit
    from contacts_cli.field_edit import FieldChange

    first = FieldChange(1, "emailAddresses", {"value": "Same@example.com", "type": "home"})
    second = FieldChange(1, "emailAddresses", {"value": "same@example.com", "type": "other"})
    assert not independent_edit(first, [first, second])
    second.entry["value"] = "different@example.com"
    assert independent_edit(first, [first, second])

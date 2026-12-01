"""Generic field edits preserve independent entries and follow shared batch rules."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from contacts_cli import cli
from contacts_cli.field_edit import selector_matches
from contacts_cli.field_inputs import EDIT_FIELDS

from .test_contact_resolution import setup


def edit_file(tmp_path, data):
    path = tmp_path / "edits.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_add_selected_contact_and_rerun(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch, ["2", "y"])
    before = deepcopy(server.person)
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com/new", "type": "work"}]})
    args = ["add-field", "--contact", "c123", "--contact", "c456", "--file", path]
    assert cli.main(args) == 0
    assert server.person == before
    assert other["urls"] == [{"value": "https://example.com/new", "type": "work"}]
    assert server.writes == baseline + 1
    assert cli.main(["add-field", "--contact", "c456", "--file", path, "--apply"]) == 0
    assert server.writes == baseline + 1


def test_removal_selects_occurrence_not_all_duplicates(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch, ["2", "y"])
    old = [{"value": "https://example.com"}, {"value": "https://example.com"}]
    server.person["urls"] = deepcopy(old)
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com"}, {"type": "work"}]})
    assert cli.main(["remove-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["urls"] == old[:1]
    assert server.writes == baseline + 1


FIXTURE = json.loads((Path(__file__).parent / "fixtures/field-edits.json").read_text())["add"]


@pytest.mark.parametrize("field", EDIT_FIELDS)
def test_each_field_add_and_clear_preserves_everything_else(
    field, api, server, monkeypatch, tmp_path
):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person.pop(field, None)
    original = deepcopy(server.person)
    path = edit_file(tmp_path, {field: FIXTURE[field]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.person[field] == FIXTURE[field]
    for key in original.keys() - {"metadata"}:
        assert server.person[key] == original[key]
    assert cli.main(["remove-field", "--contact", "c123", "--clear", field, "--apply"]) == 0
    assert server.person[field] == []
    assert server.writes == baseline + 2
    assert cli.main(["remove-field", "--contact", "c123", "--clear", field, "--apply"]) == 0
    assert server.writes == baseline + 2


def test_mixed_fields_one_write_per_contact(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch)
    for person in (server.person, other):
        for field in EDIT_FIELDS:
            person.pop(field, None)
    path = edit_file(tmp_path, FIXTURE)
    assert (
        cli.main(
            ["add-fields", "--contact", "c123", "--contact", "c456", "--file", path, "--apply"]
        )
        == 0
    )
    patches = [c for c in server.calls if c[0] == "PATCH"]
    assert len(patches) == 2
    assert all(set(c[2]["updatePersonFields"][0].split(",")) == set(EDIT_FIELDS) for c in patches)
    assert all(set(c[3]) == {*EDIT_FIELDS, "metadata", "resourceName"} for c in patches)
    assert server.writes == baseline + 2


@pytest.mark.parametrize(
    "data",
    [
        {},
        [],
        [{"urls": [{"value": "https://example.com"}]}],
        {"urls": []},
        {"urls": [{}]},
        {"urls": [{"value": "ftp://example.com"}]},
        {"organizations": [{"type": "work"}]},
        {"biographies": [{"value": " "}]},
        {"names": [{"givenName": "A"}, {"givenName": "B"}]},
        {"urls": [{"metadata": {"primary": True}, "value": "https://example.com"}]},
        {"memberships": [{}]},
        {"photos": [{}]},
        {"relations": [{"person": "Example", "type": "friend"}]},
        {"birthdays": [{"date": {"month": True, "day": 1}}]},
    ],
)
def test_invalid_add_is_rejected_before_auth(data, monkeypatch, tmp_path):
    monkeypatch.setattr(
        cli, "connect_with_authorization", lambda *_: pytest.fail("authorized invalid input")
    )
    assert (
        cli.main(["add-field", "--contact", "c123", "--file", edit_file(tmp_path, data), "--apply"])
        == 1
    )


@pytest.mark.parametrize(
    "contents", ['{"urls": [], "urls": []}', '{"urls": NaN}', "\ufeff{}", "not json"]
)
def test_invalid_json_offline(contents, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("connected"))
    path = tmp_path / "bad.json"
    path.write_text(contents)
    assert cli.main(["add-field", "--contact", "c123", "--file", str(path)]) == 1


@pytest.mark.parametrize(
    "data",
    [
        {"urls": [{}]},
        {"events": [{"date": {}}]},
        {"events": [{"date": {"month": 13}}]},
        {"events": [{"date": {"month": 2, "day": 30}}]},
        {"events": [{"date": {"year": True}}]},
        {"addresses": [{"countryCode": "usa"}]},
        {"names": [{"displayName": "Generated"}]},
        {"urls": [{"type": ""}]},
        {"birthdays": [{"text": "Tuesday"}]},
    ],
)
def test_invalid_removal_selectors_offline(data, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("connected"))
    assert cli.main(["remove-field", "--contact", "c123", "--file", edit_file(tmp_path, data)]) == 1


def test_partial_selectors_and_clear_with_individual_selection(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch, ["1,3", "y"])
    server.person["events"] = [
        {"date": {"year": 2020, "month": 4, "day": 5}, "type": "anniversary"},
        {"date": {"year": 2021, "month": 4, "day": 5}, "type": "other"},
    ]
    server.person["nicknames"] = [{"value": "A"}, {"value": "B"}]
    path = edit_file(tmp_path, {"events": [{"date": {"year": 2020}}, {"type": "anniversary"}]})
    assert (
        cli.main(["remove-field", "--contact", "c123", "--file", path, "--clear", "nicknames"]) == 0
    )
    assert server.person["events"] == [
        {"date": {"year": 2021, "month": 4, "day": 5}, "type": "other"}
    ]
    assert server.person["nicknames"] == [{"value": "A"}]
    assert server.writes == baseline + 1


def test_selector_and_properties_and_no_glob():
    entry = {"name": "Example Company", "title": "Tester"}
    assert selector_matches("organizations", {"name": " example COMPANY "}, entry)
    assert not selector_matches(
        "organizations", {"name": "Example Company", "title": "Manager"}, entry
    )
    assert not selector_matches("organizations", {"name": "Example*"}, entry)
    assert not selector_matches("urls", {"type": "work"}, {"value": "https://example.com"})
    assert selector_matches(
        "names",
        {"unstructuredName": "Jane Example"},
        {"givenName": "Jane", "familyName": "Example"},
    )


@pytest.mark.parametrize("choice", ["k", "r", "b"])
def test_conflict_keep_replace_both(choice, api, server, monkeypatch, tmp_path):
    answers = [choice] + ([] if choice == "k" else ["y"])
    _, _, baseline = setup(api, server, monkeypatch, answers)
    old = {"value": "https://example.com", "type": "work", "metadata": {"sourcePrimary": True}}
    server.person["urls"] = [deepcopy(old)]
    new = {"value": "https://example.com", "type": "home"}
    path = edit_file(tmp_path, {"urls": [new]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["urls"] == (
        [old] if choice == "k" else [{**old, "type": "home"}] if choice == "r" else [old, new]
    )
    assert server.writes == baseline + (choice != "k")


def test_replace_ambiguous_existing_entry_only(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch, ["r", "2", "y"])
    old = [{"name": "Example", "title": "A"}, {"name": "Example", "title": "B"}]
    server.person["organizations"] = deepcopy(old)
    path = edit_file(tmp_path, {"organizations": [{"name": "Example", "title": "C"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["organizations"] == [old[0], {"name": "Example", "title": "C"}]
    assert server.writes == baseline + 1


@pytest.mark.parametrize(
    "field,new",
    [
        ("names", {"givenName": "New"}),
        ("biographies", {"value": "new"}),
        ("birthdays", {"date": {"month": 3, "day": 4}}),
    ],
)
def test_singletons_replace_not_keep_both(field, new, api, server, monkeypatch, tmp_path, capsys):
    _, _, baseline = setup(api, server, monkeypatch, ["b", "r", "y"])
    server.person[field] = deepcopy(FIXTURE[field])
    path = edit_file(tmp_path, {field: [new]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person[field] == [new]
    assert "Choose k, r, or q" in capsys.readouterr().out
    assert server.writes == baseline + 1


def test_apply_conflict_requires_input_and_writes_nothing_in_batch(
    api, server, monkeypatch, tmp_path
):
    other, _, baseline = setup(api, server, monkeypatch)
    server.person["urls"] = []
    other["urls"] = [{"value": "https://example.com", "type": "old"}]
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "new"}]})
    assert (
        cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path, "--apply"])
        == 1
    )
    assert server.person["urls"] == []
    assert server.writes == baseline


@pytest.mark.parametrize("answers", [["all", "r", "q"], ["all", "q"], ["q"]])
def test_cancel_after_selection_or_conflict_never_writes(
    answers, api, server, monkeypatch, tmp_path
):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["urls"] = [{"value": "https://example.com", "type": "old"}]
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "new"}]})
    before = deepcopy((server.person, other))
    assert cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path]) == 0
    assert (server.person, other) == before
    assert server.writes == baseline


def test_back_to_selection_discards_old_plan(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "n", "2", "y"])
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com/new"}]})
    assert cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path]) == 0
    assert server.person.get("urls", []) == []
    assert other["urls"] == [{"value": "https://example.com/new"}]
    assert server.writes == baseline + 1


def test_noninteractive_preview_never_prompts_or_writes(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com/new"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.writes == baseline


def test_unselected_conflict_is_not_reviewed(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch, ["1", "y"])
    other["urls"] = [{"value": "https://example.com", "type": "old"}]
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "new"}]})
    assert cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path]) == 0
    assert other["urls"][0]["type"] == "old"
    assert server.writes == baseline + 1


def plan_for_test(api, person, field="urls"):
    from contacts_cli.duplicate import copy_body

    before = copy_body(person, api.people._rootDesc["schemas"])
    expected = deepcopy(before)
    expected[field] = deepcopy(FIXTURE[field])
    return before, expected


def test_stale_preview_no_write(api, server):
    from contacts_cli.errors import ContactFailure
    from contacts_cli.field_edit import apply_edit

    original = deepcopy(server.person)
    before, expected = plan_for_test(api, original)
    server.person["organizations"] = [{"name": "Changed while reviewing"}]
    with pytest.raises(ContactFailure, match="changed since preview"):
        apply_edit(api, original, before, expected)
    assert server.writes == 0


@pytest.mark.parametrize("fault", ["extra", "lost", "unrelated", "primary", "source", "photo"])
def test_verifier_detects_unexpected_changes(fault, api, server):
    from contacts_cli.errors import SyncError
    from contacts_cli.field_edit import verify_edit

    original = deepcopy(server.person)
    original["urls"] = [{"value": "https://example.com/old", "metadata": {"sourcePrimary": True}}]
    before, expected = plan_for_test(api, original)
    expected["urls"] = deepcopy(original["urls"]) + FIXTURE["urls"]
    saved = deepcopy(original)
    saved["urls"] = deepcopy(expected["urls"])
    if fault == "extra":
        saved["urls"].append({"value": "https://example.com/extra"})
    elif fault == "lost":
        saved["urls"].pop()
    elif fault == "unrelated":
        saved["emailAddresses"] = []
    elif fault == "primary":
        saved["urls"][0].pop("metadata")
    elif fault == "source":
        saved["metadata"]["sources"][0]["id"] = "different"
    elif fault == "photo":
        saved["photos"] = [{"url": "https://example.com/photo"}]
    with pytest.raises(SyncError):
        verify_edit(original, before, expected, saved, api.people._rootDesc["schemas"])


def test_verifier_handles_primary_removal_promotion_and_reordering(api, server):
    from contacts_cli.duplicate import copy_body
    from contacts_cli.field_edit import verify_edit

    original = deepcopy(server.person)
    original["urls"] = [
        {"value": "https://example.com/old", "metadata": {"sourcePrimary": True}},
        {"value": "https://example.com/b"},
        {"value": "https://example.com/c"},
    ]
    schemas = api.people._rootDesc["schemas"]
    before = copy_body(original, schemas)
    expected = deepcopy(before)
    expected["urls"] = expected["urls"][1:]
    saved = deepcopy(original)
    saved["urls"] = list(reversed(deepcopy(expected["urls"])))
    saved["urls"][0]["metadata"] = {"sourcePrimary": True, "primary": True}
    verify_edit(original, before, expected, saved, schemas)


def test_verifier_known_generated_fields_but_rejects_extra_editable_property(api, server):
    from contacts_cli.duplicate import copy_body
    from contacts_cli.errors import SyncError
    from contacts_cli.field_edit import verify_edit

    original = deepcopy(server.person)
    schemas = api.people._rootDesc["schemas"]
    before = copy_body(original, schemas)
    expected = deepcopy(before)
    expected.update(
        addresses=[{"city": "Example City"}],
        biographies=[{"value": "Notes"}],
        names=[{"unstructuredName": "Jane Example"}],
        nicknames=[{"value": "J", "type": "DEFAULT"}],
    )
    saved = deepcopy(original)
    saved.update(deepcopy(expected))
    saved["addresses"][0]["formattedValue"] = "Example City"
    saved["biographies"][0]["contentType"] = "TEXT_PLAIN"
    saved["names"][0].update(givenName="Jane", familyName="Example")
    saved["nicknames"][0].pop("type")
    verify_edit(original, before, expected, saved, schemas)
    saved["addresses"][0]["streetAddress"] = "Unexpected street"
    with pytest.raises(SyncError):
        verify_edit(original, before, expected, saved, schemas)


@pytest.mark.parametrize(
    "failure,expected_code,second_saved",
    [
        ("reject", 1, True),
        ("mismatch", 3, True),
        ("readback", 3, False),
        ("connection", 1, False),
        ("interrupt-before", 130, False),
        ("interrupt-after", 130, False),
    ],
)
def test_batch_failure_rules(
    failure, expected_code, second_saved, api, server, monkeypatch, tmp_path, capsys
):
    from contacts_cli.errors import ContactFailure, SyncError

    other, _, baseline = setup(api, server, monkeypatch)
    original_write = api.write
    original_get = api.get_contact

    def write(request, **kwargs):
        if "people/c123:" in request.uri:
            if failure == "reject":
                raise ContactFailure("Synthetic rejection")
            if failure == "connection":
                raise SyncError("Synthetic connection failure")
            if failure == "interrupt-before":
                raise KeyboardInterrupt
            result = original_write(request, **kwargs)
            if failure == "mismatch":
                result["urls"] = []
            if failure == "interrupt-after":
                raise KeyboardInterrupt
            return result
        return original_write(request, **kwargs)

    def get(resource, *args):
        if failure == "readback" and resource == "people/c123" and server.writes > baseline:
            raise SyncError("Synthetic readback failure")
        return original_get(resource, *args)

    monkeypatch.setattr(api, "write", write)
    monkeypatch.setattr(api, "get_contact", get)
    path = edit_file(tmp_path, {"urls": FIXTURE["urls"]})
    assert (
        cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path, "--apply"])
        == expected_code
    )
    assert bool(other.get("urls")) == second_saved
    assert "Contacts needing attention" in capsys.readouterr().out
    patches = [c for c in server.calls if c[0] == "PATCH"]
    assert sum(c[1].endswith("people/c123:updateContact") for c in patches) <= 1


def test_readback_mismatch_continues(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch)
    original_get = api.get_contact

    def get(resource, *args):
        person = original_get(resource, *args)
        if resource == "people/c123" and server.writes > baseline:
            person["urls"] = []
        return person

    monkeypatch.setattr(api, "get_contact", get)
    path = edit_file(tmp_path, {"urls": FIXTURE["urls"]})
    assert (
        cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path, "--apply"])
        == 3
    )
    assert other["urls"] == FIXTURE["urls"]
    assert server.writes == baseline + 2


def test_filters_and_identifiers_file(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch)
    ids = tmp_path / "contacts.txt"
    ids.write_text("c123\nc123\nc456\n")
    path = edit_file(tmp_path, {"urls": FIXTURE["urls"]})
    assert cli.main(["add-field", "--contact-file", str(ids), "--file", path, "--apply"]) == 0
    assert server.writes == baseline + 2
    assert cli.main(["remove-fields", "--name", "Example", "--clear", "urls", "--apply"]) == 0
    assert other["urls"] == server.person["urls"] == []
    assert server.writes == baseline + 4


def test_empty_and_overlapping_clear_and_target_modes_offline(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("connected"))
    path = edit_file(tmp_path, {"urls": FIXTURE["urls"]})
    assert cli.main(["remove-field", "--contact", "c123"]) == 1
    assert cli.main(["remove-field", "--contact", "c123", "--clear", "urls", "--file", path]) == 1
    assert cli.main(["add-field", "--contact", "c123", "--company", "Example", "--file", path]) == 1


def test_repeated_inputs_do_not_add_duplicates(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    path = edit_file(tmp_path, {"urls": FIXTURE["urls"] * 3})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.person["urls"] == FIXTURE["urls"]
    assert server.writes == baseline + 1


def test_fill_missing_company_detail_preserves_omitted_values(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["organizations"] = [{"name": "Example Company", "department": "QA"}]
    path = edit_file(tmp_path, {"organizations": [{"name": "example company", "title": "Tester"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.person["organizations"] == [
        {"name": "Example Company", "department": "QA", "title": "Tester"}
    ]
    assert server.writes == baseline + 1


def test_probe_fixture_and_multifield_transport_contract(server):
    from contacts_cli.contact_inputs import validate_contacts

    from .test_fixture_contract import fetch

    assert set(FIXTURE) == set(EDIT_FIELDS)
    assert validate_contacts(FIXTURE) == [FIXTURE]
    server.person.update(deepcopy(FIXTURE))
    before = deepcopy(server.person)
    body = {"metadata": {"sources": [{"etag": "wrong"}]}, "urls": [], "biographies": []}
    path = "/v1/people/c123:updateContact?updatePersonFields=urls,biographies"
    assert fetch(server, path, "PATCH", body)[0] == 400
    assert server.person == before
    body["metadata"]["sources"][0]["etag"] = before["metadata"]["sources"][0]["etag"]
    assert fetch(server, path, "PATCH", body)[0] == 200
    assert server.person["urls"] == server.person["biographies"] == []
    for field in set(EDIT_FIELDS) - {"urls", "biographies"}:
        assert server.person[field] == before[field]
    assert server.person["emailAddresses"] == before["emailAddresses"]


def test_final_cancel_after_all_conflicts(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "r", "r", "q"])
    for person in (server.person, other):
        person["urls"] = [{"value": "https://example.com", "type": "old"}]
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "new"}]})
    before = deepcopy((server.person, other))
    assert cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path]) == 0
    assert (server.person, other) == before
    assert server.writes == baseline


def test_apply_interactive_conflict_still_prompts(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch, ["r"])
    server.person["urls"] = [{"value": "https://example.com", "type": "old"}]
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "new"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.writes == baseline + 1
    assert server.person["urls"][0]["type"] == "new"


def test_birthdays_fill_missing_component_and_preserve_date(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["birthdays"] = [{"date": {"month": 2, "day": 3}}]
    path = edit_file(tmp_path, {"birthdays": [{"date": {"year": 2000}}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.person["birthdays"] == [{"date": {"year": 2000, "month": 2, "day": 3}}]
    assert server.writes == baseline + 1


def test_readonly_alias_and_nickname_default_noop(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["nicknames"] = [{"value": "J"}]
    path = edit_file(tmp_path, {"nicknames": [{"value": "J", "type": "DEFAULT"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.writes == baseline


def test_size_guard_before_auth(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("connected"))
    path = edit_file(tmp_path, {"nicknames": [{"value": str(n)} for n in range(501)]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 1


def test_combined_size_guard_no_writes(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["nicknames"] = [{"value": str(n)} for n in range(499)]
    path = edit_file(tmp_path, {"urls": FIXTURE["urls"]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path, "--apply"]) == 1
    assert server.writes == baseline


def test_duplicate_input_later_conflict_resolves_against_planned_state(
    api, server, monkeypatch, tmp_path
):
    _, _, baseline = setup(api, server, monkeypatch, ["all", "r", "y"])
    path = edit_file(
        tmp_path,
        {
            "urls": [
                {"value": "https://example.com", "type": "work"},
                {"value": "https://example.com", "type": "home"},
            ]
        },
    )
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["urls"] == [{"value": "https://example.com", "type": "home"}]
    assert server.writes == baseline + 1

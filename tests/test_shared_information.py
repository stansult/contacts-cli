"""Shared information preserves field boundaries and explicit recipient scopes."""

import json
from copy import deepcopy

import pytest
from googleapiclient.discovery_cache import get_static_doc

from contacts_cli.candidate_review import CandidatePlan
from contacts_cli.errors import SyncError
from contacts_cli.shared_information import (
    SharedAssignments,
    load_shared_file,
    model_information,
    organization_components,
    shared_entries,
)
from tests.test_candidate_review import candidates


def source():
    return {
        "organizations": [
            {
                "name": "Example Company",
                "location": "West",
                "title": "Manager",
                "department": "Sales",
            }
        ],
        "addresses": [{"city": "Example City", "countryCode": "US", "type": "work"}],
        "phoneNumbers": [{"value": "+1 202-555-0142 ext. 42", "type": "work"}],
        "userDefined": [{"key": "Team", "value": "Example"}],
    }


def test_file_keeps_intentional_components_and_phone(tmp_path):
    path = tmp_path / "shared.json"
    path.write_text(json.dumps(source()))
    assert load_shared_file(path) == source()


@pytest.mark.parametrize(
    "data",
    [
        {},
        [],
        {"names": [{"givenName": "Wrong"}]},
        {"emailAddresses": [{"value": "x@example.com"}]},
        {"organizations": []},
        {"phoneNumbers": [{"value": "+12025550142", "canonicalForm": "+12025550142"}]},
        {"userDefined": [{"key": "x", "value": "y", "metadata": {"primary": True}}]},
    ],
)
def test_file_rejects_empty_identity_and_generated_fields(data, tmp_path):
    path = tmp_path / "shared.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SyncError):
        load_shared_file(path)


def test_model_strips_generated_fields_without_mutating_source(server):
    person = deepcopy(server.person)
    person.update(source())
    person["phoneNumbers"][0].update(
        canonicalForm="+12025550142", metadata={"primary": True, "sourcePrimary": True}
    )
    person["organizations"][0]["formattedType"] = "Work"
    before = deepcopy(person)
    schemas = json.loads(get_static_doc("people", "v1"))["schemas"]
    copied = model_information(person, schemas)
    assert copied == {**source(), "biographies": before["biographies"]}
    assert person == before
    assert "names" not in copied and "emailAddresses" not in copied


def test_organization_defaults_and_selection_do_not_cross_entries():
    first, defaults = organization_components(source()["organizations"][0])
    assert [first[n - 1][0] for n in defaults] == ["name", "location"]
    second, defaults = organization_components({"name": "Other", "title": "Engineer"})
    assert dict(second)["title"] == "Engineer"
    assert defaults == [1]


def test_assignments_default_all_then_subsets_none_and_detached_projection():
    plan = CandidatePlan(candidates(), [1, 2, 4])
    entries = shared_entries(source())
    assignments = SharedAssignments(entries, plan)
    assignments.assign([1, 2], [2, 4])
    assignments.assign([3], [])
    people = assignments.people(plan)
    assert "organizations" not in people[1]
    assert people[2]["organizations"] == source()["organizations"]
    assert people[4]["addresses"] == source()["addresses"]
    assert all("phoneNumbers" not in p for p in people.values())
    assert all(p["userDefined"] == source()["userDefined"] for p in people.values())
    people[2]["organizations"][0]["name"] = "Edited"
    assert assignments.people(plan)[2]["organizations"][0]["name"] == "Example Company"
    assert "organizations" not in plan.people()[0]


def test_name_edits_retain_scopes_but_combining_invalidates_assignments():
    plan = CandidatePlan(candidates(), [1, 2])
    assignments = SharedAssignments(shared_entries(source()), plan)
    assignments.assign([1], [1])
    plan.choose_name(1, "Changed")
    assert assignments.people(plan)[1]["organizations"]
    plan.combine([1, 2])
    with pytest.raises(ValueError, match="changed"):
        assignments.people(plan)


@pytest.mark.parametrize("fields,recipients", [([99], [1]), ([1], [99]), ([], [1]), ([1, 1], [1])])
def test_invalid_assignment_cannot_change_scopes(fields, recipients):
    plan = CandidatePlan(candidates(), [1, 2])
    assignments = SharedAssignments(shared_entries(source()), plan)
    before = deepcopy(assignments.recipients)
    with pytest.raises(ValueError):
        assignments.assign(fields, recipients)
    assert assignments.recipients == before


def test_model_rejects_eligible_fields_from_another_source(server):
    person = deepcopy(server.person)
    person["organizations"] = [
        {"name": "Other source", "metadata": {"source": {"type": "PROFILE", "id": "other"}}}
    ]
    schemas = json.loads(get_static_doc("people", "v1"))["schemas"]
    with pytest.raises(SyncError, match="another source"):
        model_information(person, schemas)


def test_empty_model_projects_no_fields(server):
    person = deepcopy(server.person)
    for field in source().keys() | {"biographies", "urls"}:
        person.pop(field, None)
    schemas = json.loads(get_static_doc("people", "v1"))["schemas"]
    assert model_information(person, schemas) == {}


def test_company_information_is_scoped_and_overrides_shared_defaults():
    plan = CandidatePlan(candidates(), [1, 2])
    selected = {
        "organizations": [{"name": "Chosen", "location": "West"}],
        "urls": [{"value": "https://example.com"}],
    }
    plan.choose_company_information(1, "Chosen", selected)
    assignments = SharedAssignments(shared_entries(source()), plan)
    people = assignments.people(plan)
    assert people[1]["organizations"] == selected["organizations"]
    assert people[1]["urls"] == selected["urls"]
    assert "addresses" not in people[1] and "names" not in people[1]
    assert people[2]["organizations"] == source()["organizations"]
    selected["organizations"][0]["name"] = "Mutated"
    assert plan.people()[0]["organizations"][0]["name"] == "Chosen"


def test_company_information_combine_undo_and_name_edit():
    plan = CandidatePlan(candidates(), [1, 2])
    plan.choose_company_information(1, "Chosen", {"organizations": [{"name": "Chosen"}]})
    plan.combine([1, 2])
    assert plan.proposals[1].information is None
    plan.undo()
    assert plan.proposals[1].information is not None
    plan.choose_name(1, "Someone")
    assert plan.proposals[1].information is None

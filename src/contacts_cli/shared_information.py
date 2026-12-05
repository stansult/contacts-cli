"""Pure shared-field projection and recipient assignment; never contact identity or writes."""

import json
from copy import deepcopy
from dataclasses import dataclass

from googleapiclient.discovery_cache import get_static_doc

from .contact_inputs import SINGLETONS, invalid, load_json_file, validate_entry, validate_schema
from .contact_merge import entry_key, guard_size
from .core import validate_contact
from .duplicate import copy_body

SHARED_FIELDS = ("organizations", "addresses", "urls", "biographies", "phoneNumbers", "userDefined")


def validate_shared(data):
    if not isinstance(data, dict) or not data:
        invalid("Shared information", "expected one nonempty Person object")
    schemas = json.loads(get_static_doc("people", "v1"))["schemas"]
    for field, entries in data.items():
        if field not in SHARED_FIELDS:
            invalid(
                field, "unsupported shared field; supported fields: " + ", ".join(SHARED_FIELDS)
            )
        if not isinstance(entries, list) or not entries:
            invalid(field, "expected a nonempty array")
        if field in SINGLETONS and len(entries) > 1:
            invalid(field, "only one supplied entry is allowed")
        for index, entry in enumerate(entries):
            path = f"{field}[{index}]"
            validate_schema(entry, schemas["Person"]["properties"][field]["items"], schemas, path)
            validate_entry(field, entry, path)
    guard_size(data)
    return deepcopy(data)


def load_shared_file(path):
    return validate_shared(load_json_file(path, encoding="utf-8-sig"))


def without_metadata(value):
    if isinstance(value, dict):
        return {k: without_metadata(v) for k, v in value.items() if k != "metadata"}
    if isinstance(value, list):
        return [without_metadata(v) for v in value]
    return value


def model_information(person, schemas):
    """Project only eligible saved-contact fields, stripping all metadata, including primacy."""
    validate_contact(person)
    subset = {
        k: deepcopy(v)
        for k, v in person.items()
        if k in (*SHARED_FIELDS, "metadata", "resourceName")
    }
    body = without_metadata(copy_body(subset, schemas))
    return validate_shared(body) if body else {}


def organization_components(entry):
    # Keep each source organization together; all other supplied properties remain visible.
    keys = [k for k in ("name", "location", "department", "title") if k in entry]
    keys += [k for k in entry if k not in keys]
    components = [(key, deepcopy(entry[key])) for key in keys]
    defaults = [n for n, (key, _) in enumerate(components, 1) if key in {"name", "location"}]
    return components, defaults


@dataclass(frozen=True)
class SharedEntry:
    number: int
    field: str
    value: dict


def shared_entries(data):
    return [
        SharedEntry(n, field, deepcopy(value))
        for n, (field, value) in enumerate(
            ((field, value) for field, values in data.items() for value in values), 1
        )
    ]


class SharedAssignments:
    def __init__(self, entries, plan):
        self.entries = {entry.number: deepcopy(entry) for entry in entries}
        self.identities = {n: proposal.sources for n, proposal in plan.proposals.items()}
        self.recipients = {n: tuple(self.identities) for n in self.entries}

    def assign(self, numbers, recipients):
        if (
            not numbers
            or len(set(numbers)) != len(numbers)
            or not set(numbers) <= self.entries.keys()
            or not set(recipients) <= self.identities.keys()
        ):
            raise ValueError("Use displayed shared-entry and proposed-contact numbers.")
        selected = tuple(n for n in self.identities if n in recipients)
        for number in numbers:
            self.recipients[number] = selected

    def effective_recipients(self, number, plan):
        return tuple(n for n in self.recipients[number] if plan.proposals[n].information is None)

    def people(self, plan):
        if self.identities != {n: p.sources for n, p in plan.proposals.items()}:
            raise ValueError("Candidates changed; select shared information and recipients again.")
        people = dict(zip(plan.proposals, plan.people(), strict=True))
        for number, entry in self.entries.items():
            for recipient in self.effective_recipients(number, plan):
                people[recipient].setdefault(entry.field, []).append(deepcopy(entry.value))
        for number, person in people.items():
            company = plan.proposals[number].company
            if company and plan.proposals[number].information is None:
                # The first organization is the bare company chosen in name review.
                # Replace only that placeholder with selected model/file details for the
                # same company. Preserve distinct roles and other explicitly selected companies.
                key = entry_key("organizations", {"name": company})
                supplied = person["organizations"][1:]
                if any(entry_key("organizations", entry) == key for entry in supplied):
                    organizations = []
                    for entry in supplied:
                        if entry_key("organizations", entry) == key:
                            entry = {**entry, "name": company}
                        if entry not in organizations:
                            organizations.append(entry)
                    person["organizations"] = organizations
            guard_size(person)
        return people


@dataclass(frozen=True)
class SharedSource:
    data: dict
    title: str
    model: bool

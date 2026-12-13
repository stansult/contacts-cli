"""Partial Person edits and removal selectors, independent of creation identity rules."""

from copy import deepcopy

from .contact_inputs import SINGLETONS, invalid, load_json_file, validate_entry, validate_schema
from .contact_merge import guard_size
from .errors import SyncError
from .field_schema import (
    entry_schema,
    inline_value,
    path_schema,
    people_schemas,
    writable_properties,
)

EDIT_FIELDS = (
    "names",
    "organizations",
    "addresses",
    "urls",
    "biographies",
    "birthdays",
    "events",
    "nicknames",
    "userDefined",
    "emailAddresses",
    "phoneNumbers",
)


# Only first properties need a family. Inside a group, real property names win.
FIELD_ALIASES = {
    "company": "organizations.name",
    "organization": "organizations.name",
    "title": "organizations.title",
    "department": "organizations.department",
    "street": "addresses.streetAddress",
    "city": "addresses.city",
    "state": "addresses.region",
    "zip": "addresses.postalCode",
    "country": "addresses.country",
    "website": "urls.value",
    "url": "urls.value",
    "notes": "biographies.value",
    "note": "biographies.value",
    "nickname": "nicknames.value",
    "email": "emailAddresses.value",
    "phone": "phoneNumbers.value",
    "name": "names.unstructuredName",
}


def inline_entry(group, number, schemas):
    location = f"--field #{number}"
    if not group or len(group) % 2:
        invalid(location, "expected property/value pairs")
    first = group[0]
    field = FIELD_ALIASES.get(first, first).split(".", 1)[0]
    if field not in EDIT_FIELDS:
        invalid(
            f"{location} ({first})",
            "start with a field path or alias; use list-fields to see supported fields",
        )
    properties = writable_properties(entry_schema(field, schemas), schemas)
    entry = {}
    seen = set()
    for index in range(0, len(group), 2):
        key, raw = group[index : index + 2]
        where = f"{location} ({key})"
        if index and key.split(".", 1)[0] in properties:
            parts = key.split(".")
        else:
            root, *parts = FIELD_ALIASES.get(key, key).split(".")
            if root in EDIT_FIELDS and root != field:
                invalid(where, f"belongs to {root}, not {field}; start another --field")
            if root != field:
                parts = key.split(".")
        if not parts and len(group) != 2:
            invalid(where, "supply a whole entry object on its own or use property/value pairs")
        schema = path_schema(field, parts, schemas, where)
        path = tuple(parts)
        if path in seen:
            invalid(where, "duplicate property; start another --field for a separate entry")
        if any(path[: len(other)] == other or other[: len(path)] == path for other in seen):
            invalid(where, "overlapping object and property paths; supply each property once")
        seen.add(path)
        value = inline_value(raw, schema, schemas, where)
        if not parts:
            return field, value
        target = entry
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = value
    return field, entry


def load_field_edits(path, *, remove=False, clear=(), fields=()):
    if path is not None and fields:
        raise SyncError("--field cannot be combined with --file.")
    clear = list(dict.fromkeys(clear))
    if any(field not in EDIT_FIELDS for field in clear):
        raise SyncError("--clear supports only: " + ", ".join(EDIT_FIELDS))
    if clear and not remove:
        raise SyncError("--clear is only supported by remove-field.")
    data = {}
    if path is not None:
        data = load_json_file(path, encoding="utf-8-sig")
        if not isinstance(data, dict) or not data:
            invalid("Edit file", "expected one nonempty Person object, not an array")
    schemas = people_schemas()
    for number, group in enumerate(fields, 1):
        field, entry = inline_entry(group, number, schemas)
        data.setdefault(field, []).append(entry)
    if not data and not clear:
        raise SyncError("Supply --field or --file" + (" or --clear." if remove else "."))
    for field, entries in data.items():
        if field not in EDIT_FIELDS:
            invalid(
                field,
                "unsupported edit field; use the existing specialized commands for those fields",
            )
        if field in clear:
            invalid(field, "cannot combine --clear with selectors for the same field")
        if not isinstance(entries, list) or not entries:
            invalid(field, "expected a nonempty array; use remove-field --clear to clear a field")
        if not remove and field in SINGLETONS and len(entries) > 1:
            invalid(field, "only one supplied entry is allowed")
        for index, entry in enumerate(entries):
            location = f"{field}[{index}]"
            if fields:
                location = "--field " + location
            validate_schema(
                entry,
                schemas["Person"]["properties"][field]["items"],
                schemas,
                location,
                partial_dates=remove,
            )
            if not remove:
                validate_entry(field, entry, location)
            elif field in {"emailAddresses", "phoneNumbers"} and "value" in entry:
                validate_entry(field, {"value": entry["value"]}, location)
            elif field == "addresses" and "countryCode" in entry:
                # Preserve the creation contract for this code, without requiring an address.
                validate_entry(
                    field, {"city": "selector", "countryCode": entry["countryCode"]}, location
                )
    guard_size(data)
    return deepcopy(data), clear

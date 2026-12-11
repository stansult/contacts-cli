"""Partial Person edits and removal selectors, independent of creation identity rules."""

from copy import deepcopy

from .contact_inputs import SINGLETONS, invalid, load_json_file, validate_entry, validate_schema
from .contact_merge import guard_size
from .errors import SyncError
from .field_schema import inline_value, path_schema, people_schemas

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
    for number, (field_path, value) in enumerate(fields, 1):
        field, *parts = field_path.split(".")
        location = f"--field #{number} ({field_path})"
        if field not in EDIT_FIELDS:
            invalid(location, "unsupported edit field; use list-fields to see supported fields")
        schema = path_schema(field, parts, schemas, location)
        entry = inline_value(value, schema, schemas, location)
        for key in reversed(parts):
            entry = {key: entry}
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

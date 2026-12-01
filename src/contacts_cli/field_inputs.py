"""Partial Person edits and removal selectors, independent of creation identity rules."""

import json
from copy import deepcopy

from googleapiclient.discovery_cache import get_static_doc

from .contact_inputs import SINGLETONS, invalid, unique_keys, validate_entry, validate_schema
from .contact_merge import guard_size
from .errors import SyncError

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


def load_field_edits(path, *, remove=False, clear=()):
    clear = list(dict.fromkeys(clear))
    if any(field not in EDIT_FIELDS for field in clear):
        raise SyncError("--clear supports only: " + ", ".join(EDIT_FIELDS))
    if clear and not remove:
        raise SyncError("--clear is only supported by remove-field.")
    data = {}
    if path is not None:
        try:
            data = json.loads(
                path.expanduser().read_text(encoding="utf-8-sig"),
                object_pairs_hook=unique_keys,
                parse_constant=lambda value: invalid("JSON", f"invalid constant {value}"),
            )
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            raise SyncError(f"{path}: could not read valid UTF-8 JSON: {exc}") from exc
        if not isinstance(data, dict) or not data:
            invalid("Edit file", "expected one nonempty Person object, not an array")
    if not data and not clear:
        raise SyncError("Supply --file" + (" or --clear." if remove else "."))
    schemas = json.loads(get_static_doc("people", "v1"))["schemas"]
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

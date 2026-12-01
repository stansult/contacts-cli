"""Generic edit merging, without import-only marker handling for custom fields."""

from copy import deepcopy

from .core import address_key
from .custom_fields import addition_changes
from .merge_conflicts import merge_values as merge_import_values


def merge_values(existing, incoming, *, resolver=None, details=None):
    result, changes, conflicts = deepcopy(existing), [], []
    for field, entries in incoming.items():
        if field == "emailAddresses":
            entries = [
                entry
                for entry in entries
                if not any(
                    email_request(entry).items() <= email_request(saved).items()
                    for saved in result.get(field, [])
                )
            ]

        if field == "userDefined":
            additions, _ = addition_changes(
                result.get(field, []), [(entry["key"], entry["value"]) for entry in entries]
            )
            if additions:
                result.setdefault(field, []).extend(additions)
                changes.extend(f"Add Custom field: {e['key']} — {e['value']}" for e in additions)
        else:
            result, added, issues = merge_import_values(
                result, {field: entries}, resolver=resolver, details=details
            )
            changes.extend(added)
            conflicts.extend(issues)
    return result, changes, conflicts


def email_request(entry):
    """Compare supplied email properties without treating identity case as new data."""
    return {
        key: address_key(value) if key == "value" else value
        for key, value in entry.items()
        if key != "metadata"
    }

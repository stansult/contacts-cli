"""Generic edit merging, without import-only marker handling for custom fields."""

from copy import deepcopy

from .custom_fields import addition_changes
from .merge_conflicts import merge_values as merge_import_values


def merge_values(existing, incoming, *, resolver=None, details=None):
    result, changes, conflicts = deepcopy(existing), [], []
    for field, entries in incoming.items():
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

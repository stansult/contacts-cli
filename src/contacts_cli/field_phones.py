"""Phone identity adapter for partial JSON; import and specialized contracts stay separate."""

from copy import deepcopy

from .errors import SyncError
from .merge_conflicts import Conflict, MergeCancelled
from .phone_edit import phone_identity
from .phone_inputs import resolved_phone_key


def phone_request(entry, saved):
    return {
        key: resolved_phone_key(value, saved) if key == "value" else value
        for key, value in entry.items()
        if key not in {"metadata", "canonicalForm"}
    }


def merge_phones(values, entries, *, resolver=None, details=None):
    values, changes, conflicts = deepcopy(values), [], []
    for new in entries:
        key = resolved_phone_key(new["value"], values)
        indices = [i for i, old in enumerate(values) if phone_identity(old) == key]
        if any(
            all(old.get(k) == v for k, v in new.items() if k != "value")
            for old in (values[i] for i in indices)
        ):
            continue
        if not indices:
            values.append(deepcopy(new))
            changes.append(f"Add Phone: {new['value']}")
            continue
        if len(indices) == 1 and all(
            not values[indices[0]].get(k) or values[indices[0]][k] == v
            for k, v in new.items()
            if k != "value"
        ):
            values[indices[0]].update({k: v for k, v in new.items() if k != "value"})
            changes.append(f"Fill Phone: {new['value']}")
            continue
        reasons = [f"Phone: saved entries differ from requested properties for {new['value']}"]
        conflict = Conflict(
            "phoneNumbers", indices, [deepcopy(values[i]) for i in indices], deepcopy(new), reasons
        )
        if details is not None:
            details.append(conflict)
        action = resolver(conflict) if resolver else "k"
        action, position = action if isinstance(action, tuple) else (action, 0)
        if action == "q":
            raise MergeCancelled
        if action == "k":
            conflicts.extend(reasons)
        elif action == "b":
            values.append(deepcopy(new))
            changes.append(f"Keep both Phone entries; add: {new['value']}")
        elif action == "r" and 0 <= position < len(indices):
            values[indices[position]].update({k: v for k, v in new.items() if k != "value"})
            changes.append(f"Replace Phone properties: {new['value']}")
        else:
            raise SyncError("Unsupported merge conflict choice.")
    return values, changes, conflicts

"""Durable write evidence, never persisted approval or automatic mutation replay."""

import hashlib
import json
import re
from uuid import uuid4

from .candidate_review_ui import CancelReview, answer
from .collection_reconcile import find_matches
from .contact_matches import contact_title
from .contact_merge import choose_target
from .duplicate import READ_FIELDS
from .errors import SyncError
from .output import emit, emit_list


def body_digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def operation_key(kind, sources, body):
    return json.dumps(
        {
            "v": 1,
            "attempt": uuid4().hex,
            "kind": kind,
            "sources": sorted(set(sources)),
            "digest": body_digest(body),
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def operation_data(row):
    try:
        data = json.loads(row["operation"])
        if (
            not isinstance(data, dict)
            or data["v"] != 1
            or data["kind"] not in {"create", "merge", "label"}
            or not isinstance(data["sources"], list)
            or any(type(n) is not int or n < 1 for n in data["sources"])
            or not re.fullmatch(r"[0-9a-f]{32}", data["attempt"])
            or not re.fullmatch(r"[0-9a-f]{64}", data["digest"])
            or row["status"] not in {"pending", "verified", "unverified", "failed", "reconciled"}
        ):
            raise ValueError
        return data
    except (ValueError, KeyError, TypeError):
        raise SyncError(
            "Unrecognized save evidence; keep this scan for diagnosis. No writes attempted."
        ) from None


def reconcile_outcomes(api, session, saved, *, interactive):
    """Explicitly reconcile uncertain writes; return known contact ownership by source ID."""
    pins = {}
    candidates = {item["number"]: item for item in session.candidates()}
    for row in session.outcomes():
        data = operation_data(row)
        target = row["target"]
        if not set(data["sources"]) <= candidates.keys():
            raise SyncError(
                "Save evidence references missing candidates; keep this scan for diagnosis."
            )
        if target is not None and not re.fullmatch(
            r"contactGroups/[A-Za-z0-9_-]+"
            if data["kind"] == "label"
            else r"people/[A-Za-z0-9_-]+",
            target,
        ):
            raise SyncError("Invalid saved target in local evidence; no writes attempted.")
        if row["status"] in {"pending", "unverified"}:
            if not interactive:
                raise SyncError(
                    "A previous save is unverified. Resume in a terminal to reconcile it; no writes attempted."
                )
            emit("")
            emit("A previous save needs reconciliation before continuing.")
            emit(
                f"Operation: {data['kind']}"
                + (f"; known target: {target}" if target else "; target unknown"),
                primary=False,
            )
            found = []
            if data["kind"] != "label":
                identity = {
                    "emailAddresses": [
                        {"value": candidates[n]["email"]}
                        for n in data["sources"]
                        if n in candidates
                    ]
                }
                found = [item for item in find_matches(identity, saved) if "email" in item[2]]
                if target and not any(r == target for r, _, _ in found):
                    person = api.get_contact(target, READ_FIELDS)
                    found.append((target, person, ["previous save"]))
                if found:
                    emit_list(
                        "Possible saved results",
                        [
                            (i, f"{contact_title(p)} ({r.removeprefix('people/')})")
                            for i, (r, p, _) in enumerate(found, 1)
                        ],
                    )
            else:
                from .label_data import active_user_labels, contact_groups, label_identity

                groups = active_user_labels(contact_groups(api))
                matched = [
                    g
                    for g in groups
                    if g.get("resourceName") == target
                    or body_digest(g.get("name")) == data["digest"]
                ]
                if len(matched) == 1:
                    name, target = label_identity(matched[0])
                    emit(f"Existing contact label: {name} ({target})", primary=False)
                elif len(matched) > 1:
                    raise SyncError(
                        "Previous label creation has ambiguous results; inspect Google Contacts before retrying."
                    )
                else:
                    target = None
            emit(
                "Check Google Contacts before choosing. This does not verify the previous field values.",
                primary=False,
            )
            while True:
                if found or data["kind"] == "label" and target:
                    emit(
                        "  r   Use the existing result and review current values",
                        primary=False,
                        menu=True,
                    )
                emit(
                    "  n   I checked: the operation did not save\n  q   Cancel",
                    primary=False,
                    menu=True,
                )
                value = answer("Choose an option (Enter = cancel): ").casefold()
                if value in {"", "q"}:
                    raise CancelReview
                if value == "n":
                    session.record_outcome(row["operation"], "failed", target)
                    target = None
                    break
                if value == "r" and (found or data["kind"] == "label" and target):
                    if found:
                        target = choose_target(found)
                        if target is None:
                            raise CancelReview
                    session.record_outcome(row["operation"], "reconciled", target)
                    break
                emit("Choose an available option.")
        if target and data["kind"] != "label" and row["status"] != "failed":
            for number in data["sources"]:
                pins.setdefault(number, set()).add(target)
    return pins

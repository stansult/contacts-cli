"""Generic entry edits with shared review, precise field masks, and verified batch saves."""

import sys
from copy import deepcopy
from dataclasses import dataclass

from .contact_inputs import names_match
from .contact_matches import normalized
from .contact_merge import comparable, guard_size
from .contact_resolution import describe_contact, read_resolved_contact, resolve_batch_contacts
from .core import _stable, address_key, contact_source, validate_contact
from .custom_fields import selector_matches as custom_selector_matches
from .duplicate import COPY_FIELDS, READ_FIELDS, copy_body
from .errors import ContactFailure, ContactVerificationFailure, SyncError, WriteUnverified
from .field_edit_ui import confirm, proposal_groups, selected_changes
from .field_phones import phone_request
from .field_values import email_request, merge_values
from .merge_conflicts import MergeCancelled, choose_conflict
from .output import emit, preview_block
from .phone_edit import phone_identity
from .phone_inputs import resolved_phone_key
from .progress import StageProgress
from .selection import select_numbers


@dataclass
class FieldChange:
    contact: int
    field: str
    entry: dict
    index: int | None = None
    case_differs: bool = False


def selector_matches(field, selector, entry, *, phone_entries=None):
    """AND supplied properties, recursively; no globbing or implicit missing-field match."""
    if field == "userDefined":
        return custom_selector_matches(entry, selector)
    for key, value in selector.items():
        actual = entry.get(key)
        if isinstance(value, dict):
            if not isinstance(actual, dict) or not selector_matches(field, value, actual):
                return False
        elif field == "organizations" and key == "name":
            if not isinstance(actual, str) or normalized(value) != normalized(actual):
                return False
        elif field == "names" and key == "unstructuredName":
            # Full-name selectors remain usable when Google returns only parsed components.
            full = entry.get("unstructuredName") or entry.get("displayName")
            if not full:
                full = " ".join(
                    entry[k] for k in ("givenName", "middleName", "familyName") if entry.get(k)
                ).strip()
            if value != full:
                return False
        elif field == "emailAddresses" and key == "value":
            if not isinstance(actual, str) or address_key(actual) != address_key(value):
                return False
        elif field == "phoneNumbers" and key == "value":
            if phone_identity(entry) != resolved_phone_key(value, phone_entries or [entry]):
                return False
        elif actual != value:
            return False
    return True


def candidates(people, bodies, edits, clear, *, remove):
    choices = {}
    for number in people:
        body = bodies[number]
        for field in dict.fromkeys([*edits, *clear]):
            if remove:
                for index, entry in enumerate(body.get(field, [])):
                    source_entry = people[number].get(field, [])[index]
                    if field in clear or any(
                        selector_matches(
                            field,
                            selector,
                            source_entry,
                            phone_entries=people[number].get("phoneNumbers", []),
                        )
                        for selector in edits[field]
                    ):
                        differs = (
                            field == "userDefined"
                            and field not in clear
                            and not any(
                                custom_selector_matches(source_entry, selector, exact=True)
                                for selector in edits[field]
                            )
                        )
                        choices[len(choices) + 1] = FieldChange(
                            number, field, entry, index, case_differs=differs
                        )
            else:
                # Keep supplied order, but suppress identical repeated requests.
                seen = []
                for entry in edits[field]:
                    identity = (
                        phone_request(entry, body.get(field, []))
                        if field == "phoneNumbers"
                        else email_request(entry)
                        if field == "emailAddresses"
                        else entry
                    )
                    if identity in seen:
                        continue
                    seen.append(identity)
                    details = []
                    after, _, _ = merge_values(body, {field: [entry]}, details=details)
                    if after != body or details:
                        choices[len(choices) + 1] = FieldChange(number, field, entry)
    return choices


def build_plans(choices, selected, bodies, *, remove, resolver, decisions=None):
    from .field_change_groups import conflict_fingerprint

    def resolve_choice(number, conflict):
        recorded = (decisions or {}).get(number)
        if recorded and recorded[0] == conflict_fingerprint(conflict):
            return recorded[1]
        return resolver(choices[number].contact, conflict)

    planned = {}
    if remove:
        positions = {}
        for n in selected:
            choice = choices[n]
            positions.setdefault(choice.contact, {}).setdefault(choice.field, set()).add(
                choice.index
            )
        for number, fields in positions.items():
            after = deepcopy(bodies[number])
            for field, indices in fields.items():
                after[field] = [e for index, e in enumerate(after[field]) if index not in indices]
            planned[number] = after
    else:
        for n in selected:
            choice = choices[n]
            before = planned.get(choice.contact, bodies[choice.contact])
            after, _, _ = merge_values(
                before,
                {choice.field: [choice.entry]},
                resolver=lambda c, number=n: resolve_choice(number, c),
            )
            guard_size(after)
            planned[choice.contact] = after
    return {n: body for n, body in planned.items() if body != bodies[n]}


def changed_fields(before, after):
    return [
        field
        for field in dict.fromkeys([*before, *after])
        if before.get(field, []) != after.get(field, [])
    ]


def equivalent(field, expected, actual):
    """Allow known Google-generated representations, never arbitrary extra writable data."""
    if field == "phoneNumbers":
        expected, actual = dict(expected), dict(actual)
        expected.pop("canonicalForm", None)
        actual.pop("canonicalForm", None)
    if field == "names":
        return names_match([expected], [actual])
    expected, actual = comparable(field, [expected])[0], comparable(field, [actual])[0]
    if field == "addresses" and "formattedValue" not in expected:
        actual.pop("formattedValue", None)
    if field == "biographies":
        expected.setdefault("contentType", "TEXT_PLAIN")
        actual.setdefault("contentType", "TEXT_PLAIN")
    return expected == actual


def edit_body(person, schemas):
    """Retain read-only phone aliases for matching, stripped before update requests."""
    body = copy_body(person, schemas)
    # copy_body already rejects entries belonging to another source.
    phones = person.get("phoneNumbers", [])
    for entry, original in zip(body.get("phoneNumbers", []), phones, strict=True):
        if original.get("canonicalForm"):
            entry["canonicalForm"] = original["canonicalForm"]
    return body


def verify_edit(original, before, expected, saved, schemas):
    validate_contact(saved)
    if contact_source(saved)["id"] != contact_source(original)["id"]:
        raise SyncError("Saved field edit returned a different contact source.")
    actual = edit_body(saved, schemas)
    changed = set(changed_fields(before, expected))
    for field in COPY_FIELDS.split(","):
        wanted, observed = expected.get(field, []), actual.get(field, [])
        if len(wanted) != len(observed):
            raise SyncError(f"Saved {field} entry count differs from the preview.")
        remaining = list(observed)
        # Match explicit primary entries first so equal nonprimary duplicates cannot consume them.
        for entry in sorted(
            wanted, key=lambda e: bool(e.get("metadata", {}).get("sourcePrimary")), reverse=True
        ):
            primary = entry.get("metadata", {}).get("sourcePrimary", False)
            for index, item in enumerate(remaining):
                matches = (
                    equivalent(field, entry, item)
                    if field in changed
                    else _stable(entry) == _stable(item)
                )
                if matches and (not primary or item.get("metadata", {}).get("sourcePrimary")):
                    remaining.pop(index)
                    break
            else:
                raise SyncError(
                    f"Saved {field} values or retained primary choice differ from the preview."
                )
    if _stable(original.get("photos", [])) != _stable(saved.get("photos", [])):
        raise SyncError("Contact photo changed during field editing.")


def apply_edit(api, original, before, expected):
    fields = changed_fields(before, expected)
    if not fields:
        return
    schemas = api.people._rootDesc["schemas"]
    latest = api.get_contact(original["resourceName"], READ_FIELDS)
    if latest != original:
        raise ContactFailure("Contact changed since preview; no update made. Rerun preview.")
    guard_size(expected)
    body = {
        "resourceName": original["resourceName"],
        "metadata": {"sources": [deepcopy(contact_source(original))]},
        **{field: expected.get(field, []) for field in fields},
    }
    if "phoneNumbers" in body:
        body["phoneNumbers"] = [
            {k: v for k, v in entry.items() if k != "canonicalForm"}
            for entry in body["phoneNumbers"]
        ]
    saved = api.write(
        api.people.people().updateContact(
            resourceName=original["resourceName"],
            updatePersonFields=",".join(fields),
            personFields=READ_FIELDS,
            sources=["READ_SOURCE_TYPE_CONTACT"],
            body=body,
        )
    )
    try:
        verify_edit(original, before, expected, saved, schemas)
    except SyncError as exc:
        raise ContactVerificationFailure(
            f"Field edit was submitted but response verification failed: {exc}"
        ) from exc
    try:
        saved = api.get_contact(saved["resourceName"], READ_FIELDS)
    except SyncError as exc:
        raise WriteUnverified(f"Field edit was submitted but readback failed: {exc}") from exc
    try:
        verify_edit(original, before, expected, saved, schemas)
    except SyncError as exc:
        raise ContactVerificationFailure(
            f"Field edit was submitted but readback verification failed: {exc}"
        ) from exc


def save_edits(api, people, bodies, plans, *, unchanged, unselected):
    verified = failed = unverified = attempted = status = 0
    for position, (number, expected) in enumerate(plans.items(), 1):
        attempted += 1
        emit(
            f"Updating fields on contact {position} of {len(plans)}: {describe_contact(people[number])}…"
        )
        api.write_started = False
        try:
            apply_edit(api, people[number], bodies[number], expected)
        except ContactVerificationFailure as exc:
            unverified += 1
            status = 3
            emit(f"Contact #{number} unverified: {exc}")
        except ContactFailure as exc:
            failed += 1
            status = max(status, 1)
            emit(f"Contact #{number} failed: {exc}")
        except (SyncError, KeyboardInterrupt) as exc:
            interrupted = isinstance(exc, KeyboardInterrupt)
            uncertain = isinstance(exc, WriteUnverified) or (interrupted and api.write_started)
            unverified += int(uncertain)
            failed += int(not uncertain)
            status = 130 if interrupted else 3 if unverified else 1
            emit(f"Stopped at contact #{number}: {str(exc) or 'Interrupted'}")
            break
        else:
            verified += 1
    with preview_block():
        emit(
            f"Saved and verified field changes on {verified} {'contact' if verified == 1 else 'contacts'}."
            if verified
            else "No field changes verified."
        )
        issues = [
            f"{n} {label}"
            for n, label in (
                (failed, "failed"),
                (unverified, "unverified"),
                (len(plans) - attempted, "not attempted"),
            )
            if n
        ]
        if issues:
            emit("Contacts needing attention: " + "; ".join(issues) + ".")
        if unchanged:
            emit(f"Left {unchanged} {'contact' if unchanged == 1 else 'contacts'} unchanged.")
        if unselected:
            emit(f"Skipped {unselected} unselected {'contact' if unselected == 1 else 'contacts'}.")
        if status and (verified or unverified):
            emit(
                "Completed changes remain saved. Review failed or unverified contacts before retrying."
            )
    return status


def run_field_edit(args, api):
    remove = args.command == "remove-field"
    resources = resolve_batch_contacts(api, args, show_matches=False)
    if resources is None:
        emit("Cancelled; no changes made.")
        return 0
    if not resources:
        emit("No contacts selected; no changes made.")
        return 0
    schemas = api.people._rootDesc["schemas"]
    people, bodies = {}, {}
    with StageProgress() as progress:
        progress.start("Reading current contact fields")
        for resource, number in resources.items():
            person = read_resolved_contact(api, resource, READ_FIELDS)
            if person is not None:
                validate_contact(person)
                bodies[number] = edit_body(person, schemas)
                people[number] = person
    edits, clear = args.field_edits
    choices = candidates(people, bodies, edits, clear, remove=remove)
    if not choices:
        emit(
            f"No {'matching fields to remove' if remove else 'field changes needed'} across {len(people)} {'contact' if len(people) == 1 else 'contacts'}; no changes made."
        )
        return 0

    from .field_change_groups import conflict_fingerprint

    previewed_conflict = None

    def preview():
        nonlocal previewed_conflict
        emit("", primary=False)
        from .field_edit_ui import custom_addition_context

        with preview_block():
            shown = proposal_groups(choices, people, bodies, remove=remove)
            previewed_conflict = (
                (next(iter(choices.values())).contact, conflict_fingerprint(shown))
                if shown is not None
                else None
            )
            if not remove:
                custom_addition_context(choices, people, bodies)

    preview()
    interactive = all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))
    if not interactive and not args.apply:
        emit("Preview only; no changes made. Use --apply to save conflict-free changes.")
        return 0

    def resolve(number, conflict):
        nonlocal previewed_conflict
        reuse_preview = previewed_conflict == (number, conflict_fingerprint(conflict))
        previewed_conflict = None  # Reuse only the immediately preceding exact proposal.
        if not interactive:
            raise SyncError(
                "Field conflict requires interactive review; --apply does not resolve conflicts. No changes made."
            )
        from .list_view import ACTIVE_LISTS

        views = ACTIVE_LISTS.get()
        if views is not None and views.after_answer:
            views.render("", [], None)  # Discard the preceding group before individual review.
        with preview_block():
            if not reuse_preview:
                emit(f"\nContact: {describe_contact(people[number])}")
            # The next review/selected preview owns the separating blank line.
            return choose_conflict(
                conflict, separate_response=False, show_details=not reuse_preview
            )

    while True:
        selected = list(choices)
        can_reselect = len(choices) > 1
        if not args.apply and can_reselect:
            emit("", primary=False)
            selected = select_numbers(choices, noun="field edits")
            if selected is None:
                emit("Cancelled; no changes made.")
                return 0
        try:
            from .field_change_groups import review_field_groups

            decisions = (
                review_field_groups(
                    choices, selected, people, bodies, apply=args.apply, resolver=resolve
                )
                if interactive and not remove
                else {}
            )
            plans = build_plans(
                choices, selected, bodies, remove=remove, resolver=resolve, decisions=decisions
            )
        except MergeCancelled:
            emit("Cancelled; no changes made.")
            return 0
        if not plans:
            emit("No field changes selected; no changes made.")
            return 0
        question, action = selected_changes(
            people, bodies, plans, choices=choices, selected=selected
        )
        if not args.apply:
            answer = confirm(question, action, can_reselect=can_reselect)
            if answer == "q":
                emit("Cancelled; no changes made.")
                return 0
            if answer == "n":
                preview()
                continue
        chosen_contacts = {choices[n].contact for n in selected}
        unselected = len({c.contact for c in choices.values()} - chosen_contacts)
        return save_edits(
            api,
            people,
            bodies,
            plans,
            unchanged=len(people) - len(plans) - unselected,
            unselected=unselected,
        )

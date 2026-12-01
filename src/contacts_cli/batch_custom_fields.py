"""Shared batch custom-field reads, guarded saving, and removal review."""

import sys

from .contact_resolution import describe_contact, read_resolved_contact, resolve_batch_contacts
from .core import CONTACT_FIELDS, field_update_body
from .custom_fields import (
    entries,
    removal_groups,
    removal_matches,
    removal_rows,
    run_custom_field,
    verify_custom_fields,
)
from .errors import ContactFailure, ContactVerificationFailure, SyncError, WriteUnverified
from .output import emit, emit_list, preview_block
from .progress import StageProgress
from .selection import review_selection


def read_people(args, api, action):
    resources = resolve_batch_contacts(api, args, show_matches=False)
    if resources is None:
        emit("Cancelled; no changes made.")
        return None
    if not resources:
        emit("No contacts selected; no changes made.")
        return None
    people = {}
    with StageProgress() as progress:
        progress.start(
            "Reading contact" if len(resources) == 1 else "Reading current custom fields"
        )
        for resource, number in resources.items():
            person = read_resolved_contact(api, resource, CONTACT_FIELDS)
            if person is not None:
                people[number] = person
    if not people:
        emit("No contacts selected; no changes made.")
        return None
    return people


def run_remove_fields(args, api, confirm, heading):
    people = read_people(args, api, "removal")
    if not people:
        return 0
    if len(people) == 1:
        person = next(iter(people.values()))
        args.contact = person["resourceName"]
        return run_custom_field(args, api, confirm, heading, person)

    current, grouped, choices = {}, {False: [], True: []}, {}
    for number, person in people.items():
        values = current[number] = entries(person)
        matches, similar = removal_matches(values, args.key, args.value)
        for differs, values in ((False, matches), (True, similar)):
            groups = removal_groups(values)
            for (pair, occurrences), (_, text) in zip(groups, removal_rows(groups), strict=True):
                grouped[differs].append(
                    (
                        number,
                        pair,
                        len(occurrences),
                        f"{text} — {describe_contact(person)}",
                        differs,
                    )
                )
    for item in grouped[False] + grouped[True]:
        choices[len(choices) + 1] = item
    if not choices:
        emit(f"No matching custom fields found across {len(people)} contacts; no changes made.")
        return 0

    def show(numbers, title, groups=False):
        count = sum(choices[n][2] for n in numbers)
        contacts = len({choices[n][0] for n in numbers})
        emit("", primary=False)
        emit_list(
            title,
            [] if groups else [(n, choices[n][3]) for n in numbers],
            total=count,
            suffix=f" across {contacts} {'contact' if contacts == 1 else 'contacts'}",
        )
        if groups:
            for differs, label in (
                (False, "Exact matches"),
                (True, "Similar entries (case differs)"),
            ):
                subset = [n for n in numbers if choices[n][4] == differs]
                if subset:
                    emit("", primary=False)
                    emit_list(
                        label,
                        [(n, choices[n][3]) for n in subset],
                        total=sum(choices[n][2] for n in subset),
                        primary=False,
                    )

    all_numbers = list(choices)
    show(
        all_numbers,
        "Removing custom fields" if args.apply else "Proposed custom field removals",
        groups=True,
    )

    def plans_for(numbers):
        pairs = {}
        for n in numbers:
            contact, pair, *_ = choices[n]
            pairs.setdefault(contact, set()).add(pair)
        plans = {}
        for contact in people:
            if contact not in pairs:
                continue
            selected = pairs[contact]
            expected = [e for e in current[contact] if (e["key"], e["value"]) not in selected]
            body = field_update_body(people[contact], "userDefined", expected)
            plans[contact] = (
                people[contact],
                expected,
                body,
                len(current[contact]) - len(expected),
            )
        return plans

    plans = plans_for(all_numbers)

    def preview(numbers):
        nonlocal plans
        plans = plans_for(numbers)
        if numbers != all_numbers:
            show(numbers, "Selected custom field removals")

    def question(_):
        count = sum(plan[3] for plan in plans.values())
        return (
            f"Remove {count} custom field {'entry' if count == 1 else 'entries'} "
            f"from {len(plans)} {'contact' if len(plans) == 1 else 'contacts'}?"
        )

    if not args.apply:
        if not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
            emit("Preview only; no changes made. Use --apply to save changes.")
            return 0
        selected = review_selection(
            [(n, item[3]) for n, item in choices.items()],
            noun="custom fields",
            heading="Selected custom field removals",
            unit=("entry", "entries"),
            question=question,
            action="Remove selected custom fields",
            preview=preview,
        )
        if selected is None:
            emit("Cancelled; no changes made.")
            return 0
    matched = {item[0] for item in choices.values()}
    return save_changes(
        api, plans, unchanged=len(people) - len(matched), unselected=len(matched) - len(plans)
    )


def save_changes(api, plans, *, unchanged, unselected, remove=True):
    progress = "Removing custom fields from" if remove else "Adding custom fields to"
    completed = "Removed" if remove else "Added"
    verified = failed = unverified = attempted = changed = 0
    status = 0
    for position, (number, (person, expected, body, count)) in enumerate(plans.items(), 1):
        attempted += 1
        emit(f"{progress} contact {position} of {len(plans)}: {describe_contact(person)}…")
        api.write_started = False

        def verify(saved, person=person, expected=expected):
            try:
                verify_custom_fields(person, expected, saved)
            except SyncError as exc:
                raise ContactVerificationFailure(str(exc)) from exc

        try:
            api.apply_field_change(person, body, verify, "userDefined")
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
            changed += count
    with preview_block():
        if verified:
            emit(
                f"{completed} and verified {changed} custom field "
                f"{'entry' if changed == 1 else 'entries'} on "
                f"{verified} {'contact' if verified == 1 else 'contacts'}."
            )
        else:
            emit("No custom field changes verified.")
        issues = [
            f"{count} {label}"
            for count, label in (
                (failed, "failed"),
                (unverified, "unverified"),
                (len(plans) - attempted, "not attempted"),
            )
            if count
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

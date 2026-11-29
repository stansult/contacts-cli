"""Plan individual email occurrence removals across resolved contacts."""

import sys

from .contact_resolution import describe_contact, read_resolved_contact, resolve_batch_contacts
from .core import CONTACT_FIELDS, email_update_body
from .email_edit import (
    is_primary,
    make_duplicate_removal_plan,
    make_edit_plan,
    select_removals,
    verify_edit,
)
from .email_edit_ui import edit_choices
from .errors import ContactFailure, ContactVerificationFailure, SyncError, WriteUnverified
from .output import email_rows, emit, emit_list
from .progress import StageProgress
from .selection import review_selection


def run_remove_contacts(args, api, single):
    resources = resolve_batch_contacts(api, args, show_matches=False)
    if resources is None:
        emit("Cancelled; no changes made.")
        return 0
    if not resources:
        emit("No contacts selected; no changes made.")
        return 0
    if len(resources) == 1:
        resource = next(iter(resources))
        emit("Reading contact…", file=sys.stderr)
        person = read_resolved_contact(api, resource, CONTACT_FIELDS)
        if person is None:
            emit("No contacts selected; no changes made.")
            return 0
        args.contact = resource
        return single(args, api, person)
    people = {}
    with StageProgress() as progress:
        progress.start("Reading contacts for email removal")
        for resource, number in resources.items():
            person = read_resolved_contact(api, resource, CONTACT_FIELDS)
            if person is not None:
                people[number] = person
    if not people:
        emit("No contacts selected; no changes made.")
        return 0
    if len(people) == 1:
        person = next(iter(people.values()))
        args.contact = person["resourceName"]
        return single(args, api, person)

    plans, choices, unchanged, kept, absent = {}, {}, [], [], []
    for contact_number, person in people.items():
        plan = (
            make_duplicate_removal_plan(person)
            if args.duplicates
            else make_edit_plan(person, args.entries, remove=True)
        )
        plans[contact_number] = plan
        description = describe_contact(person)
        entries = edit_choices(plan, remove=True)
        if not entries:
            unchanged.append((contact_number, description))
        for index, text, _ in entries:
            choices[len(choices) + 1] = (contact_number, index, f"{text} — {description}")
        for index in plan.duplicate_kept:
            entry = person["emailAddresses"][index]
            text = email_rows([entry])[0][1]
            kept.append(f"{text}{' (primary)' if is_primary(entry) else ''} — {description}")
        if plan.absent:
            absent.append(f"{description}\n     " + "; ".join(plan.absent))

    def show(numbers, title):
        count = len({choices[n][0] for n in numbers})
        emit("", primary=False)
        emit_list(
            title,
            [(n, choices[n][2]) for n in numbers],
            unit=("email entry", "email entries"),
            suffix=f" across {count} {'contact' if count == 1 else 'contacts'}",
        )

    if args.duplicates and not choices:
        emit(f"No duplicate email entries found across {len(people)} contacts; no changes made.")
        return 0

    selected = list(choices)
    show(selected, "Removing" if args.apply else "Proposed removals")
    # Informational numbers follow all selectable numbers and never collide with them.
    next_number = len(choices) + 1
    for title, values, unit in (
        ("Kept entries", kept, ("entry", "entries")),
        ("Not found by contact", absent, ("contact", "contacts")),
        (
            "No duplicate email entries" if args.duplicates else "No matching email entries",
            [text for _, text in unchanged],
            ("contact", "contacts"),
        ),
    ):
        if values:
            emit_list(
                title,
                enumerate(values, next_number),
                unit=unit,
                note="Informational only; these numbers cannot be selected." if choices else None,
            )
            next_number += len(values)
    if not choices:
        emit("No email removals needed; no changes made.")
        return 0

    def selected_plans(numbers):
        indexes = {}
        for n in numbers:
            contact, index, _ = choices[n]
            indexes.setdefault(contact, []).append(index)
        return {
            contact: select_removals(plans[contact], values) for contact, values in indexes.items()
        }

    chosen_plans = selected_plans(selected)

    def validate(plans):
        for plan in plans.values():
            email_update_body(plan.person, plan.emails)

    def preview(numbers):
        nonlocal chosen_plans
        chosen_plans = selected_plans(numbers)
        validate(chosen_plans)
        if numbers != selected:
            show(numbers, "Selected removals")

    def question(count):
        contacts = len(chosen_plans)
        return (
            f"Remove {count} email {'entry' if count == 1 else 'entries'} "
            f"from {contacts} {'contact' if contacts == 1 else 'contacts'}?"
        )

    interactive = all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))
    if not args.apply:
        if not interactive:
            validate(chosen_plans)
            emit("Preview only; no changes made. Use --apply to save changes.")
            return 0
        selected = review_selection(
            [(n, item[2]) for n, item in choices.items()],
            noun="email entries",
            heading="Selected removals",
            unit=("email entry", "email entries"),
            question=question,
            action="Remove selected email entries",
            preview=preview,
        )
        if selected is None:
            emit("Cancelled; no changes made.")
            return 0
    validate(chosen_plans)
    return save_removals(
        api,
        chosen_plans,
        unchanged=len(unchanged),
        unselected=len({item[0] for item in choices.values()}) - len(chosen_plans),
    )


def save_removals(api, plans, *, unchanged=0, unselected=0):
    verified = failed = unverified = attempted = removed = 0
    status = 0
    for position, (number, plan) in enumerate(plans.items(), 1):
        attempted += 1
        emit(
            f"Removing emails from contact {position} of {len(plans)}: {describe_contact(plan.person)}…"
        )
        api.write_started = False

        def verify(saved, plan=plan):
            try:
                verify_edit(plan, saved)
            except SyncError as exc:
                raise ContactVerificationFailure(str(exc)) from exc

        try:
            api.apply_email_change(plan.person, email_update_body(plan.person, plan.emails), verify)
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
            removed += len(plan.removed)
    emit(f"Removed and verified {removed} email {'entry' if removed == 1 else 'entries'}.")
    emit(
        f"Contacts: {verified} verified; {failed} failed; {unverified} unverified; "
        f"{len(plans) - attempted} not attempted."
    )
    if unchanged or unselected:
        emit(f"Contacts unchanged: {unchanged}; not selected: {unselected}.")
    if status and (verified or unverified):
        emit(
            "Completed changes remain saved. Review failed or unverified contacts before retrying."
        )
    return status

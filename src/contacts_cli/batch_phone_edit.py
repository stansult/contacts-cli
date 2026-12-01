"""Shared phone target reads, removal review, and guarded batch saving."""

import sys

from .contact_resolution import describe_contact, read_resolved_contact, resolve_batch_contacts
from .core import CONTACT_FIELDS, field_update_body
from .errors import ContactFailure, ContactVerificationFailure, SyncError, WriteUnverified
from .output import emit, emit_list, preview_block
from .phone_edit import phone_entries, phone_text, run_phone, verify_phones
from .phone_inputs import removal_candidates
from .progress import StageProgress
from .selection import review_selection


def read_phone_people(args, api):
    resources = resolve_batch_contacts(api, args, show_matches=False)
    if resources is None:
        emit("Cancelled; no changes made.")
        return {}
    if not resources:
        emit("No contacts selected; no changes made.")
        return {}
    people = {}
    with StageProgress() as progress:
        progress.start(
            "Reading contact" if len(resources) == 1 else "Reading current phone numbers"
        )
        for resource, number in resources.items():
            person = read_resolved_contact(api, resource, CONTACT_FIELDS)
            if person is not None:
                people[number] = person
    if not people:
        emit("No contacts selected; no changes made.")
        return {}
    return people


def run_remove_phones(args, api, confirm, heading):
    people = read_phone_people(args, api)
    if not people:
        return 0
    if len(people) == 1:
        person = next(iter(people.values()))
        args.contact = person["resourceName"]
        return run_phone(args, api, confirm, heading, person)

    entries, choices, kept, unchanged, not_found = {}, {}, [], [], []
    for number, person in people.items():
        values = entries[number] = phone_entries(person)
        candidates, survivors, missing = removal_candidates(values, args)
        description = describe_contact(person)
        not_found.extend(f"{value} — {description}" for value in missing)
        if not candidates:
            unchanged.append(description)
        for index in candidates:
            choices[len(choices) + 1] = (
                number,
                index,
                f"{phone_text(values[index])} — {description}",
            )
        kept.extend(f"{phone_text(values[i])} — {description}" for i in survivors)
    if not choices:
        emit(
            f"No {'duplicate' if args.duplicates else 'matching'} phone entries found across {len(people)} contacts; no changes made."
        )
        return 0

    @preview_block()
    def show(numbers, title):
        count = len({choices[n][0] for n in numbers})
        emit("", primary=False)
        emit_list(
            title,
            [(n, choices[n][2]) for n in numbers],
            unit=("phone entry", "phone entries"),
            suffix=f" across {count} {'contact' if count == 1 else 'contacts'}",
        )

    all_numbers = list(choices)
    with preview_block():
        show(
            all_numbers,
            ("Removing duplicate phones" if args.apply else "Proposed duplicate phone removals")
            if args.duplicates
            else ("Removing phone entries" if args.apply else "Proposed phone removals"),
        )
        next_number = len(choices) + 1
        for title, values, unit in (
            ("Kept entries", kept, ("entry", "entries")),
            (
                "No duplicate phone entries" if args.duplicates else "No matching phone entries",
                unchanged,
                ("contact", "contacts"),
            ),
            ("Not found", not_found, ("input", "inputs")),
        ):
            if values:
                emit("", primary=False)
                emit_list(
                    title,
                    enumerate(values, next_number),
                    unit=unit,
                    numbered=False,
                )
                next_number += len(values)

    def plans_for(numbers):
        indexes = {}
        for n in numbers:
            contact, index, _ = choices[n]
            indexes.setdefault(contact, set()).add(index)
        plans = {}
        for contact, removed in indexes.items():
            expected = [entry for i, entry in enumerate(entries[contact]) if i not in removed]
            body = field_update_body(people[contact], "phoneNumbers", expected)
            plans[contact] = (people[contact], expected, body, len(removed))
        return plans

    plans = plans_for(all_numbers)

    def preview(numbers):
        nonlocal plans
        plans = plans_for(numbers)
        if numbers != all_numbers:
            show(numbers, "Selected phone removals")

    def question(count):
        return (
            f"Remove {count} phone {'entry' if count == 1 else 'entries'} "
            f"from {len(plans)} {'contact' if len(plans) == 1 else 'contacts'}?"
        )

    if not args.apply:
        if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
            emit("Preview only; no changes made. Use --apply to remove phone entries.")
            return 0
        selected = review_selection(
            [(n, item[2]) for n, item in choices.items()],
            noun="phone entries",
            heading="Selected phone removals",
            unit=("phone entry", "phone entries"),
            question=question,
            action="Remove selected phone entries",
            preview=preview,
        )
        if selected is None:
            emit("Cancelled; no changes made.")
            return 0
    return save_phone_changes(
        api,
        plans,
        unchanged=len(unchanged),
        unselected=len({item[0] for item in choices.values()}) - len(plans),
    )


def save_phone_changes(api, plans, *, unchanged, unselected, additions=None):
    verified = failed = unverified = attempted = removed = 0
    status = 0
    added = updated = 0
    for position, (number, (person, expected, body, count)) in enumerate(plans.items(), 1):
        attempted += 1
        emit(
            f"{'Removing phones from' if additions is None else 'Updating phones on'} contact {position} of {len(plans)}: {describe_contact(person)}…"
        )
        api.write_started = False

        def verify(saved, person=person, expected=expected):
            try:
                verify_phones(person, expected, saved)
            except SyncError as exc:
                raise ContactVerificationFailure(str(exc)) from exc

        try:
            api.apply_field_change(person, body, verify, "phoneNumbers")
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
            removed += count
            if additions is not None:
                a, u = additions[number]
                added += a
                updated += u
    with preview_block():
        contacts = f"{verified} {'contact' if verified == 1 else 'contacts'}"
        if not verified:
            emit("No phone changes verified.")
        elif additions is None:
            emit(
                f"Removed and verified {removed} phone {'entry' if removed == 1 else 'entries'} from {contacts}."
            )
        elif added and updated:
            emit(
                f"Added {added} phone {'entry' if added == 1 else 'entries'} and updated {updated}; verified on {contacts}."
            )
        else:
            count = added or updated
            emit(
                f"{'Added' if added else 'Updated'} and verified {count} phone {'entry' if count == 1 else 'entries'} on {contacts}."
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

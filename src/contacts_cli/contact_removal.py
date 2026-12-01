"""Whole-contact removal, with explicit review and Google Contacts Trash recovery."""

import sys

from .contact_resolution import describe_contact, read_resolved_contact, resolve_batch_contacts
from .core import CONTACT_FIELDS
from .errors import ContactFailure, ContactVerificationFailure, SyncError, WriteUnverified
from .output import emit, emit_list, preview_block
from .progress import StageProgress
from .selection import review_selection

TRASH_URL = "https://contacts.google.com/trash"


def recovery_guidance():
    """Keep preview and outcome recovery instructions consistent."""
    emit(f"To restore deleted contacts, open {TRASH_URL} and choose Recover.")
    emit("Contacts remain in Trash for 30 days unless permanently deleted sooner.")


def removal_row(person):
    """Keep identifying values visible without numbering fields as selectable contacts."""
    lines = [describe_contact(person)]
    for field, label in (("emailAddresses", "Email"), ("phoneNumbers", "Phone")):
        values = dict.fromkeys(
            entry["value"] for entry in person.get(field, []) if entry.get("value")
        )
        lines.extend(f"\t{label}: {value}" for value in values)
    return "\n".join(lines)


def run_remove_contacts(args, api):
    resources = resolve_batch_contacts(api, args, show_matches=False)
    if resources is None:
        emit("Cancelled; no changes made.")
        return 0
    people = {}
    if resources:
        with StageProgress() as progress:
            progress.start("Reading contacts for removal")
            for resource, number in resources.items():
                person = read_resolved_contact(api, resource, CONTACT_FIELDS)
                if person is not None:
                    people[number] = person
    if not people:
        emit("No contacts to remove; no changes made.")
        return 0
    rows = [(number, removal_row(person)) for number, person in people.items()]
    emit("", primary=False)
    with preview_block():
        emit_list("Contacts to move to Trash", rows, unit=("contact", "contacts"))
        emit("Selected contacts will be moved to Google Contacts Trash.")
        recovery_guidance()
    selected = list(people)
    if not args.apply:
        if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
            emit("Preview only; no changes made. Use --apply to move these contacts to Trash.")
            return 0
        selected = review_selection(
            rows,
            noun="contacts to remove",
            heading="Selected contacts to move to Trash",
            selection_heading="Contacts to move to Trash",
            unit=("contact", "contacts"),
            question=lambda count: (
                "Move this contact to Google Contacts Trash?"
                if count == 1
                else f"Move these {count} contacts to Google Contacts Trash?"
            ),
            action="Move selected contacts to Trash",
        )
        if selected is None:
            emit("Cancelled; no changes made.")
            return 0
    return save_removals(
        api, {n: people[n] for n in selected}, unselected=len(people) - len(selected)
    )


def save_removals(api, people, *, unselected):
    verified = missing = failed = unverified = attempted = status = 0
    for position, (number, person) in enumerate(people.items(), 1):
        attempted += 1
        emit(f"Moving contact {position} of {len(people)} to Trash: {describe_contact(person)}…")
        api.write_started = False
        try:
            changed = api.remove_contact(person)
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
            verified += int(changed)
            missing += int(not changed)
    with preview_block():
        emit(
            f"Removed and verified {verified} {'contact' if verified == 1 else 'contacts'}."
            if verified
            else "No contact removals verified."
        )
        if missing:
            emit(
                f"Already absent before removal: {missing} {'contact' if missing == 1 else 'contacts'}; no deletion sent."
            )
        issues = [
            f"{count} {label}"
            for count, label in (
                (failed, "failed"),
                (unverified, "unverified"),
                (len(people) - attempted, "not attempted"),
            )
            if count
        ]
        if issues:
            emit("Contacts needing attention: " + "; ".join(issues) + ".")
        if unselected:
            emit(f"Skipped {unselected} unselected {'contact' if unselected == 1 else 'contacts'}.")
        if verified or unverified:
            recovery_guidance()
        if unverified:
            emit(
                "Inspect Google Contacts and Trash before retrying; unverified removals may have succeeded."
            )
    return status

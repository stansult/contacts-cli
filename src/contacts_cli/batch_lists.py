"""Read-only batch field listings with shared contact resolution and outcome reporting."""

import re

from .contact_matches import contact_title
from .contact_resolution import read_resolved_contact, resolve_batch_contacts
from .core import CONTACT_FIELDS
from .errors import SyncError
from .label_data import contact_groups, memberships
from .label_edit import LABEL_FIELDS, label_rows
from .list_view import ACTIVE_LISTS
from .output import email_rows, emit, emit_list
from .phone_edit import phone_entries, phone_rows
from .progress import StageProgress

LIST_COMMANDS = {"list-email", "list-phone", "list-label"}


def run_field_lists(args, api, heading):
    resources = resolve_batch_contacts(api, args, show_matches=False)
    if resources is None:
        emit("Cancelled; no changes made.")
        return 0
    if not resources:
        emit("No contacts selected; nothing to list.")
        return 0
    multiple = len(resources) > 1
    listed = skipped = failed = 0
    labels = None
    status = 0
    results = []
    with StageProgress() as progress:
        if multiple:
            field_name = {
                "list-email": "email addresses",
                "list-phone": "phone numbers",
                "list-label": "contact labels",
            }[args.command]
            progress.start(
                f"Reading current {field_name}", details=f"0 of {len(resources)} contacts"
            )
        for resource, number in resources.items():
            try:
                if multiple:
                    progress.update(f"{listed + skipped + 1} of {len(resources)} contacts")
                else:
                    emit("Reading contact…")
                fields = LABEL_FIELDS if args.command == "list-label" else CONTACT_FIELDS
                person = read_resolved_contact(api, resource, fields)
                if person is None:
                    skipped += 1
                    continue
                if args.command == "list-email":
                    title, rows, unit = (
                        "Email addresses",
                        email_rows(person.get("emailAddresses", [])),
                        ("entry", "entries"),
                    )
                elif args.command == "list-phone":
                    title, rows, unit = (
                        "Phone numbers",
                        phone_rows(phone_entries(person)),
                        ("entry", "entries"),
                    )
                else:
                    if labels is None:
                        if not multiple:
                            emit("Reading contact labels…")
                        labels = contact_groups(api)
                    title, rows, unit = (
                        "Labels",
                        label_rows(labels, memberships(person)),
                        ("label", "labels"),
                    )
                # Keep complete earlier results available if a later read fails.
                if multiple:
                    text = f"{contact_title(person)} ({resource.removeprefix('people/')})"
                    prefix = "\t" if args.command == "list-phone" else "- "
                    details = [
                        prefix + re.sub(r"\[duplicate of #\d+\]", "[duplicate]", value)
                        for _, value in rows
                    ]
                    if details:
                        text += "\n" + "\n".join(details)
                    else:
                        text += f" — No {title.lower()}"
                    results.append((number, text.rstrip()))
                else:
                    emit(heading(person) + "\n", primary=False)
                    views = ACTIVE_LISTS.get()
                    if views is not None:
                        views.page_context = heading(person)
                    emit_list(title, rows, unit=unit)
                listed += 1
            except (SyncError, KeyboardInterrupt) as exc:
                failed += 1
                interrupted = isinstance(exc, KeyboardInterrupt)
                status = 130 if interrupted else 1
                emit(
                    ("\n" if interrupted else "")
                    + f"Listing incomplete at contact #{number}: "
                    + ("interrupted." if interrupted else str(exc))
                )
                break
        if multiple:
            if status:
                progress.finish(status="interrupted" if status == 130 else "failed")
            else:
                progress.details = ""
                progress.finish(f"Read details for {listed} contacts")
            emit("", primary=False)
    if multiple and results:
        title = {
            "list-email": "Email addresses",
            "list-phone": "Phone numbers",
            "list-label": "Labels",
        }[args.command]
        emit_list(
            title + " by contact", results, unit=("contact", "contacts"), compact=status != 130
        )
    if skipped or status:
        emit(
            f"Contacts: {listed} listed; {skipped} skipped; {failed} failed; "
            f"{len(resources) - listed - skipped - failed} not attempted."
        )
    return status

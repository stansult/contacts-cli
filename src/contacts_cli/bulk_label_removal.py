"""Review individual contact-label removals using one shared label catalog."""

import sys

from .bulk_labels import save_label_plans
from .contact_resolution import describe_contact, read_resolved_contact
from .label_edit import LABEL_FIELDS, memberships
from .label_removal import resolve_removals
from .output import emit, emit_list, preview_block
from .selection import review_selection


def run_bulk_removals(args, api, resources, confirm):
    emit("Reading current contact labels…")
    people = [
        person
        for resource in resources
        if (person := read_resolved_contact(api, resource, LABEL_FIELDS)) is not None
    ]
    if not people:
        emit("No contacts selected; no changes made.")
        return 0
    current = set().union(*(memberships(person) for person in people))
    labels, _, kinds = resolve_removals(api, args.label, memberships=current)
    entries = {}
    by_contact = {}
    unchanged = []
    for person in people:
        number = resources[person["resourceName"]]
        names = [name for name, group in labels.items() if group in memberships(person)]
        if not names:
            unchanged.append((number, describe_contact(person)))
            continue
        by_contact[number] = person
        for name in names:
            entries[len(entries) + 1] = (number, name)
    if not entries:
        emit(
            f"No matching labels found across {len(people)} {'contact' if len(people) == 1 else 'contacts'}; no changes made."
        )
        return 0
    with preview_block():
        if unchanged:
            emit_list(
                "No matching labels",
                unchanged,
                unit=("contact", "contacts"),
                numbered=False,
            )

        # Each row is one selectable membership, including its target contact.
        def rows_for(numbers):
            rows = []
            for i in numbers:
                contact, name = entries[i]
                text = name + (" — case differs" if kinds[name] == 2 else "")
                # Each choice retains its target when viewed on another page or in a subset.
                rows.append((i, f"{text} — {describe_contact(by_contact[contact])}"))
            return rows

        def show(numbers, title):
            count = len({entries[i][0] for i in numbers})
            emit("", primary=False)
            emit_list(title, rows_for(numbers), unit=("removal", "removals"))
            emit(f"Across {count} {'contact' if count == 1 else 'contacts'}.", primary=False)

        show(list(entries), "Removing labels" if args.apply else "Proposed label removals")
    selected = list(entries)
    selected_contacts = len(by_contact)

    def preview(numbers):
        nonlocal selected_contacts
        selected_contacts = len({entries[i][0] for i in numbers})
        if numbers != list(entries):
            show(numbers, "Selected label removals")

    def question(count):
        return (
            f"Remove {count} {'label membership' if count == 1 else 'label memberships'} "
            f"from {selected_contacts} {'contact' if selected_contacts == 1 else 'contacts'}?"
        )

    if not args.apply:
        if all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
            selected = review_selection(
                rows_for(entries),
                noun="label removals",
                heading="Selected label removals",
                unit=("removal", "removals"),
                question=question,
                action="Remove selected labels",
                preview=preview,
            )
            if selected is None:
                emit("Cancelled; no changes made.")
                return 0
        elif not confirm(question(len(entries))):
            emit("Preview only; no changes made. Use --apply to remove labels.")
            return 0
    plans = {}
    for i in selected:
        number, name = entries[i]
        plans.setdefault(number, (by_contact[number], []))[1].append(name)
    return save_label_plans(
        api,
        plans,
        list(plans),
        labels,
        remove=True,
        unchanged=len(unchanged),
        unselected=len(by_contact) - len(plans),
    )

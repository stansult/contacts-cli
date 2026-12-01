"""Select common email changes before resolving per-contact conflicts."""

import sys

from .batch_email_edit import read_people, save_changes
from .contact_resolution import describe_contact
from .core import address_key, email_update_body
from .email_conflicts import EmailConflictReview, EmailReviewCancelled
from .email_edit import make_edit_plan
from .email_edit_ui import edit_choices
from .output import emit, emit_list, preview_block
from .selection import select_numbers
from .timing import read_input


def change_counts(plans):
    added = sum(len(plan.added) for plan in plans.values())
    updated = sum(len(plan.updates) for plan in plans.values())
    return added, updated


def count_text(added, updated):
    return "; ".join(
        f"{count} {singular if count == 1 else plural}"
        for count, singular, plural in (
            (added, "addition", "additions"),
            (updated, "update", "updates"),
        )
        if count
    )


def confirm_changes(count, contacts, *, can_reselect, kind="email"):
    if not can_reselect:
        emit(
            f"Apply {count} {kind} {'change' if count == 1 else 'changes'} "
            f"to {contacts} {'contact' if contacts == 1 else 'contacts'}? [y/N] ",
            end="",
        )
        try:
            return "y" if read_input().strip().casefold() in {"y", "yes"} else "q"
        except EOFError:
            return "q"
    emit(
        f"Apply {count} {kind} {'change' if count == 1 else 'changes'} "
        f"to {contacts} {'contact' if contacts == 1 else 'contacts'}?"
    )
    emit(
        f"  y   Apply selected {kind} changes\n"
        + ("  n   Return to selection\n" if can_reselect else "  n   Cancel\n")
        + "  q   Cancel",
        primary=False,
        menu=True,
    )
    while True:
        default = "return to selection" if can_reselect else "cancel"
        emit(f"Choose an option (Enter = {default}): ", end="", primary=False)
        try:
            answer = read_input().strip().casefold()
        except EOFError:
            return "q"
        if answer in {"y", "yes"}:
            return "y"
        if answer == "q":
            return "q"
        if answer in {"", "n", "no"}:
            return "n" if can_reselect else "q"
        emit("Choose y, n, or q.")


def run_add_contacts(args, api, single):
    people = read_people(args, api, "addition")
    if not people:
        return 0
    if len(people) == 1:
        person = next(iter(people.values()))
        args.contact = person["resourceName"]
        return single(args, api, person)

    interactive = all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr))
    inputs, conflicts, choices = {}, {}, {}
    kept = 0
    for number, person in people.items():
        entries = args.entries
        if args.from_url:
            existing = {address_key(e["value"]) for e in person.get("emailAddresses", [])}
            entries = [e for e in entries if address_key(e[0]) not in existing]
        inputs[number] = entries

        def collect(address, matches, label, number=number):
            conflicts[number, address_key(address)] = len(matches) > 1
            return bool(args.replace_existing or (interactive and not args.apply))

        # Validate every contact before selection; collect conflicts without asking.
        plan = make_edit_plan(person, entries, resolve=collect)
        kept += len(plan.skipped)
        if not interactive and not args.apply:
            email_update_body(plan.person, plan.emails)
        for address, text, kind in edit_choices(plan, remove=False):
            first, *details = text.split("\n")
            lines = [
                describe_contact(person),
                "\t" + ("Add: " if kind == "add" else "Email: ") + first,
            ]
            if (number, address_key(address)) in conflicts and not args.replace_existing:
                update = next(
                    u for u in plan.updates if address_key(u.after["value"]) == address_key(address)
                )
                requested = update.after.get("type") or "(no label)"
                if len(update.before) > 1:
                    details = [
                        f"Duplicate entries: {len(update.before)}",
                        f"Requested: one entry — {requested}",
                    ]
                else:
                    saved = update.before[0].get("type") or "(no label)"
                    details = [f"Label differs: {saved} → {requested}"]
            lines.extend("\t" + line.strip() for line in details)
            choices[len(choices) + 1] = (number, address, "\n".join(lines))
    if not choices:
        emit(f"No email changes needed across {len(people)} contacts; no changes made.")
        if kept:
            emit(
                f"Kept existing entries for {kept} conflicting {'email' if kept == 1 else 'emails'}.",
                primary=False,
            )
        return 0

    all_numbers = list(choices)
    rows = [(n, item[2]) for n, item in choices.items()]
    contact_count = len({item[0] for item in choices.values()})
    with preview_block():
        emit("", primary=False)
        emit_list(
            "Email changes to apply" if args.apply else "Proposed email changes",
            rows,
            unit=("change", "changes"),
            suffix=f" across {contact_count} {'contact' if contact_count == 1 else 'contacts'}",
        )
        if kept:
            emit(
                f"Kept existing entries for {kept} conflicting {'email' if kept == 1 else 'emails'}."
            )
    if not interactive and not args.apply:
        emit("Preview only; no changes made. Use --apply to save changes.")
        return 0

    can_reselect = len(choices) > 1
    pending_review = not args.replace_existing and any(
        (number, address_key(address)) in conflicts for number, address, _ in choices.values()
    )
    while True:
        if pending_review:
            emit(
                "\nYou’ll choose whether to replace or keep existing entries for selected conflicts.",
                primary=False,
            )
        selected = all_numbers
        if interactive and not args.apply and can_reselect:
            emit("", primary=False)
            selected = select_numbers(all_numbers, noun="email changes", separate_response=True)
            if selected is None:
                emit("Cancelled; no changes made.")
                return 0
        keys = {}
        for n in selected:
            number, address, _ = choices[n]
            keys.setdefault(number, set()).add(address_key(address))
        reviewer = EmailConflictReview(
            args,
            interactive=interactive,
            pending=sum(
                (number, key) in conflicts for number, values in keys.items() for key in values
            ),
            pending_duplicates=sum(
                conflicts.get((number, key), False)
                for number, values in keys.items()
                for key in values
            ),
            batch=True,
        )
        chosen, kept_conflicts = {}, 0
        try:
            for number, person in people.items():
                if number not in keys:
                    continue
                plan = make_edit_plan(
                    person,
                    [entry for entry in inputs[number] if address_key(entry[0]) in keys[number]],
                    resolve=lambda address, matches, label, person=person, reviewer=reviewer: (
                        reviewer.resolve(address, matches, label, person=person)
                    ),
                )
                kept_conflicts += len(plan.skipped)
                if plan.changes:
                    email_update_body(plan.person, plan.emails)
                    chosen[number] = plan
        except EmailReviewCancelled:
            emit("Cancelled; no changes made.")
            return 0
        if not chosen:
            emit("No email changes selected; no changes made.")
            return 0
        added, updated = change_counts(chosen)
        if not args.apply:
            if can_reselect or any(
                (number, key) in conflicts for number, values in keys.items() for key in values
            ):
                ending = (
                    "; all remaining conflicts accepted." if reviewer.all_choice is True else "."
                )
                emit(
                    f"Selected email changes: {count_text(added, updated)} "
                    f"across {len(chosen)} {'contact' if len(chosen) == 1 else 'contacts'}{ending}"
                )
            if kept_conflicts:
                emit(
                    f"Kept existing entries for {kept_conflicts} conflicting {'email' if kept_conflicts == 1 else 'emails'}.",
                    primary=False,
                )
            answer = confirm_changes(added + updated, len(chosen), can_reselect=can_reselect)
            if answer == "q":
                emit("Cancelled; no changes made.")
                return 0
            if answer == "n":
                emit("", primary=False)
                emit_list(
                    "Proposed email changes",
                    rows,
                    unit=("change", "changes"),
                    suffix=f" across {contact_count} {'contact' if contact_count == 1 else 'contacts'}",
                )
                continue
        break

    eligible = {item[0] for item in choices.values()}
    unselected = len(eligible - keys.keys())
    return save_changes(
        api,
        chosen,
        unchanged=len(people) - len(chosen) - unselected,
        unselected=unselected,
        remove=False,
    )

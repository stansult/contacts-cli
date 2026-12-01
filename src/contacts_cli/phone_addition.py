"""Plan phone additions before selection and review only selected label conflicts."""

import sys
from copy import deepcopy
from dataclasses import dataclass

from .batch_email_addition import confirm_changes, count_text
from .batch_phone_edit import read_phone_people, save_phone_changes
from .contact_resolution import describe_contact
from .core import field_update_body
from .email_conflicts import EmailConflictReview, EmailReviewCancelled
from .email_edit import is_primary
from .output import emit, emit_list, preview_block
from .phone_edit import phone_entries, phone_identity, phone_text
from .phone_inputs import resolved_phone_inputs
from .selection import select_numbers


@dataclass
class PhoneChange:
    number: int
    indexes: list
    replacement: dict
    conflict: bool
    text: str


def phone_changes(person, inputs, number):
    entries = phone_entries(person)
    changes = []
    for key, (value, label, _) in resolved_phone_inputs(inputs, entries).items():
        indexes = [i for i, entry in enumerate(entries) if phone_identity(entry) == key]
        if not indexes:
            replacement = {"value": value}
            if label:
                replacement["type"] = label
            changes.append(
                PhoneChange(number, [], replacement, False, f"Add: {phone_text(replacement)}")
            )
            continue
        before = [entries[i] for i in indexes]
        if len(before) == 1 and (before[0].get("type") or "").casefold() == label.casefold():
            continue
        survivor = next((entry for entry in before if is_primary(entry)), before[0])
        replacement = deepcopy(survivor)
        replacement.pop("type", None)
        # Google's translated label follows the editable type; never send an old translation.
        replacement.pop("formattedType", None)
        if label:
            replacement["type"] = label
        conflict = len(before) > 1 or bool(before[0].get("type"))
        if len(before) > 1:
            detail = f"Combine {len(before)} entries into one — {label or '(no label)'}"
        elif not before[0].get("type"):
            detail = f"Add label: {label}"
        elif not label:
            detail = f"Remove label: {before[0]['type']}"
        else:
            detail = f"Label differs: {before[0]['type']} → {label}"
        changes.append(
            PhoneChange(
                number, indexes, replacement, conflict, f"Phone: {survivor['value']}\n\t{detail}"
            )
        )
    return entries, changes


def build_plans(people, entries, changes):
    by_contact = {}
    for change in changes:
        by_contact.setdefault(change.number, []).append(change)
    plans, counts = {}, {}
    for number, selected in by_contact.items():
        values = entries[number]
        removed = {i for c in selected for i in c.indexes}
        replacements = {min(c.indexes): c.replacement for c in selected if c.indexes}
        expected = []
        for i, entry in enumerate(values):
            if i in replacements:
                expected.append(deepcopy(replacements[i]))
            elif i not in removed:
                expected.append(deepcopy(entry))
        expected.extend(deepcopy(c.replacement) for c in selected if not c.indexes)
        body = field_update_body(people[number], "phoneNumbers", expected)
        plans[number] = people[number], expected, body, len(selected)
        added = sum(not c.indexes for c in selected)
        counts[number] = added, len(selected) - added
    # Save in target order even if a user selected numbers in a different order.
    return {n: plans[n] for n in people if n in plans}, counts


def run_add_phones(args, api):
    people = read_phone_people(args, api)
    if not people:
        return 0
    interactive = all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr))
    entries, choices = {}, {}
    kept = 0
    for number, person in people.items():
        entries[number], changes = phone_changes(person, args.entries, number)
        for change in changes:
            if change.conflict and not args.replace_existing and (args.apply or not interactive):
                kept += 1
            else:
                choices[len(choices) + 1] = change
    if not choices:
        emit(
            f"No phone changes needed across {len(people)} {'contact' if len(people) == 1 else 'contacts'}; no changes made."
        )
        if kept:
            emit(
                f"Kept existing entries for {kept} conflicting {'phone' if kept == 1 else 'phones'}.",
                primary=False,
            )
        return 0
    rows = [(n, describe_contact(people[c.number]) + "\n\t" + c.text) for n, c in choices.items()]

    def show():
        with preview_block():
            emit("", primary=False)
            contacts = len({c.number for c in choices.values()})
            emit_list(
                "Phone changes to apply" if args.apply else "Proposed phone changes",
                rows,
                unit=("change", "changes"),
                suffix=f" across {contacts} {'contact' if contacts == 1 else 'contacts'}",
            )
            if kept:
                emit(
                    f"Kept existing entries for {kept} conflicting {'phone' if kept == 1 else 'phones'}."
                )

    show()
    if not interactive and not args.apply:
        build_plans(people, entries, list(choices.values()))
        emit("Preview only; no changes made. Use --apply to save changes.")
        return 0
    can_reselect = len(choices) > 1
    while True:
        if any(c.conflict for c in choices.values()) and not args.replace_existing:
            emit(
                "\nYou’ll choose whether to replace or keep existing entries for selected conflicts.",
                primary=False,
            )
        selected = list(choices)
        if interactive and not args.apply and can_reselect:
            emit("", primary=False)
            selected = select_numbers(selected, noun="phone changes", separate_response=True)
            if selected is None:
                emit("Cancelled; no changes made.")
                return 0
        reviewer = EmailConflictReview(
            args,
            interactive=interactive,
            batch=True,
            kind="phone",
            render=phone_text,
            pending=sum(choices[n].conflict for n in selected),
            pending_duplicates=sum(
                choices[n].conflict and len(choices[n].indexes) > 1 for n in selected
            ),
        )
        if not can_reselect and any(choices[n].conflict for n in selected):
            emit("", primary=False)
        approved = []
        kept_conflicts = 0
        try:
            for n in selected:
                change = choices[n]
                if change.conflict and not reviewer.resolve(
                    change.replacement["value"],
                    [entries[change.number][i] for i in change.indexes],
                    change.replacement.get("type", ""),
                    person=people[change.number],
                ):
                    kept_conflicts += 1
                    continue
                approved.append(change)
        except EmailReviewCancelled:
            emit("Cancelled; no changes made.")
            return 0
        if not approved:
            emit("No phone changes selected; no changes made.")
            return 0
        plans, counts = build_plans(people, entries, approved)
        added, updated = (sum(c[i] for c in counts.values()) for i in (0, 1))
        if not args.apply:
            if can_reselect or any(choices[n].conflict for n in selected):
                emit(
                    f"Selected phone changes: {count_text(added, updated)} across {len(plans)} {'contact' if len(plans) == 1 else 'contacts'}"
                    + (
                        "; all remaining conflicts accepted."
                        if reviewer.all_choice is True
                        else "."
                    )
                )
            if kept_conflicts:
                emit(
                    f"Kept existing entries for {kept_conflicts} conflicting {'phone' if kept_conflicts == 1 else 'phones'}.",
                    primary=False,
                )
            answer = confirm_changes(
                added + updated, len(plans), can_reselect=can_reselect, kind="phone"
            )
            if answer == "q":
                emit("Cancelled; no changes made.")
                return 0
            if answer == "n":
                show()
                continue
        eligible = {c.number for c in choices.values()}
        unselected = len(eligible - {choices[n].number for n in selected})
        return save_phone_changes(
            api,
            plans,
            unchanged=len(people) - len(plans) - unselected,
            unselected=unselected,
            additions=counts,
        )

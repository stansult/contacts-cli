"""Review individual contact/pair additions without replacing existing custom fields."""

import sys

from .batch_custom_fields import read_people, save_changes
from .contact_resolution import describe_contact
from .core import field_update_body
from .custom_fields import addition_changes, entries, run_custom_field
from .output import emit, emit_list, preview_block
from .selection import review_selection


def run_add_fields(args, api, confirm, heading):
    people = read_people(args, api, "addition")
    if not people:
        return 0
    if len(people) == 1:
        person = next(iter(people.values()))
        args.contact = person["resourceName"]
        return run_custom_field(args, api, confirm, heading, person)

    current, choices, similarities = {}, {}, []
    for number, person in people.items():
        current[number] = entries(person)
        additions, similar = addition_changes(current[number], args.field)
        description = describe_contact(person)
        for entry in additions:
            choices[len(choices) + 1] = (
                number,
                entry,
                f"{entry['key']} — {entry['value']} — {description}",
            )
        similarities.extend(f"{e['key']} — {e['value']} — {description}" for e in similar)
    if not choices:
        emit(
            f"All supplied custom field pairs already exist across {len(people)} contacts; no changes made."
        )
        return 0

    @preview_block()
    def show(numbers, title):
        count = len({choices[n][0] for n in numbers})
        emit("", primary=False)
        emit_list(
            title,
            [(n, choices[n][2]) for n in numbers],
            suffix=f" across {count} {'contact' if count == 1 else 'contacts'}",
        )

    all_numbers = list(choices)
    with preview_block():
        show(
            all_numbers, "Adding custom fields" if args.apply else "Proposed custom field additions"
        )
        if similarities:
            emit_list(
                "Similar existing entries (case differs)",
                enumerate(similarities, len(choices) + 1),
                numbered=False,
            )
            emit("Matching is exact and case-sensitive; these entries will be kept.", primary=False)

    def plans_for(numbers):
        selected = set(numbers)
        plans = {}
        for contact, person in people.items():
            additions = [
                item[1] for n, item in choices.items() if n in selected and item[0] == contact
            ]
            if not additions:
                continue
            expected = current[contact] + additions
            body = field_update_body(person, "userDefined", expected)
            plans[contact] = (person, expected, body, len(additions))
        return plans

    plans = plans_for(all_numbers)

    def preview(numbers):
        nonlocal plans
        plans = plans_for(numbers)
        if numbers != all_numbers:
            show(numbers, "Selected custom field additions")

    def question(count):
        return (
            f"Add {count} custom field {'entry' if count == 1 else 'entries'} "
            f"to {len(plans)} {'contact' if len(plans) == 1 else 'contacts'}?"
        )

    if not args.apply:
        if not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
            emit("Preview only; no changes made. Use --apply to save changes.")
            return 0
        selected = review_selection(
            [(n, item[2]) for n, item in choices.items()],
            noun="custom field additions",
            heading="Selected custom field additions",
            unit=("entry", "entries"),
            preview=preview,
            question=question,
            action="Add selected custom fields",
        )
        if selected is None:
            emit("Cancelled; no changes made.")
            return 0
    matched = {item[0] for item in choices.values()}
    return save_changes(
        api,
        plans,
        unchanged=len(people) - len(matched),
        unselected=len(matched) - len(plans),
        remove=False,
    )

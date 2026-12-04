"""Action-based generic field previews; display groups never become selection units."""

from collections import Counter
from dataclasses import dataclass

from .contact_create import FIELD_NAMES, format_entry
from .contact_inputs import SINGLETONS
from .contact_merge import entry_key
from .contact_resolution import describe_contact
from .core import _stable
from .field_values import merge_values
from .output import emit, emit_grouped_list
from .timing import read_input


@dataclass
class EntryEdit:
    kind: str
    field: str
    old: dict | None = None
    new: dict | None = None


def entry_edits(before, after):
    """Compare occurrences, preserving duplicates and pairing only known entry identities."""
    edits = []
    for field in dict.fromkeys([*before, *after]):
        unmatched = list(after.get(field, []))
        removed = []
        for old in before.get(field, []):
            match = next(
                (i for i, new in enumerate(unmatched) if _stable(old) == _stable(new)), None
            )
            if match is None:
                removed.append(old)
            else:
                unmatched.pop(match)
        for old in removed:
            key = entry_key(field, old)
            match = next(
                (
                    i
                    for i, new in enumerate(unmatched)
                    if field in SINGLETONS or (key is not None and entry_key(field, new) == key)
                ),
                None,
            )
            if match is None:
                edits.append(EntryEdit("removal", field, old=old))
            else:
                edits.append(EntryEdit("update", field, old, unmatched.pop(match)))
        edits.extend(EntryEdit("addition", field, new=new) for new in unmatched)
    return edits


def display_entry(field, entry):
    value = dict(entry)
    if field == "phoneNumbers":
        value.pop("canonicalForm", None)
    if field == "biographies" and value.get("contentType") == "TEXT_PLAIN":
        value.pop("contentType")
    return format_entry(field, value)


def label_update(edit):
    """Return a label-only update without hiding other changed properties."""
    if edit.kind != "update" or edit.old.get("type") == edit.new.get("type"):
        return None

    def without_label(entry):
        return {k: v for k, v in entry.items() if k not in {"type", "metadata"}}

    if without_label(edit.old) != without_label(edit.new):
        return None
    return edit.old.get("type") or "(no label)", edit.new.get("type") or "(no label)"


def edit_text(edit, *, uniform=False):
    title = FIELD_NAMES.get(edit.field, edit.field)
    if edit.kind == "update":
        labels = label_update(edit)
        if labels:
            entry = {key: value for key, value in edit.old.items() if key != "type"}
            return (
                f"{title}: {display_entry(edit.field, entry)}\n    Label: {labels[0]} → {labels[1]}"
            )
        return (
            f"Replace {title.lower()}: {display_entry(edit.field, edit.old)}"
            f"\n    With: {display_entry(edit.field, edit.new)}"
        )
    verb = "Add" if edit.kind == "addition" else "Remove"
    label = title if uniform else f"{verb} {title.lower()}"
    return (
        f"{label}: {display_entry(edit.field, edit.new if edit.kind == 'addition' else edit.old)}"
    )


def proposal_groups(choices, people, bodies, *, remove):
    from .field_change_groups import proposal_items
    from .shared_changes import show_changes

    if len({choice.contact for choice in choices.values()}) > 1:
        items, kinds = proposal_items(choices, people, bodies, remove=remove)
        title = (
            "Proposed field additions"
            if kinds == {"addition"}
            else "Proposed field removals"
            if remove
            else "Proposed field changes"
        )
        show_changes(
            f"{title}: {len(choices)} {plural(len(choices), 'proposed edit')} "
            f"across {contacts(len({c.contact for c in choices.values()}))}",
            items,
        )
        if "conflict" in kinds:
            emit("You’ll resolve differences for selected entries before saving.", primary=False)
        return
    groups = {}
    kinds = set()
    conflicts = False
    single_conflict = None
    for number, choice in choices.items():
        if remove:
            text = edit_text(EntryEdit("removal", choice.field, old=choice.entry))
            if choice.case_differs:
                text += " (case differs)"
            kinds.add("removal")
        else:
            details = []
            after, _, _ = merge_values(
                bodies[choice.contact], {choice.field: [choice.entry]}, details=details
            )
            if details:
                text = "\n".join(c.describe() for c in details)
                kinds.add("conflict")
                conflicts = True
                if len(choices) == 1 and len(details) == 1:
                    single_conflict = details[0]
            else:
                changes = entry_edits(bodies[choice.contact], after)
                text = "\n".join(edit_text(e) for e in changes)
                kinds.update(e.kind for e in changes)
        groups.setdefault(choice.contact, []).append((number, text))
    title = (
        "Proposed field additions"
        if kinds == {"addition"}
        else "Proposed field removals"
        if remove
        else "Proposed field changes"
    )
    emit_grouped_list(
        f"{title}: {len(choices)} {plural(len(choices), 'proposed edit')} across {contacts(len(groups))}",
        [(describe_contact(people[n]), rows) for n, rows in groups.items()],
    )
    if conflicts and single_conflict is None:
        emit("You’ll resolve differences for selected entries before saving.", primary=False)
    return single_conflict


def custom_addition_context(choices, people, bodies):
    """Show saved case variants as unnumbered context, never as removal requests."""
    from .custom_fields import addition_changes

    grouped = {}
    for choice in choices.values():
        if choice.field == "userDefined":
            grouped.setdefault(choice.contact, []).append(
                (choice.entry["key"], choice.entry["value"])
            )
    groups = []
    for number, pairs in grouped.items():
        _, similar = addition_changes(bodies[number].get("userDefined", []), pairs)
        unique = list(dict.fromkeys((entry["key"], entry["value"]) for entry in similar))
        if unique:
            groups.append(
                (
                    describe_contact(people[number]),
                    [(None, f"{key} — {value}") for key, value in unique],
                )
            )
    if groups:
        emit("", primary=False)
        emit_grouped_list("Similar saved custom fields (case differs; kept)", groups)


def plural(count, one, many=None):
    return one if count == 1 else many or one + "s"


def contacts(count):
    return f"{count} {plural(count, 'contact')}"


def selected_changes(people, bodies, plans, *, choices=None, selected=None):
    changes = {n: entry_edits(bodies[n], after) for n, after in plans.items()}
    # Display order follows proposals; the actual plan and its dependency order are untouched.
    requested = [choices[n] for n in selected] if choices is not None else []

    def display_order(edit):
        if not requested:
            return 0
        value = edit.new if edit.new is not None else edit.old
        key = entry_key(edit.field, value)
        matching = [
            i
            for i, c in enumerate(requested)
            if c.field == edit.field and entry_key(c.field, c.entry) == key
        ]
        fallback = next(
            (i for i, c in enumerate(requested) if c.field == edit.field), len(requested)
        )
        return min(matching, default=fallback)

    for entries in changes.values():
        entries.sort(key=display_order)
    counts = Counter(e.kind for entries in changes.values() for e in entries)
    total = sum(counts.values())
    uniform = len(counts) == 1 and "update" not in counts
    kind = next(iter(counts)) if uniform else None
    if uniform:
        title = f"Selected {kind}s: {total} {plural(total, 'entry', 'entries')}"
    else:
        summary = "; ".join(
            f"{counts[k]} {plural(counts[k], k)}"
            for k in ("addition", "update", "removal")
            if counts[k]
        )
        title = f"Selected changes: {summary}"
    emit("", primary=False)
    if len(plans) > 1:
        from .field_change_groups import edit_item
        from .shared_changes import show_changes

        show_changes(
            f"{title} across {contacts(len(plans))}",
            [
                edit_item(None, n, people[n], edit)
                for n, edit in sorted(
                    [(n, edit) for n, entries in changes.items() for edit in entries],
                    key=lambda pair: display_order(pair[1]),
                )
            ],
        )
    else:
        emit_grouped_list(
            f"{title} across {contacts(len(plans))}",
            [
                (
                    describe_contact(people[n]),
                    [(None, edit_text(e, uniform=uniform)) for e in entries],
                )
                for n, entries in changes.items()
            ],
        )
    if kind:
        verb, preposition = ("Add", "to") if kind == "addition" else ("Remove", "from")
        subject = "this entry" if total == 1 else f"these {total} entries"
        question = f"{verb} {subject} {preposition} {contacts(len(plans))}?"
        action = f"{verb} selected entries"
    else:
        question = f"Apply {total} field {plural(total, 'change')} to {contacts(len(plans))}?"
        action = "Apply selected field changes"
    return question, action


def confirm(question, action, *, can_reselect, return_to="selection"):
    emit("", primary=False)
    if not can_reselect:
        emit(question + " [y/N] ", end="")
        try:
            return "y" if read_input().strip().casefold() in {"y", "yes"} else "q"
        except EOFError:
            return "q"
    emit(question)
    emit(f"  y   {action}\n  n   Return to {return_to}\n  q   Cancel", primary=False, menu=True)
    while True:
        emit(f"Choose an option (Enter = return to {return_to}): ", end="", primary=False)
        try:
            answer = read_input().strip().casefold()
        except EOFError:
            return "q"
        if answer in {"y", "yes"}:
            return "y"
        if answer == "q":
            return "q"
        if answer in {"", "n", "no"}:
            return "n"
        emit("Choose y, n, or q.")

"""Field-aware descriptors for shared presentation and conservative conflict grouping."""

from copy import deepcopy

from .contact_create import FIELD_NAMES
from .contact_inputs import SINGLETONS
from .contact_resolution import describe_contact
from .field_values import merge_values
from .shared_changes import SharedChange


def conflict_blocks(conflict):
    title = FIELD_NAMES[conflict.field]
    identity = {"organizations": "name", "userDefined": "key"}.get(conflict.field, "value")
    if len(conflict.saved) != 1:
        from .field_edit_ui import display_entry

        differences = [row for saved in conflict.saved for row in conflict.differences(saved)]
        values = [saved.get(identity) for saved in conflict.saved]
        if (
            differences
            and all(row[0] == "Label" for row in differences)
            and values[0]
            and all(value == values[0] for value in values)
        ):
            labels = [repr(saved.get("type") or "(no label)") for saved in conflict.saved]
            joined = " and ".join(labels) if len(labels) == 2 else ", ".join(labels)
            blocks = {
                "identity": f"{title}: {values[0]}",
                "incoming": f"Incoming label: {conflict.incoming.get('type')}",
                "saved": f"Matching saved entries are labeled {joined}.",
            }
        else:
            blocks = {
                "incoming": f"Incoming {title.lower()}: {display_entry(conflict.field, conflict.incoming)}",
                "saved": "Matching saved entries:\n"
                + "\n".join(
                    "  - " + display_entry(conflict.field, entry) for entry in conflict.saved
                ),
            }
        blocks["choice"] = "If you choose Replace, you’ll select one saved entry during review."
        return blocks
    blocks = {}
    if conflict.field not in SINGLETONS and conflict.saved[0].get(identity):
        blocks["identity"] = f"{title}: {conflict.saved[0][identity]}"
    differences = conflict.differences(conflict.saved[0])
    for label, old, new in differences:
        blocks["difference:" + label] = f"{label} differs:\n  Saved:    {old}\n  Incoming: {new}"
    if conflict.field in SINGLETONS and not conflict.name_parts:
        blocks["replacement"] = "Replace uses the complete incoming entry."
    return blocks or {"details": conflict.describe()}


def conflict_item(number, contact, person, conflict, *, extra=None):
    blocks = conflict_blocks(conflict)
    if extra:
        blocks["additional"] = extra
    labels = tuple(row[0] for old in conflict.saved for row in conflict.differences(old))
    return SharedChange(
        number,
        contact,
        describe_contact(person),
        (conflict.field, "conflict", labels, len(conflict.saved), conflict.both),
        f"{FIELD_NAMES[conflict.field]} changes requiring a saved-entry choice"
        if len(conflict.saved) > 1
        else f"{FIELD_NAMES[conflict.field]} differences",
        blocks,
        tuple(conflict.differences(conflict.saved[0])[0][1:])
        if labels == ("Label",) and len(conflict.saved) == 1 and not extra
        else None,
    )


def edit_item(number, contact, person, edit):
    from .field_edit_ui import display_entry, label_update

    title = FIELD_NAMES[edit.field]
    if edit.kind == "update":
        identity = {"organizations": "name", "userDefined": "key"}.get(edit.field, "value")
        old, new = dict(edit.old), dict(edit.new)
        blocks = {}
        if identity in old and old[identity] == new.get(identity):
            blocks["identity"] = f"{title}: {old.pop(identity)}"
            new.pop(identity)
        labels = label_update(edit)
        if labels:
            blocks["label"] = f"Label: {labels[0]} → {labels[1]}"
        else:
            blocks["saved"] = f"Saved: {display_entry(edit.field, old) or '(no other details)'}"
            blocks["replacement"] = (
                f"After replacement: {display_entry(edit.field, new) or '(no other details)'}"
            )
    else:
        value = edit.new if edit.kind == "addition" else edit.old
        blocks = {"entry": f"{title}: {display_entry(edit.field, value)}"}
        if value.get("metadata", {}).get("sourcePrimary"):
            blocks["primary"] = "Primary entry"
    return SharedChange(
        number,
        contact,
        describe_contact(person),
        (edit.field, edit.kind, tuple(blocks.items()))
        if edit.kind in {"addition", "update"}
        else (edit.field, edit.kind),
        f"{title} {edit.kind}s",
        blocks,
    )


def proposal_items(choices, people, bodies, *, remove):
    from .field_edit_ui import EntryEdit, edit_text, entry_edits

    items, kinds = [], set()
    for number, choice in choices.items():
        person, before = people[choice.contact], bodies[choice.contact]
        if remove:
            edits = [EntryEdit("removal", choice.field, old=choice.entry)]
            details = []
        else:
            details = []
            after, _, _ = merge_values(before, {choice.field: [choice.entry]}, details=details)
            edits = entry_edits(before, after)
        if details:
            # Show any gap fills that keeping the conflict would still make.
            extra = "\n".join(edit_text(e) for e in edits)
            items.append(conflict_item(number, choice.contact, person, details[0], extra=extra))
            kinds.add("conflict")
        elif len(edits) == 1:
            item = edit_item(number, choice.contact, person, edits[0])
            if choice.case_differs:
                item.category += ("case differs",)
                item.heading += " (case differs)"
            items.append(item)
            kinds.add(edits[0].kind)
        else:
            items.append(
                SharedChange(
                    number,
                    choice.contact,
                    describe_contact(person),
                    (choice.field, "mixed"),
                    f"{FIELD_NAMES[choice.field]} changes",
                    {"changes": "\n".join(edit_text(e) for e in edits)},
                )
            )
            kinds.update(e.kind for e in edits)
    return items, kinds


def conflict_fingerprint(conflict):
    return deepcopy(
        {
            "field": conflict.field,
            "indices": conflict.indices,
            "saved": conflict.saved,
            "incoming": conflict.incoming,
            "name_parts": conflict.name_parts,
        }
    )


def independent_edit(choice, peers, body=None):
    """Only distinct known identities can be reviewed independently within one field.

    Replacements retain identity and additions append, so another identity cannot alter
    this conflict's saved matches or indices. Singleton/unknown identities stay conservative.
    """
    from .contact_merge import entry_key

    if len(peers) == 1:
        return True
    if choice.field == "phoneNumbers":
        from .phone_inputs import resolved_phone_key

        saved = (body or {}).get("phoneNumbers", [])
        keys = [resolved_phone_key(peer.entry["value"], saved) for peer in peers]
        return keys.count(resolved_phone_key(choice.entry["value"], saved)) == 1
    if choice.field not in {"urls", "nicknames", "organizations", "emailAddresses"}:
        return False
    key = entry_key(choice.field, choice.entry)
    keys = [entry_key(peer.field, peer.entry) for peer in peers]
    return key is not None and None not in keys and keys.count(key) == 1


def review_field_groups(choices, selected, people, bodies, *, apply=False, resolver=None):
    """Group independent unambiguous conflicts; return decisions bound to exact snapshots."""
    from collections import defaultdict

    from .shared_changes import change_groups, review_change_group

    peers = defaultdict(list)
    for number in selected:
        choice = choices[number]
        peers[choice.contact, choice.field].append(choice)
    items, conflicts = [], {}
    for number in selected:
        choice = choices[number]
        if not independent_edit(
            choice, peers[choice.contact, choice.field], bodies[choice.contact]
        ):
            continue  # Earlier edits could change this conflict's target or meaning.
        before = bodies[choice.contact]
        details = []
        kept, _, _ = merge_values(before, {choice.field: [choice.entry]}, details=details)
        if kept != before or len(details) != 1 or len(details[0].saved) != 1:
            continue  # Gap fills or ambiguous targets require individual review.
        conflict = details[0]
        conflicts[number] = conflict
        items.append(conflict_item(number, choice.contact, people[choice.contact], conflict))
    decisions = {}
    for group in change_groups(items):
        if len(group) < 2:
            continue
        resolved = review_change_group(
            group,
            both=conflicts[group[0].number].both,
            apply=apply,
            # Reuse only the entire single group just displayed by the proposal.
            # Subsets, mixed operations, and later groups need their own context.
            reuse_preview=not apply
            and len(group) == len(choices)
            and len(selected) == len(choices),
        )
        if resolver is not None:
            # Finish this group's individual choices before showing another group.
            # These conflicts are independent and still bound to their saved snapshots.
            for item in group:
                if item.number not in resolved:
                    resolved[item.number] = resolver(item.contact, conflicts[item.number])
        decisions.update(
            (number, (conflict_fingerprint(conflicts[number]), action))
            for number, action in resolved.items()
        )
    return decisions

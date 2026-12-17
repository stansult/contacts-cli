"""Collection-specific consent and outcome journaling around established import writers."""

from copy import deepcopy

from .candidate_review_ui import CancelReview
from .collection_decisions import BackToDraft
from .collection_outcomes import operation_key, reconcile_outcomes
from .collection_reconcile import read_saved, reconcile
from .contact_create import (
    CreationState,
    LabelChoiceCancelled,
    contact_preview,
    create_contact,
    create_label,
    resolve_labels,
)
from .contact_matches import contact_title
from .contact_merge import add_memberships, apply_merge, changed_fields, guard_size
from .duplicate import READ_FIELDS, copy_body
from .errors import ContactFailure, ContactNotFound, SyncError, WriteUnverified
from .field_edit_ui import edit_text, entry_edits
from .import_failures import ImportFailures, contact_specific
from .list_view import ListViews
from .output import emit, emit_list, preview_block


def contact_operations(review, updates):
    """Keep the preview and writes in first-proposal order for each destination."""
    operations = [("merge", resource, p, p.inputs) for resource, p in updates.items()]
    operations += [
        ("create", str(number), person, [number]) for number, person in review.creates.items()
    ]
    return sorted(operations, key=lambda op: min(op[3]))


def update_preview(resource, plan, schemas):
    before = copy_body(plan.original, schemas)
    fields = [key for key in plan.expected if key != "memberships"]
    edits = entry_edits(
        {key: before.get(key, []) for key in fields},
        {key: plan.expected[key] for key in fields},
    )
    title = f"Update {contact_title(plan.original)} ({resource.removeprefix('people/')})"
    return title + "".join("\n\t" + edit_text(edit).replace("\n", "\n\t") for edit in edits)


def preview(review, labels, missing, schemas):
    updates = {}
    for resource, plan in review.merges.items():
        add_memberships(plan, labels)
        if changed_fields(plan, schemas) or missing:
            updates[resource] = plan
    # Include label entries in size preflight before consent or creating shared labels.
    placeholder_labels = {
        **labels,
        **{name: f"contactGroups/pending{i}" for i, name in enumerate(missing)},
    }
    for person in review.creates.values():
        proposed = deepcopy(person)
        if placeholder_labels:
            proposed["memberships"] = [
                {"contactGroupMembership": {"contactGroupResourceName": r}}
                for r in placeholder_labels.values()
            ]
        guard_size(proposed)
    for plan in updates.values():
        probe = deepcopy(plan)
        add_memberships(probe, placeholder_labels)
        guard_size(probe.expected)
    if not review.creates and not updates:
        return updates

    parts = []
    if updates:
        parts.append(f"{len(updates)} update" + ("s" if len(updates) != 1 else ""))
    if review.creates:
        parts.append(
            f"{len(review.creates)} new contact" + ("s" if len(review.creates) != 1 else "")
        )
    rows = []
    for kind, target, data, numbers in contact_operations(review, updates):
        if kind == "merge":
            text = update_preview(target, data, schemas)
            current = {
                item.get("contactGroupMembership", {}).get("contactGroupResourceName")
                for item in data.original.get("memberships", [])
            }
        else:
            text = "Create " + contact_preview(data).replace("\n     ", "\n\t")
            current = set()
        for name, resource in placeholder_labels.items():
            if resource not in current:
                text += f"\n\tAdd contact label: {name}"
        rows.append((min(numbers), text))
    with preview_block():
        emit_list(
            "Ready to save: " + ", ".join(parts),
            rows,
            unit=("contact", "contacts"),
            show_count=False,
        )
        if missing:
            emit("New contact labels to create: " + ", ".join(missing), primary=False)
    return updates


def save(api, session, candidate_plan, review, updates, labels, missing):
    failures = ImportFailures()
    created = updated = 0
    # Preflight all existing targets before shared-label or contact writes.
    for resource, plan in list(updates.items()):
        try:
            if api.get_contact(resource, READ_FIELDS) != plan.original:
                raise ContactFailure("Contact changed since preview; no update made.")
        except SyncError as exc:
            if not contact_specific(exc):
                raise
            failures.record(
                f"{contact_title(plan.original)} ({resource.removeprefix('people/')})", exc
            )
            del updates[resource]
    if not updates and not review.creates:
        save_summary(failures, created, updated)
        return failures.exit_code

    operations = [("label", name, name, []) for name in missing]
    operations += contact_operations(review, updates)
    contact_position = 0
    contact_total = len(updates) + len(review.creates)
    for position, (kind, target, data, numbers) in enumerate(operations, 1):
        if kind != "label":
            contact_position += 1
        sources = [s for n in numbers for s in candidate_plan.proposals[n].sources]
        body = data.expected if kind == "merge" else data
        key = operation_key(kind, sources, body)
        known = target if kind == "merge" else None
        # A storage error here stops before the network mutation.
        session.record_outcome(key, "pending", known)
        state = data if kind == "merge" else CreationState()

        def returned(resource, key=key):
            nonlocal known
            known = resource
            session.record_outcome(key, "pending", known)

        try:
            if kind == "label":
                emit(f"Creating contact label: {target}…")
                known = create_label(api, target, state, on_created=returned)
                labels[target] = known
            elif kind == "merge":
                emit(
                    f"Updating contact {contact_position} of {contact_total}: {contact_title(data.original)} ({target.removeprefix('people/')})…"
                )
                add_memberships(data, labels)
                apply_merge(api, data)
            else:
                body = deepcopy(data)
                if labels:
                    body["memberships"] = [
                        {"contactGroupMembership": {"contactGroupResourceName": r}}
                        for r in labels.values()
                    ]
                emit(
                    f"Creating contact {contact_position} of {contact_total}: {contact_title(data)}…"
                )
                create_contact(api, body, state, on_created=returned)
        except (SyncError, KeyboardInterrupt) as exc:
            uncertain = isinstance(exc, WriteUnverified) or (
                not isinstance(exc, ContactFailure) and state.phase != "not started"
            )
            try:
                session.record_outcome(key, "unverified" if uncertain else "failed", known)
            except SyncError as storage_error:
                raise WriteUnverified(
                    f"Could not record the save outcome. Known target: {known or 'unknown'}. Resume to reconcile before retrying."
                ) from storage_error
            description = (
                f"Contact label {target!r}"
                if kind == "label"
                else f"{contact_title(data.original)} ({target.removeprefix('people/')})"
                if kind == "merge"
                else f"Proposal #{target} ({proposal_description(data)})"
            )
            failures.record(
                description, exc, location=known or "", unverified=uncertain, announce=False
            )
            emit(failures.rows[-1])
            if str(exc):
                emit(str(exc), primary=False)
            if uncertain:
                emit(
                    "Inspect this saved result before retrying; its write was not verified.",
                    primary=False,
                )
            if kind == "label" or isinstance(exc, KeyboardInterrupt) or not contact_specific(exc):
                save_summary(failures, created, updated, remaining=len(operations) - position)
                return 130 if isinstance(exc, KeyboardInterrupt) else failures.exit_code
            continue
        # Failure to persist success leaves durable pending evidence and stops the batch.
        try:
            session.record_outcome(key, "verified", known)
        except SyncError as exc:
            raise WriteUnverified(
                f"Contact operation completed but its local evidence could not be saved. Known target: {known}. Resume to reconcile before retrying."
            ) from exc
        created += kind == "create"
        updated += kind == "merge"
    save_summary(failures, created, updated, unchanged=review.skipped_unchanged)
    return failures.exit_code


def proposal_description(person):
    title = contact_title(person)
    if title != "Unnamed contact":
        return title
    emails = person.get("emailAddresses", [])
    return (
        emails[0]["value"] + (f" + {len(emails) - 1} more" if len(emails) > 1 else "")
        if emails
        else title
    )


def save_summary(failures, created, updated, *, unchanged=0, remaining=0):
    with preview_block():
        parts = []
        if created:
            parts.append(f"{created} contact{'s' if created != 1 else ''} created")
        if updated:
            parts.append(f"{updated} contact{'s' if updated != 1 else ''} updated")
        emit(
            "Saved and verified: " + "; ".join(parts) + "."
            if parts
            else "No contacts verified as saved."
        )
        if unchanged:
            emit(
                f"Already complete: {unchanged} proposed contact{'s' if unchanged != 1 else ''}.",
                primary=False,
            )
        if failures.rows:
            counts = [
                (len(failures.rows) - failures.unverified, "failed before saving"),
                (failures.unverified, "unverified"),
                (remaining, "not attempted"),
            ]
            emit(
                "Save failures: "
                + "; ".join(f"{count} {label}" for count, label in counts if count)
                + "."
            )
            emit_list(
                "Save results needing review",
                enumerate(failures.rows, 1),
                numbered=False,
                unit=("result", "results"),
            )


def collect_save(args, api, session, result, plan, people, *, interactive=True):
    saved = read_saved(api)
    pins = reconcile_outcomes(api, session, saved, interactive=interactive)
    # Verified history is evidence, not permanent ownership of a deleted contact.
    # Reconciled/uncertain outcomes retain their stricter handling.
    rows = session.outcomes()
    verified_targets = {r["target"] for r in rows if r["status"] == "verified"}
    verified_targets -= {r["target"] for r in rows if r["status"] not in {"verified", "failed"}}
    for resource in sorted({r for values in pins.values() for r in values}):
        try:
            current = api.get_contact(resource, READ_FIELDS)
        except ContactNotFound:
            if resource not in verified_targets:
                raise
            for values in pins.values():
                values.discard(resource)
            # Also remove a stale list result; matching must use current contacts.
            saved = [p for p in saved if p["resourceName"] != resource]
            continue
        saved = [p for p in saved if p["resourceName"] != resource] + [current]
    try:
        labels, missing = resolve_labels(api, args.contact_label, option="--contact-label")
    except LabelChoiceCancelled:
        raise CancelReview from None
    auto = args.apply and result.automatic_save_allowed
    with ListViews():
        try:
            review = reconcile(
                api,
                plan,
                people,
                saved,
                labels,
                missing,
                interactive=interactive,
                apply=auto,
                pins=pins,
            )
        except BackToDraft:
            return None
        emit("")
        updates = preview(review, labels, missing, api.people._rootDesc["schemas"])
        if not review.creates and not updates:
            if review.skipped_unchanged == len(plan.proposals):
                count = len(review.unchanged_targets)
                if count == 1:
                    subject = "This contact already contains"
                elif count == 2:
                    subject = "Both contacts already contain"
                else:
                    subject = f"All {count} contacts already contain"
                emit(subject + " the requested information.")
            else:
                emit("No contact changes needed; no changes made.")
            return 0
        if not auto:
            if not interactive:
                raise SyncError(
                    "Incomplete or uncertain discovery requires interactive confirmation; no changes made."
                )
            if not result.automatic_save_allowed:
                emit(
                    "Discovery is incomplete, has omissions, or needs save review. Confirm only the results shown."
                )
            from .candidate_review_ui import answer

            while True:
                emit("")
                emit(
                    "  y   Save these changes\n  b   Back to edit\n  q   Cancel",
                    primary=False,
                    menu=True,
                )
                choice = answer("Save contact changes (Enter = back to edit): ").casefold()
                if choice == "y":
                    break
                if choice in {"", "b", "n"}:
                    emit("Returning to review; draft edits are retained.")
                    return None
                emit("Choose y, b, or q; Enter returns to editing.")
        return save(api, session, plan, review, updates, labels, missing)

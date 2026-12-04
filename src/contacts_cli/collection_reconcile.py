"""Match collection identities separately from supplied shared data; reuse import review."""

from collections import defaultdict
from copy import deepcopy

from .candidate_review_ui import CancelReview
from .contact_create import contact_preview
from .contact_inputs import validate_contacts
from .contact_matches import MatchIndex, choose_duplicate, contact_title, display_matches
from .contact_merge import (
    ImportReview,
    MergePlan,
    add_memberships,
    assess_match,
    choose_target,
    read_matched_details,
)
from .duplicate import copy_body
from .errors import SyncError
from .grouped_additions import review_additions
from .grouped_email_labels import review_label_groups
from .label_only_import import candidates, review_labels
from .merge_conflicts import MergeCancelled, choose_conflict, merge_values
from .output import emit, emit_list, preview_block
from .progress import StageProgress


def identity_person(person):
    return {key: deepcopy(person[key]) for key in ("names", "emailAddresses") if key in person}


def find_matches(person, saved):
    index = MatchIndex()
    for target in saved:
        index.add(target["resourceName"], identity_person(target))
    found = index.find(identity_person(person))
    emails = [item for item in found if "email" in item[2]]
    return emails or found


def read_matches(api, identities, saved, pins):
    def lookup(n, person, records):
        found = find_matches(person, records)
        by_id = {p["resourceName"]: p for p in records}
        for resource in sorted(pins.get(n, ())):
            if not any(r == resource for r, _, _ in found):
                found.append((resource, by_id[resource], ["previous save"]))
        return found

    found = {n: lookup(n, person, saved) for n, person in identities.items()}
    details = read_matched_details(found, api)
    current = [details.get(p["resourceName"], p) for p in saved]
    fresh = {n: lookup(n, person, current) for n, person in identities.items()}
    if {n: [r for r, _, _ in rows] for n, rows in found.items()} != {
        n: [r for r, _, _ in rows] for n, rows in fresh.items()
    }:
        raise SyncError("Matching contacts changed while reading; restart contact review.")
    return fresh, details


def reconcile(
    api, plan, people, saved, labels, missing, *, interactive=True, apply=False, pins=None
):
    """One merge per saved target; original candidate numbers survive consolidation."""
    identities = dict(zip(plan.proposals, plan.people(), strict=True))
    bodies = (
        deepcopy(people)
        if isinstance(people, dict)
        else dict(zip(plan.proposals, people, strict=True))
    )
    if set(bodies) != set(plan.proposals):
        raise SyncError("Proposed contacts changed; restart review.")
    ownership = {
        n: set().union(*((pins or {}).get(s, set()) for s in p.sources))
        for n, p in plan.proposals.items()
    }
    validate_contacts(list(bodies.values()))
    matches, details = read_matches(api, identities, saved, ownership)
    schemas = api.people._rootDesc["schemas"]
    review = ImportReview()
    targets = defaultdict(list)
    for number, found in matches.items():
        if not found:
            review.creates[number] = bodies[number]
            continue
        if not interactive:
            if len(found) == 1 and ("email" in found[0][2] or "previous save" in found[0][2]):
                resource = found[0][0]
                _, _, complete = assess_match(
                    bodies[number], details[resource], api, labels, missing, saved=True
                )
                if complete:
                    review.skipped_unchanged += 1
                    continue
            raise SyncError("Existing contact matches require interactive review; no changes made.")
        if len(found) == 1 and ("email" in found[0][2] or "previous save" in found[0][2]):
            targets[found[0][0]].append(number)
            continue
        emit("")
        display_matches(number, identities[number], found, {})
        choice = choose_duplicate(
            allow_merge=True,
            merge_label="Choose a saved contact to review"
            if len(found) > 1
            else "Review merging into this contact",
            separate_response=False,
        )
        if choice == "q":
            raise CancelReview
        if choice == "s":
            continue
        if choice == "c":
            review.creates[number] = bodies[number]
            continue
        if len(found) > 1:
            emit("")
        target = choose_target(found)
        if target is None:
            raise CancelReview
        targets[target].append(number)

    singles = [numbers[0] for numbers in targets.values() if len(numbers) == 1]
    contacts = {n - 1: person for n, person in bodies.items()}
    fixed = {
        n: [(r, details[r], next(reasons for target, _, reasons in matches[n] if target == r))]
        for r, ns in targets.items()
        for n in ns
    }
    unchanged = []
    for resource, numbers in list(targets.items()):
        expected = copy_body(details[resource], schemas)
        differences = False
        for number in numbers:
            expected, additions, conflicts = merge_values(expected, bodies[number])
            differences |= bool(additions or conflicts)
        probe = MergePlan(details[resource], expected, numbers)
        if not differences and not add_memberships(probe, labels) and not missing:
            unchanged.extend(numbers)
            del targets[resource]
    review.skipped_unchanged += len(unchanged)
    singles = [n for n in singles if n not in unchanged]
    if unchanged and len(unchanged) != len(bodies):
        emit(
            f"Already complete: {len(unchanged)} proposed contact{'s' if len(unchanged) != 1 else ''}; no changes needed."
        )
    compact = candidates(singles, contacts, fixed, details, api, labels, missing)
    result = review_labels(compact, singles, labels, missing, apply=apply)
    if result is None:
        raise CancelReview
    remaining, label_plans = result
    review.merges.update(label_plans.merges)
    result = review_label_groups(
        remaining, contacts, fixed, details, api, labels, missing, apply=apply
    )
    if result is None:
        raise CancelReview
    remaining, label_conflicts = result
    review.merges.update(label_conflicts.merges)
    result = review_additions(
        remaining, contacts, fixed, details, api, labels, missing, review, apply=apply
    )
    if result is None:
        raise CancelReview
    remaining, review = result
    handled = set(singles) - set(remaining)
    for resource, numbers in targets.items():
        if all(n in handled for n in numbers):
            continue
        original = details[resource]
        before = copy_body(original, schemas)
        preview = deepcopy(before)
        changes, conflicts = [], []
        for number in numbers:
            preview, additions, differences = merge_values(preview, bodies[number])
            changes.extend(additions)
            conflicts.extend(differences)
        emit("")
        with preview_block():
            emit(f"Possible merge: {contact_title(original)} ({resource.removeprefix('people/')})")
            emit_list(
                "Selected proposals",
                [(n, contact_preview(bodies[n])) for n in numbers],
                unit=("contact", "contacts"),
            )
            if changes:
                emit_list("Available additions", enumerate(changes, 1), numbered=False)
            if conflicts:
                emit("Differences require review; saved values are kept by default.", primary=False)
        choice = choose_duplicate(allow_merge=True, separate_response=False)
        if choice == "q":
            raise CancelReview
        if choice == "s":
            continue
        if choice == "c":
            review.creates.update({n: bodies[n] for n in numbers})
            continue
        expected = before
        try:
            for number in numbers:
                if len(numbers) > 1:
                    emit(f"Reviewing proposal #{number} for this saved contact.")
                expected, _, _ = merge_values(expected, bodies[number], resolver=review_conflict)
        except MergeCancelled:
            raise CancelReview from None
        review.merges[resource] = MergePlan(original, expected, numbers)
    return review


def review_conflict(conflict):
    # This coordinator owns separation before the next review/preview block.
    emit("")
    return choose_conflict(conflict, separate_response=False)


def read_saved(api):
    from .contact_matches import read_match_contacts

    with StageProgress() as progress:
        progress.start("Finding existing contacts")
        return read_match_contacts(api)

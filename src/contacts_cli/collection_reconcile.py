"""Match collection identities separately from supplied shared data; reuse import review."""

from collections import defaultdict
from copy import deepcopy

from .contact_inputs import validate_contacts
from .contact_matches import MatchIndex, contact_title
from .contact_merge import (
    ImportReview,
    MergePlan,
    add_memberships,
    assess_match,
    read_matched_details,
)
from .duplicate import copy_body
from .errors import SyncError
from .merge_conflicts import merge_values
from .output import emit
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
                    review.unchanged_targets.add(resource)
                    continue
            raise SyncError("Existing contact matches require interactive review; no changes made.")
        if len(found) == 1 and ("email" in found[0][2] or "previous save" in found[0][2]):
            targets[found[0][0]].append(number)
            continue
        from .collection_decisions import match_choice

        choice = match_choice(bodies[number], found, details)
        if choice == "s":
            continue
        if choice == "c":
            review.creates[number] = bodies[number]
            continue
        targets[choice].append(number)

    from .collection_decisions import conflict_choice

    for resource, numbers in targets.items():
        original = details[resource]
        expected = copy_body(original, schemas)
        differences = False
        for number in numbers:
            _, additions, conflicts = merge_values(expected, bodies[number])
            differences |= bool(additions or conflicts)
            if conflicts:
                emit(
                    f"Review differences for {contact_title(original)} ({resource.removeprefix('people/')})"
                )
            expected, _, _ = merge_values(expected, bodies[number], resolver=conflict_choice)
        merge = MergePlan(original, expected, numbers)
        memberships_changed = add_memberships(merge, labels)
        if not differences and not memberships_changed and not missing:
            review.skipped_unchanged += len(numbers)
            review.unchanged_targets.add(resource)
        else:
            review.merges[resource] = merge
    return review


def read_saved(api):
    from .contact_matches import read_match_contacts

    with StageProgress() as progress:
        progress.start("Finding existing contacts")
        return read_match_contacts(api)

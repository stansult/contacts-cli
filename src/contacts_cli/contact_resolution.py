"""Resolve explicit identifiers to saved contacts without mutating account data."""

import sys
from dataclasses import dataclass
from pathlib import Path

from .contact_matches import (
    contact_identity,
    contact_title,
    normalized,
    phone_key,
    read_match_contacts,
)
from .core import address_key, contact_resource
from .errors import ContactFailure, SyncError
from .output import emit, emit_list
from .progress import StageProgress
from .selection import select_numbers, select_one


def file_identifiers(file):
    """Read shared UTF-8 identifier-list syntax without account access."""
    try:
        lines = Path(file).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        raise SyncError(f"Could not read contact file: {exc}") from exc
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def load_identifiers(contact=None, file=None):
    values = (
        file_identifiers(file)
        if file is not None
        else [contact.strip()]
        if contact is not None
        else []
    )
    if not values or any(not value or any(ord(c) < 32 for c in value) for value in values):
        raise SyncError("Supply at least one nonempty contact identifier, one per line.")
    return list(dict.fromkeys(values))


def resolution_phone_key(value):
    """Ignore an optional plus for lookup, preserving every digit and extension."""
    key = phone_key(value)
    return (key[0].removeprefix("+"), key[1]) if key else None


def identifier_kind(value):
    try:
        return "id", contact_resource(value)
    except SyncError:
        if "://" in value or value.startswith(("people/", "person/")):
            raise
    if "@" in value:
        return "email", address_key(value)
    phone = resolution_phone_key(value)
    if phone:
        return "phone", phone
    return "identity", normalized(value)


def matches(person, kind, value, *, partial_name=False, phone_suffix=False):
    if kind == "email":
        return any(
            address_key(e.get("value", "")) == value for e in person.get("emailAddresses", [])
        )
    if kind == "phone":
        return any(
            (saved := resolution_phone_key(e.get("value", ""))) is not None
            and (saved[0].endswith(value[0]) if phone_suffix else saved[0] == value[0])
            and (not value[1] or saved[1] == value[1])
            for e in person.get("phoneNumbers", [])
        )
    identity = contact_identity(person)
    names = identity.lookup_values if kind == "identity" else identity.names
    return any(value in name if partial_name else value == name for name in names)


@dataclass(frozen=True)
class ContactFilters:
    """Validated criteria; matching is pure and never selects or modifies contacts."""

    criteria: tuple = ()
    label: str | None = None
    exact: bool = False

    @property
    def resource(self):
        return next((value for kind, value in self.criteria if kind == "id"), None)

    def matches(self, person, *, label_resource=None):
        from .label_data import memberships

        for kind, value in self.criteria:
            if kind == "id":
                matched = person.get("resourceName") == value
            elif kind == "company":
                companies = contact_identity(person).companies
                matched = any(value == name if self.exact else value in name for name in companies)
            else:
                matched = matches(
                    person, kind, value, partial_name=not self.exact, phone_suffix=not self.exact
                )
            if not matched:
                return False
        return self.label is None or (
            label_resource is not None and label_resource in memberships(person)
        )


def contact_filters(
    *, search=None, name=None, email=None, phone=None, company=None, label=None, exact=False
):
    """Compile explicit AND filters without changing identifier auto-detection."""
    from .address_inputs import bare_address

    values = dict(search=search, name=name, email=email, phone=phone, company=company, label=label)
    if not any(value is not None for value in values.values()):
        raise SyncError("Supply --search or at least one contact filter.")
    if search is not None and any(value is not None for value in (name, email, phone)):
        raise SyncError(
            "--search cannot be combined with --name, --email, or --phone; "
            "use explicit filters instead."
        )
    for key, value in values.items():
        if value is not None:
            if not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
                option = "filter-label" if key == "label" else key
                raise SyncError(f"--{option}: supply nonempty text without control characters.")
            values[key] = value.strip()
    criteria = []
    for key, value in values.items():
        if value is None or key == "label":
            continue
        if key == "search":
            criteria.append(identifier_kind(value))
        elif key == "phone":
            parsed = resolution_phone_key(value)
            if parsed is None:
                raise SyncError(
                    "--phone: supply a phone number or suffix, optionally with an extension."
                )
            criteria.append((key, parsed))
        elif key == "email":
            try:
                address = bare_address(value)
            except SyncError as exc:
                raise SyncError(f"--email {value!r}: {exc}") from exc
            criteria.append((key, address_key(address)))
        else:
            criteria.append((key, normalized(value)))
    return ContactFilters(tuple(criteria), values["label"], exact)


def describe_contact(person):
    """One-line identity; only the matching input is added by the resolver."""
    title = " ".join(contact_title(person).split())
    details = [f"{title} ({person['resourceName'].split('/')[-1]})"]
    company = next((o.get("name") for o in person.get("organizations", []) if o.get("name")), None)
    if company and normalized(company) != normalized(title):
        details.append(" ".join(company.split()))
    return " — ".join(details)


def resolve_contacts(api, identifiers, *, show_matches=True):
    """Return resources mapped to stable review numbers, or None on cancellation."""
    parsed = [(value, *identifier_kind(value)) for value in identifiers]
    people = []
    if any(kind != "id" for _, kind, _ in parsed):
        with StageProgress() as progress:
            progress.start("Finding matching contacts")
            people = read_match_contacts(api)
    resolved, numbers = {}, {}
    pending, skipped_contacts = {}, {}
    unmatched = []
    selected_links = 0
    ambiguous = False
    shown = False

    def flush_matches():
        nonlocal shown
        if pending:
            if show_matches:
                emit("", primary=False)
                emit_list(
                    "More matched contacts" if shown else "Matched contacts",
                    sorted(pending.items()),
                    unit=("contact", "contacts"),
                )
            pending.clear()
            shown = True

    def number(resource):
        if resource not in numbers:
            numbers[resource] = len(numbers) + 1
        return numbers[resource]

    for original, kind, value in parsed:
        if kind == "id":
            resolved[value] = number(value)
            selected_links += 1
            if value in skipped_contacts:
                flush_matches()
                earlier = skipped_contacts.pop(value)
                emit(
                    f"#{numbers[value]} selected through {original!r}; "
                    f"only the earlier identifier {earlier!r} was skipped.",
                    primary=False,
                )
            continue
        candidates = [p for p in people if matches(p, kind, value)]
        if not candidates:
            unmatched.append(original)
            continue
        rows = [(number(p["resourceName"]), describe_contact(p)) for p in candidates]
        if len(candidates) > 1:
            ambiguous = True
            flush_matches()
            emit("", primary=False)
            shown = True
            emit_list(
                f"Multiple contacts match {original!r}",
                rows,
                unit=("contact", "contacts"),
            )
            if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
                raise SyncError(
                    "Multiple contacts match; rerun interactively or use contact IDs. "
                    "No changes made."
                )
            emit("", primary=False)
            selected = select_numbers(
                [i for i, _ in rows],
                noun="matching contacts",
                separate_response=True,
                skip_label="Skip this identifier",
                cancel_label="Cancel command",
            )
            if selected is None:
                return None
            if not selected:
                emit(f"Skipped {original!r} by choice.", primary=False)
                for person in candidates:
                    skipped_contacts[person["resourceName"]] = original
                continue
            candidates = [p for p in candidates if numbers[p["resourceName"]] in selected]
        else:
            person = candidates[0]
            n = numbers[person["resourceName"]]
            text = pending.get(n, describe_contact(person))
            if kind in {"email", "phone"} or normalized(original) != normalized(
                contact_title(person)
            ):
                text += f" — {original}"
            pending[n] = text
        selected_links += len(candidates)
        for person in candidates:
            resource = person["resourceName"]
            resolved[resource] = numbers[resource]
            if resource in skipped_contacts:
                flush_matches()
                earlier = skipped_contacts.pop(resource)
                emit(
                    f"#{numbers[resource]} matched through {original!r}; "
                    f"only the earlier identifier {earlier!r} was skipped.",
                    primary=False,
                )
    flush_matches()
    if unmatched:
        emit("", primary=False)
        emit_list("Unmatched inputs", enumerate(unmatched, 1), unit=("input", "inputs"))
        emit("Skipped these inputs; no matching saved contacts.", primary=False)
    overlap = selected_links > len(resolved)
    if overlap or ambiguous or unmatched:
        emit("", primary=False)
        emit(
            f"Selected {len(resolved)} {'contact' if len(resolved) == 1 else 'contacts'} for review."
        )
        if overlap:
            emit(
                "Overlapping inputs refer to the same contacts; each contact will be processed once.",
                primary=False,
            )
        emit("", primary=False)
    return dict(sorted(resolved.items(), key=lambda item: item[1]))


def read_resolved_contact(api, resource, fields):
    """Skip a missing target; transport, authorization and incomplete reads still fail."""
    try:
        return api.get_contact(resource, fields)
    except ContactFailure:
        # get_contact uses ContactFailure only for an explicit not-found response.
        emit(f"Skipped {resource.split('/')[-1]!r}: contact not found.")
        return None


def resolve_single_contact(api, identifier):
    """Resolve one exact identifier; IDs bypass the scan, ambiguity never chooses implicitly."""
    original = load_identifiers(identifier)[0]
    kind, value = identifier_kind(original)
    if kind == "id":
        return value
    with StageProgress() as progress:
        progress.start("Finding matching contacts")
        candidates = [p for p in read_match_contacts(api) if matches(p, kind, value)]
    if not candidates:
        raise SyncError(f"No saved contact matches {original!r}; no changes made.")
    if len(candidates) == 1:
        return candidates[0]["resourceName"]
    # Reuse the read-only listing's details to distinguish contacts sharing a name or phone.
    from .contact_listing import contact_row

    candidates.sort(key=lambda p: (normalized(describe_contact(p)), p["resourceName"]))
    emit_list(
        f"Multiple contacts match {original!r}",
        [(n, contact_row(p)) for n, p in enumerate(candidates, 1)],
        unit=("contact", "contacts"),
    )
    if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        raise SyncError(
            "Multiple contacts match; use a contact ID or rerun interactively. No changes made."
        )
    emit("", primary=False)
    selected = select_one(range(1, len(candidates) + 1), noun="contact")
    return candidates[selected - 1]["resourceName"] if selected is not None else None


def load_batch_identifiers(contacts=None, file=None):
    """Combine repeatable inline targets and one file, validating before account access."""
    values = list(contacts or [])
    if file is not None:
        values.extend(file_identifiers(file))
    if not values:
        raise SyncError("Supply --contact or a nonempty --contact-file.")
    result = []
    for value in values:
        value = load_identifiers(value)[0]
        identifier_kind(value)
        if value not in result:
            result.append(value)
    return result


BATCH_COMMANDS = {
    "remove-contact",
    "add-field",
    "remove-field",
    "add-phone",
    "add-email",
    "add-custom-field",
    "remove-custom-field",
    "remove-phone",
    "remove-email",
    "remove-label",
    "add-label",
    "format-phone",
    "list-email",
    "list-phone",
    "list-label",
}
FILTER_KEYS = ("search", "name", "email", "phone", "company")


def prepare_batch_targets(args):
    """Validate identifier/search modes before authorization; preserve account-only mode."""
    values = {key: getattr(args, key, None) for key in FILTER_KEYS}
    values["label"] = getattr(args, "filter_label", None)
    exact = getattr(args, "exact", False)
    searching = exact or any(value is not None for value in values.values())
    explicit = args.contact is not None or args.contact_file is not None
    if searching:
        if explicit:
            raise SyncError(
                "Contact search filters cannot be combined with --contact or --contact-file."
            )
        args.contact_filters = contact_filters(**values, exact=exact)
        args.contact_identifiers = []
    elif explicit or args.command not in {"add-label", "list-label"}:
        args.contact_identifiers = load_batch_identifiers(args.contact, args.contact_file)


def resolve_batch_contacts(api, args, *, show_matches=True):
    """Search matches are intentional targets, not ambiguous individual identifiers."""
    filters = getattr(args, "contact_filters", None)
    if filters is None:
        return resolve_contacts(api, args.contact_identifiers, show_matches=show_matches)
    from .contact_search import find_contacts

    people = find_contacts(api, filters)
    resources = {person["resourceName"]: number for number, person in enumerate(people, 1)}
    if show_matches:
        emit_list(
            "Matching contacts",
            ((resources[person["resourceName"]], describe_contact(person)) for person in people),
            unit=("contact", "contacts"),
        )
    return resources

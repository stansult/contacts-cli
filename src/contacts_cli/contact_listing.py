"""Read-only lookup using the shared contact resolver's matching rules."""

from .contact_create import format_entry
from .contact_matches import contact_title
from .contact_resolution import describe_contact, read_resolved_contact, resolve_contacts
from .contact_search import find_contacts
from .label_data import contact_groups, memberships
from .list_view import DetailRow
from .output import emit, emit_list


def contact_row(person):
    lines = [describe_contact(person)]
    for field, label in (("emailAddresses", "Email"), ("phoneNumbers", "Phone")):
        for entry in person.get(field, []):
            if field == "phoneNumbers":
                entry = {key: value for key, value in entry.items() if key != "canonicalForm"}
            lines.append(f"\t{label}: {format_entry(field, entry)}")
    return DetailRow(lines[0], lines[1:])


def run_list_contacts(api, filters, *, all_fields=False, identifiers=()):
    status = 0
    if filters is None:
        resources = resolve_contacts(api, identifiers, show_matches=False)
        if resources is None:
            emit("Cancelled; nothing listed.")
            return 0
        if not resources:
            emit("No contacts selected; nothing to list.")
            return 0
        count = len(resources)
        rows, status = read_contact_rows(
            api, resources, all_fields=all_fields, missing_is_error=False
        )
        emit("", primary=False)
    else:
        people = find_contacts(api, filters)
        count = len(people)
        if all_fields and people:
            resources = {p["resourceName"]: n for n, p in enumerate(people, 1)}
            rows, status = read_contact_rows(api, resources, all_fields=True)
            emit("", primary=False)
        else:
            rows = [(number, contact_row(person)) for number, person in enumerate(people, 1)]
    if status:
        if rows:
            emit_list(
                "Contacts read (incomplete)",
                rows,
                unit=("contact", "contacts"),
                compact=status != 130,
            )
        noun = "contact" if count == 1 else "contacts"
        emit(f"Listed {len(rows)} of {count} matching {noun}; listing incomplete.")
        return status
    emit_list(
        "Matching contacts" if filters is not None else "Contacts",
        rows,
        unit=("contact", "contacts"),
    )
    return 0


def display_address(entry):
    """Prefer saved freeform text, retaining structured information absent from it."""
    import re

    from .contact_create import human_key, readable

    formatted = entry.get("formattedValue")
    if not formatted:
        return format_entry("addresses", entry)

    def words(value):
        return " " + " ".join(re.findall(r"\w+", str(value).casefold())) + " "

    text = words(formatted)
    lines = formatted.split("\n")
    if entry.get("type"):
        lines[0] += " — " + entry["type"]
    for key, value in entry.items():
        if key not in {"formattedValue", "type"} and words(value) not in text:
            lines.append(f"{human_key(key)}: {readable(value)}")
    return "\n".join(lines)


def full_contact_row(person, schemas, groups):
    """Readable saved data only; preserve duplicates, omit generated API details."""
    from .contact_create import FIELD_NAMES, human_key
    from .duplicate import COPY_FIELDS, clean
    from .label_edit import label_rows

    lines = [describe_contact(person)]
    fields = dict.fromkeys([*FIELD_NAMES, *COPY_FIELDS.split(",")])
    for field in fields:
        if field == "memberships":
            continue
        values = clean(person.get(field, []), schemas["Person"]["properties"][field], schemas)
        for entry in values:
            entry = {k: v for k, v in entry.items() if k not in {"metadata", "canonicalForm"}}
            if field == "names":
                full_name = entry.get("unstructuredName")
                if full_name and " ".join(full_name.split()) == " ".join(
                    contact_title(person).split()
                ):
                    entry.pop("unstructuredName")
                order = (
                    "givenName",
                    "middleName",
                    "familyName",
                    "honorificPrefix",
                    "honorificSuffix",
                    "unstructuredName",
                )
                entry = {
                    key: entry[key]
                    for key in (*order, *sorted(entry.keys() - set(order)))
                    if key in entry
                }
            if field == "biographies" and entry.get("contentType") == "TEXT_PLAIN":
                entry.pop("contentType")
            if not entry:
                continue
            label = {
                "genders": "Gender",
                "imClients": "IM account",
                "relations": "Relationship",
            }.get(field, FIELD_NAMES.get(field, human_key(field)))
            value = display_address(entry) if field == "addresses" else format_entry(field, entry)
            if field in {"imClients", "relations"}:
                keys = (
                    ("username", "protocol", "type") if field == "imClients" else ("person", "type")
                )
                value = " — ".join(entry[key] for key in keys if entry.get(key))
            value = value.replace("\n", "\n\t  ")
            lines.append(f"\t{label}: {value}")
    current = memberships(person)
    for _, name in label_rows(groups, current):
        lines.append(f"\tLabel: {name}")
    known = {group.get("resourceName") for group in groups}
    for resource in sorted(current - known - {"contactGroups/myContacts", "contactGroups/starred"}):
        lines.append(f"\tLabel: name unavailable ({resource})")
    if any(not photo.get("default", False) for photo in person.get("photos", [])):
        lines.append("\tPhoto: saved")
    return DetailRow(lines[0], lines[1:])


def read_contact_rows(api, resources, *, all_fields, missing_is_error=True):
    from .contact_matches import MATCH_FIELDS
    from .duplicate import READ_FIELDS
    from .errors import SyncError
    from .progress import StageProgress

    rows, groups = [], None
    status = 0
    noun = "contact" if len(resources) == 1 else "contacts"
    with StageProgress() as progress:
        progress.start("Reading contact details", details=f"0 of {len(resources)} {noun}")
        for position, (resource, number) in enumerate(resources.items(), 1):
            try:
                person = read_resolved_contact(
                    api, resource, READ_FIELDS if all_fields else MATCH_FIELDS
                )
                if person is None:
                    if missing_is_error:
                        status = 1
                    continue
                if all_fields and groups is None and memberships(person):
                    groups = contact_groups(api)
                rows.append(
                    (
                        number,
                        full_contact_row(person, api.people._rootDesc["schemas"], groups or [])
                        if all_fields
                        else contact_row(person),
                    )
                )
                progress.update(f"{position} of {len(resources)} {noun}")
            except (SyncError, KeyboardInterrupt) as exc:
                status = 130 if isinstance(exc, KeyboardInterrupt) else 1
                progress.finish(status="interrupted" if status == 130 else "failed")
                emit(
                    f"Listing incomplete at contact #{number}: "
                    + ("interrupted." if status == 130 else str(exc))
                )
                break
        if not status:
            progress.details = ""
            progress.finish(
                f"Read details for {len(rows)} {'contact' if len(rows) == 1 else 'contacts'}"
            )
        else:
            progress.finish(status="interrupted" if status == 130 else "failed")
    return rows, status

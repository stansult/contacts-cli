"""Read-only lookup using the shared contact resolver's matching rules."""

from .contact_create import format_entry
from .contact_resolution import describe_contact
from .contact_search import find_contacts
from .output import emit_list


def contact_row(person):
    lines = [describe_contact(person)]
    for field, label in (("emailAddresses", "Email"), ("phoneNumbers", "Phone")):
        for entry in person.get(field, []):
            if field == "phoneNumbers" and entry.get("canonicalForm") == entry.get("value"):
                entry = {key: value for key, value in entry.items() if key != "canonicalForm"}
            lines.append(f"     {label}: {format_entry(field, entry)}")
    return "\n".join(lines)


def run_list_contacts(api, filters):
    people = find_contacts(api, filters)
    emit_list(
        "Matching contacts",
        ((number, contact_row(person)) for number, person in enumerate(people, 1)),
        unit=("contact", "contacts"),
    )
    return 0

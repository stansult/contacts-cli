"""Collection-only matching decisions; no changes to generic import prompts."""

from .candidate_review_ui import answer
from .contact_create import format_entry
from .contact_matches import contact_title
from .list_view import DetailRow, ListViews
from .output import emit, emit_list


class BackToDraft(Exception):
    """Return to the editable draft without saving any matching decisions."""


def conflict_choice(conflict, *, back_label="Back to edit"):
    with ListViews():
        emit("")
        emit(conflict.describe())
        while True:
            emit("")
            emit(
                "  k   Keep existing values\n  r   Use incoming values"
                + ("\n  o   Keep both entries" if conflict.both else "")
                + f"\n  b   {back_label}\n  q   Cancel",
                primary=False,
                menu=True,
            )
            choice = answer("Choose an option (Enter = keep existing): ").casefold()
            if choice == "b":
                raise BackToDraft
            if choice in {"", "k"}:
                return "k"
            if choice == "o" and conflict.both:
                return "b"
            if choice == "r":
                if len(conflict.saved) == 1:
                    return "r"
                with ListViews():
                    emit_list(
                        "Existing entries",
                        [
                            (n, format_entry(conflict.field, e))
                            for n, e in enumerate(conflict.saved, 1)
                        ],
                    )
                    while True:
                        value = answer("Choose one entry (Enter/b = back; q = cancel): ")
                        if value.casefold() in {"", "b"}:
                            break
                        if value.isdecimal() and 1 <= int(value) <= len(conflict.saved):
                            return "r", int(value) - 1
                        emit("Choose one displayed entry number.")
            else:
                emit("Choose an available option.")


def comparison_row(person, title):
    details = []
    for company in person.get("organizations", []):
        if company.get("name") and company["name"] != contact_title(person):
            details.append("\tCompany: " + company["name"])
    for field, label in (("emailAddresses", "Email"), ("phoneNumbers", "Phone")):
        for entry in person.get(field, []):
            if entry.get("value"):
                details.append(f"\t{label}: {entry['value']}")
    return DetailRow(title, details)


def match_choice(person, found, details):
    single = len(found) == 1
    rows = [(None if single else "", comparison_row(person, "Incoming: " + contact_title(person)))]
    for n, (resource, _, reasons) in enumerate(found, 1):
        saved = details[resource]
        title = f"{contact_title(saved)} ({resource.removeprefix('people/')})"
        if single:
            title = "Existing: " + title
        else:
            title += " — Matched by " + " and ".join(reasons)
        rows.append((None if single else n, comparison_row(saved, title)))
    with ListViews():
        emit("")
        emit_list(
            "Found a contact with the same name"
            if single
            else f"Saved contacts: {len(found)} possible matches",
            rows,
            unit=("contact", "contacts"),
            show_count=False,
        )
        options = [
            ("u" if single else "NUMBER", "Update this saved contact"),
            ("c", "Create separately"),
            ("s", "Skip this contact"),
            ("b", "Back to edit"),
            ("q", "Cancel"),
        ]
        width = len(options[0][0])
        while True:
            emit("")
            emit(
                "\n".join(f"  {key:<{width}}   {label}" for key, label in options),
                primary=False,
                menu=True,
            )
            choice = answer("Choose a target or option (Enter = back): ").casefold()
            if choice in {"", "b"}:
                raise BackToDraft
            if choice in {"c", "s"}:
                return choice
            if single and choice == "u":
                return found[0][0]
            if not single and choice.isdecimal() and 1 <= int(choice) <= len(found):
                return found[int(choice) - 1][0]
            emit(
                "Choose u, c, s, b, or q."
                if single
                else "Choose one displayed contact number, c, s, b, or q."
            )

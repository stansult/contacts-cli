"""Collection-only matching decisions; no changes to generic import prompts."""

from .candidate_review_ui import answer
from .contact_create import format_entry
from .contact_matches import contact_title
from .list_view import ListViews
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


def match_choice(number, person, found):
    with ListViews():
        emit("")
        emit(f"Existing matches for contact #{number}: {contact_title(person)}")
        emit_list(
            "Saved contacts",
            [
                (n, f"{contact_title(p)} ({r.removeprefix('people/')}) — " + ", ".join(reasons))
                for n, (r, p, reasons) in enumerate(found, 1)
            ],
            unit=("contact", "contacts"),
            primary=False,
        )
        emit("Choose a saved contact to update, or create a separate contact.", primary=False)
        while True:
            emit("")
            emit(
                "  NUMBER   Update this saved contact\n  c        Create separately\n"
                "  s        Skip this contact\n  b        Back to edit\n  q        Cancel",
                primary=False,
                menu=True,
            )
            choice = answer("Choose a target or option (Enter = back): ").casefold()
            if choice in {"", "b"}:
                raise BackToDraft
            if choice in {"c", "s"}:
                return choice
            if choice.isdecimal() and 1 <= int(choice) <= len(found):
                return found[int(choice) - 1][0]
            emit("Choose one displayed contact number, c, s, b, or q.")

"""Collection-local editing: back is local; no selection is approval to save."""

from copy import deepcopy

from .candidate_review_ui import answer
from .collection_decisions import BackToDraft, conflict_choice
from .contact_inputs import inline_name, text_value
from .errors import CompanySourceNotFound, SyncError
from .list_view import ListViews
from .output import emit, emit_list
from .selection import parse_selection
from .shared_information import shared_entries
from .shared_information_ui import entry_text


def menu(lines, prompt="Choose an option (Enter = back): "):
    emit("")
    emit(
        "\n".join(f"  {key:<7} {label}" if key else "" for key, label in lines),
        primary=False,
        menu=True,
    )
    return answer(prompt).casefold()


def choose_numbers(numbers, prompt, *, current=None):
    while True:
        choices = [
            ("all", "Select all"),
            ("1,3-5", "Select numbers or ranges"),
            ("b", "Back"),
            ("q", "Cancel"),
        ]
        value = menu(choices, prompt)
        if value == "b" or (not value and current is None):
            return None
        if not value:
            return list(current)
        try:
            selected = parse_selection(value, numbers)
            if selected:
                return selected
        except ValueError as exc:
            emit(str(exc))


def typed(label, validator):
    with ListViews():
        while True:
            value = answer(f"{label} (Enter = back; q = cancel): ")
            if not value:
                return None
            try:
                validator(value)
            except SyncError as exc:
                emit(str(exc))
                continue
            return value


def manual_source(loader):
    with ListViews():
        emit("Search saved contacts.")
        emit("Enter a name/company, email, full phone, ID or URL.", primary=False)
        while True:
            value = typed(
                "Search text",
                lambda v: text_value(v, "Saved contact"),
            )
            if value is None:
                return None
            try:
                source = loader(value)
                if source is not None:
                    return source
            except CompanySourceNotFound as exc:
                emit(str(exc))


def search_result(found, *, company_only):
    """Back returns to search; cancellation remains distinct and propagates."""
    from .contact_listing import contact_row

    with ListViews():
        emit("")
        emit_list(
            "Company contacts" if company_only else "Saved contacts",
            [(n, contact_row(person)) for n, person in enumerate(found, 1)],
            unit=("contact", "contacts"),
        )
        while True:
            selected = menu(
                [("NUMBER", "Choose this contact"), ("b", "Back to search"), ("q", "Cancel")],
                "Choose one contact number (Enter = back to search): ",
            )
            if selected in {"", "b"}:
                return None
            if selected.isdecimal() and 1 <= int(selected) <= len(found):
                return int(selected)
            emit("Choose one displayed contact number, b to search again, or q to cancel.")


def company_name(plan, number, suggestions, loader):
    emails = [plan.candidates[n]["email"] for n in plan.proposals[number].sources]
    rows = suggestions(emails) if suggestions else []
    names = {}
    for _, organization in rows:
        name = organization.get("name", "").strip()
        if name:
            names.setdefault(" ".join(name.casefold().split()), name)
    names = list(names.values())
    with ListViews():
        if names:
            emit("")
            emit_list("Companies", list(enumerate(names, 1)), unit=("company", "companies"))
        while True:
            value = menu(
                [
                    ("t", "Type a company"),
                    *([("s", "Search saved contacts")] if loader else []),
                    ("b", "Back"),
                    ("q", "Cancel"),
                ]
            )
            if value in {"", "b"}:
                return None
            if value.isdecimal() and 1 <= int(value) <= len(names):
                return names[int(value) - 1]
            if value == "t":
                name = typed("Company name", lambda v: text_value(v, "Company name"))
                if name is not None:
                    return name
            elif value == "s" and loader:
                source = manual_source(loader)
                if source:
                    found = list(
                        dict.fromkeys(
                            o["name"].strip()
                            for o in source.data.get("organizations", [])
                            if o.get("name", "").strip()
                        )
                    )
                    if not found:
                        emit("That contact has no company name. Try another contact.")
                        continue
                    with ListViews():
                        emit_list(
                            "Companies", list(enumerate(found, 1)), unit=("company", "companies")
                        )
                        while True:
                            chosen = answer(
                                "Choose a company number (Enter/b = back; q = cancel): "
                            )
                            if chosen.casefold() in {"", "b"}:
                                break
                            if chosen.isdecimal() and 1 <= int(chosen) <= len(found):
                                return found[int(chosen) - 1]
                            emit("Choose one displayed company number.")
            else:
                emit("Choose a displayed company number or an available option.")


def edit_contact(plan, number, *, suggestions=None, loader=None):
    """A completed edit returns home; leaving a child menu keeps the parent available."""
    from .collection_flow import draft_rows

    with ListViews():
        emit("")
        emit_list(
            "Edit contact:",
            [(number, dict(draft_rows(plan))[number])],
            unit=("contact", "contacts"),
            show_count=False,
        )
        proposal = plan.proposals[number]
        show_names = len(proposal.alternatives) > 1 or (
            proposal.alternatives and proposal.name != proposal.alternatives[0]
        )
        if show_names:
            emit_list(
                "Observed names",
                list(enumerate(proposal.alternatives, 1)),
                unit=("name", "names"),
                primary=False,
            )
        while True:
            value = menu(
                [
                    ("t", "Type a name"),
                    ("o", "Use a company instead of a personal name"),
                    ("c", "Set company; keep personal name"),
                    ("l", "Leave personal name blank"),
                    ("d", "Remove company or copied information"),
                    ("b", "Back"),
                    ("q", "Cancel"),
                ]
            )
            if value in {"", "b"}:
                return False
            if show_names and value.isdecimal() and 1 <= int(value) <= len(proposal.alternatives):
                plan.choose_name(number, proposal.alternatives[int(value) - 1])
                return True
            if value == "t":
                name = typed("Name", lambda v: inline_name(name=v))
                if name is not None:
                    plan.choose_name(number, name)
                    return True
            elif value in {"o", "c"}:
                name = company_name(plan, number, suggestions, loader)
                if name is not None:
                    plan.set_company(number, name, company_only=value == "o")
                    return True
            elif value == "l":
                plan.choose_name(number, None)
                return True
            elif value == "d":
                entries = shared_entries(plan.proposals[number].information or {})
                if not entries:
                    emit("No company or copied information to remove.")
                    continue
                with ListViews():
                    emit_list(
                        "Information to remove from this draft",
                        [(e.number, entry_text(e)) for e in entries],
                    )
                    selected = choose_numbers(
                        [e.number for e in entries], "Remove which entries (Enter = back): "
                    )
                    if selected:
                        plan.remove_information(
                            number, [e for e in entries if e.number in selected]
                        )
                        return True
            else:
                emit("Choose a displayed name number or an available option.")


def destinations(plan):
    from .collection_flow import draft_rows

    if len(plan.proposals) == 1:
        return list(plan.proposals)
    with ListViews():
        emit("")
        emit_list("Copy information to contacts", draft_rows(plan), unit=("contact", "contacts"))
        return choose_numbers(plan.proposals, "Choose destination contacts (Enter = back): ")


def copy_source(plan, numbers, loader, suggestions):
    emails = [
        plan.candidates[n]["email"] for number in numbers for n in plan.proposals[number].sources
    ]
    sources = suggestions(emails) if suggestions else []
    with ListViews():
        if sources:
            emit_list(
                "Saved contacts",
                [(n, s.title) for n, s in enumerate(sources, 1)],
                unit=("contact", "contacts"),
            )
            while True:
                value = menu([("s", "Search another contact"), ("b", "Back"), ("q", "Cancel")])
                if value in {"", "b"}:
                    return None
                if value.isdecimal() and 1 <= int(value) <= len(sources):
                    return sources[int(value) - 1]
                if value == "s":
                    source = manual_source(loader)
                    if source:
                        return source
                else:
                    emit("Choose a displayed contact number or an available option.")
        else:
            return manual_source(loader)


def copy_bundle(plan, *, source=None, loader=None, suggestions=None):
    while True:
        numbers = destinations(plan)
        if not numbers:
            return False
        while True:
            chosen = source or copy_source(plan, numbers, loader, suggestions)
            if chosen is None:
                break
            if copy_fields(plan, numbers, chosen):
                return True
            if source is not None:
                break
        if len(plan.proposals) == 1:
            return False


def copy_fields(plan, numbers, source):
    data = deepcopy(source.data)
    if source.model:
        organizations = [
            {k: o[k] for k in ("name", "location") if o.get(k)}
            for o in data.pop("organizations", [])
            if o.get("name", "").strip()
        ]
        if organizations:
            data["organizations"] = organizations
    entries = shared_entries(data)
    if not entries:
        emit("No supported information to copy.")
        return False
    with ListViews():
        emit("")
        emit(source.title)
        emit_list(
            "Information to copy", [(e.number, entry_text(e)) for e in entries], primary=False
        )
        emit(
            "Only selected entries will be copied; all includes displayed phones and custom fields.",
            primary=False,
        )
        while True:
            selected = choose_numbers(
                [e.number for e in entries], "Choose information (Enter = back): "
            )
            if not selected:
                return False
            bundle = {}
            for entry in entries:
                if entry.number in selected:
                    bundle.setdefault(entry.field, []).append(entry.value)
            try:
                plan.copy_information(
                    numbers,
                    bundle,
                    resolver=lambda conflict: conflict_choice(
                        conflict, back_label="Back to information selection"
                    ),
                )
            except BackToDraft:
                continue
            break
    emit("Information added to the draft; review it before saving.")
    return True

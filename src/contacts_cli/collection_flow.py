"""One home screen for collection drafts; matching/saving remains an injected operation."""

from .candidate_review_ui import CancelReview, show_candidates
from .collection_draft import CollectionDraft
from .collection_editor import choose_numbers, copy_bundle, edit_contact, menu
from .list_view import DetailRow, ListViews
from .output import emit, emit_list
from .shared_information import shared_entries
from .shared_information_ui import entry_text


def draft_rows(plan):
    rows = []
    for number, p in plan.proposals.items():
        information = dict(p.information or {})
        organizations = information.get("organizations", [])
        title = p.name or ("Name or company needed" if not p.resolved else "No personal name")
        details = []
        if not p.name and organizations:
            title = "Company: " + organizations[0].get("name", "")
            information = dict(information)
            information["organizations"] = organizations[1:]
            extra = {k: v for k, v in organizations[0].items() if k != "name"}
            if extra:
                details.append(
                    "\tCompany details: " + "; ".join(f"{k}: {v}" for k, v in extra.items())
                )
        details += [
            "\t- "
            + plan.candidates[n]["email"]
            + (f" — {plan.email_label}" if plan.email_label is not None else "")
            for n in p.sources
        ]
        details += ["\t" + entry_text(e) for e in shared_entries(information)]
        rows.append((number, DetailRow(title, details)))
    return rows


def draft_options(count, *, combined, can_continue, can_copy, source_pending):
    options = []
    if can_continue:
        if count > 1:
            label = f"Continue with {count} separate contacts"
        else:
            label = "Continue with 1 combined contact" if combined else "Continue with this contact"
        options.append(("s", label))
    if count > 1:
        options.append(("c", "Combine into one contact"))
    elif combined:
        options.append(("u", "Undo combination"))
    if options:
        options.append(("", ""))
    options.append(("NUMBER", "Edit a contact") if count > 1 else ("e", "Edit name or company"))
    if can_copy or source_pending:
        options.append(
            (
                "a",
                "Copy supplied information"
                if source_pending
                else "Copy information from a saved contact",
            )
        )
    return [*options, ("", ""), ("b", "Back to address selection"), ("q", "Cancel")]


def discard_changes():
    emit("Changing the selection or layout resets edited names, companies and copied information.")
    while True:
        value = menu(
            [("y", "Reset these draft edits"), ("b", "Keep current drafts"), ("q", "Cancel")],
            "Reset edits (Enter = keep drafts): ",
        )
        if value in {"", "b", "n"}:
            return False
        if value == "y":
            return True
        emit("Choose y, b, or q.")


def select_addresses(result, settings, previous=None):
    with ListViews():
        emit("")
        show_candidates(result.candidates, settings)
        if not result.snapshot["complete"] or result.snapshot["gaps"]:
            emit("Discovery is incomplete; review only the available addresses.", primary=False)
        if previous is not None:
            emit("Current selection: " + ", ".join(map(str, previous)), primary=False)
        return choose_numbers(
            [c["number"] for c in result.candidates],
            "Choose email addresses (Enter = keep selection): "
            if previous
            else "Choose email addresses (Enter = back): ",
            current=previous,
        )


def review_candidates(
    result,
    settings,
    *,
    email_label=None,
    shared_loader=None,
    save_plan=None,
    model_loader=None,
    company_loader=None,
    company_suggestions=None,
    copy_suggestions=None,
):
    if not result.candidates:
        emit("No email addresses to review.")
        return 0
    try:
        selected = select_addresses(result, settings)
        if not selected:
            return 0
        plan = CollectionDraft(result.candidates, selected, email_label=email_label)
        source = None
        source_pending = shared_loader is not None
        edited = False
        while True:
            with ListViews():
                emit("")
                emit_list(
                    f"Proposed contacts: {len(plan.proposals)}",
                    draft_rows(plan),
                    show_count=False,
                    unit=("contact", "contacts"),
                )
                if source_pending:
                    emit(
                        "Supplied information is available to copy; it has not been applied.",
                        primary=False,
                    )
                options = draft_options(
                    len(plan.proposals),
                    combined=len(plan.proposals) == 1 and len(selected) > 1,
                    can_continue=bool(save_plan),
                    can_copy=bool(model_loader),
                    source_pending=source_pending,
                )
                while True:
                    value = menu(options, "Choose an option (Enter = stay here): ")
                    if not value:
                        emit("Choose an edit, continue, go back, or cancel.")
                        continue
                    number = (
                        next(iter(plan.proposals))
                        if value == "e" and len(plan.proposals) == 1
                        else (
                            int(value)
                            if value.isdecimal() and int(value) in plan.proposals
                            else None
                        )
                    )
                    if number is not None:
                        if edit_contact(
                            plan, number, suggestions=company_suggestions, loader=company_loader
                        ):
                            edited = True
                            break
                        continue
                    if value == "a" and (model_loader or source_pending):
                        if source_pending and source is None:
                            source = shared_loader()
                            if source is None:
                                raise CancelReview
                        if copy_bundle(
                            plan,
                            source=source if source_pending else None,
                            loader=model_loader,
                            suggestions=copy_suggestions,
                        ):
                            edited = True
                            source_pending = False
                            break
                        continue
                    if value in {"c", "u", "x"} and len(selected) > 1:
                        combining = value == "c" and len(plan.proposals) > 1
                        separating = value in {"u", "x"} and len(plan.proposals) == 1
                        if not (combining or separating):
                            emit("Choose an available option.")
                            continue
                        if edited and not discard_changes():
                            continue
                        plan = CollectionDraft(result.candidates, selected, email_label=email_label)
                        if combining:
                            plan.combine(list(plan.proposals))
                        edited = False
                        source_pending = shared_loader is not None
                        break
                    if value == "b":
                        chosen = select_addresses(result, settings, selected)
                        if chosen and set(chosen) != set(selected):
                            if edited and not discard_changes():
                                continue
                            selected = chosen
                            plan = CollectionDraft(
                                result.candidates, selected, email_label=email_label
                            )
                            edited = False
                            source_pending = shared_loader is not None
                            break
                        continue
                    if value == "s" and save_plan:
                        ready = True
                        changed = False
                        for number, p in list(plan.proposals.items()):
                            if not p.resolved:
                                changed |= edit_contact(
                                    plan,
                                    number,
                                    suggestions=company_suggestions,
                                    loader=company_loader,
                                )
                                if not plan.proposals[number].resolved:
                                    ready = False
                                    break
                        edited |= changed
                        if not ready:
                            if changed:
                                break
                            continue
                        if source_pending:
                            emit(
                                "Choose whether to copy the supplied information before continuing."
                            )
                            decision = menu(
                                [
                                    ("a", "Copy supplied information"),
                                    ("k", "Continue without it"),
                                    ("b", "Back"),
                                    ("q", "Cancel"),
                                ]
                            )
                            if decision == "k":
                                source_pending = False
                            elif decision == "a":
                                if source is None:
                                    source = shared_loader()
                                    if source is None:
                                        raise CancelReview
                                if copy_bundle(plan, source=source):
                                    edited = True
                                    source_pending = False
                                break
                            else:
                                continue
                        code = save_plan(plan, plan.people())
                        if code is not None:
                            return code
                        break
                    emit("Choose a displayed contact number or an available option.")
    except CancelReview:
        emit("Cancelled; no contacts saved. Discovery remains available to resume.")
        return 0

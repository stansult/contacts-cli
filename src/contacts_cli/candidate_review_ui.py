"""Interactive, provisional contact review. No API client or persistence is accepted."""

import shutil

from .candidate_review import CandidatePlan, candidate_groups, name_alternatives
from .errors import SyncError
from .list_view import DetailRow, GroupHeading, ListViews, list_pages, numbered_lines, wrap_lines
from .output import emit, emit_list, preview_block
from .selection import select_numbers
from .timing import read_input


class CancelReview(Exception):
    pass


def answer(prompt):
    emit(prompt, end="", primary=False)
    try:
        value = read_input().strip()
    except EOFError:
        raise CancelReview from None
    if value.casefold() == "q":
        raise CancelReview
    return value


def candidate_row(item):
    names = name_alternatives([item])
    title = f"{names[0]} — {item['email']}" if len(names) == 1 else item["email"]
    if len(names) > 1:
        return DetailRow(title, [f"\t{len(names)} observed names"])
    return title


def show_candidates(candidates, settings):
    groups = candidate_groups(candidates, settings)
    rows = []
    for heading, items in groups:
        if len(groups) > 1:
            rows.append(
                (
                    "",
                    GroupHeading(
                        f"{heading}: {len(items)} {'candidate' if len(items) == 1 else 'candidates'}"
                    ),
                )
            )
        rows.extend((item["number"], candidate_row(item)) for item in items)
    list_heading = groups[0][0] if len(groups) == 1 else "Candidates"
    if list_heading == "Discovered candidates":
        list_heading = "Candidates"
    title = f"{list_heading}: {len(candidates)} candidates"
    size = shutil.get_terminal_size(fallback=(80, 24))
    overflow = (
        len(list_pages([(title, rows, None)], max(20, size.columns - 1), max(1, size.lines - 5)))
        > 1
    )
    summary = None
    if overflow:
        for limit in (2, 1):
            summary = []
            for heading, items in groups:
                if len(groups) > 1:
                    summary.append(
                        (
                            "",
                            f"{heading}: {len(items)} {'candidate' if len(items) == 1 else 'candidates'}",
                        )
                    )
                summary.extend((item["number"], candidate_row(item)) for item in items[:limit])
                remaining = max(0, len(items) - limit)
                if remaining:
                    summary.append(
                        (
                            "",
                            f"  … {remaining} more {'candidate' if remaining == 1 else 'candidates'}",
                        )
                    )
            if (
                len(wrap_lines(numbered_lines(summary), max(20, size.columns - 1)))
                <= size.lines - 10
            ):
                break
    emit_list(
        list_heading,
        rows,
        total=len(candidates),
        unit=("candidate", "candidates"),
        summary_rows=summary,
        auto_compact=False,
    )


def proposal_rows(plan):
    rows = []
    for number, proposal in plan.proposals.items():
        title = (
            f"Company: {proposal.company}"
            if proposal.company
            else proposal.name or ("Name needs review" if not proposal.resolved else "No name")
        )
        details = [
            f"\t- {plan.candidates[n]['email']}"
            + (f" — {plan.email_label}" if plan.email_label is not None else "")
            for n in proposal.sources
        ]
        if len(proposal.sources) > 1:
            details.append("\tCombined candidates: " + ", ".join(map(str, proposal.sources)))
        rows.append((number, DetailRow(title, details)))
    return rows


def choose_name(plan, number, *, leading_blank=True):
    proposal = plan.proposals[number]
    show_alternatives = len(proposal.alternatives) > 1 or (
        len(proposal.alternatives) == 1 and proposal.name != proposal.alternatives[0]
    )
    with ListViews():
        if leading_blank:
            emit("")
        with preview_block():
            emit(f"Name for proposed contact #{number}")
            for source in proposal.sources:
                emit(f"  - {plan.candidates[source]['email']}", primary=False)
            if show_alternatives:
                emit_list(
                    "Observed or previously chosen names",
                    list(enumerate(proposal.alternatives, 1)),
                    unit=("name", "names"),
                )
            if proposal.company:
                emit(f"Current company: {proposal.company}; no personal name", primary=False)
            elif proposal.resolved:
                emit(f"Current name: {proposal.name or '(no name)'}", primary=False)
        emit("")
        while True:
            emit(
                "  t   Type another name\n  o   Use a company instead of a contact name\n"
                "  b   Leave name blank\n  q   Cancel review",
                primary=False,
                menu=True,
            )
            value = answer(
                "Choose a name number or option (Enter = return to review): "
                if show_alternatives
                else "Choose an option (Enter = return to review): "
            )
            if not value:
                return False
            if value.casefold() == "b":
                plan.choose_name(number, None)
                return True
            if value.casefold() == "o":
                with ListViews():
                    emit("Enter the company name; q cancels review.", primary=False)
                    while True:
                        company = answer("Company name: ")
                        try:
                            plan.choose_company(number, company)
                        except SyncError as exc:
                            emit(str(exc))
                            continue
                        return True
            if value.casefold() == "t":
                with ListViews():
                    # Names such as 'v' and 'p' are text, not viewer shortcuts here.
                    emit("Enter the full name; q cancels review.", primary=False)
                    while True:
                        name = answer("Name: ")
                        try:
                            plan.choose_name(number, name)
                        except SyncError as exc:
                            emit(str(exc))
                            continue
                        return True
            choices = (
                {str(i): name for i, name in enumerate(proposal.alternatives, 1)}
                if show_alternatives
                else {}
            )
            if value in choices:
                plan.choose_name(number, choices[value])
                return True
            emit("Choose a displayed name number, t, o, b, or q; Enter returns to review.")


def choose_model(loader, *, replacing=False):
    from .contact_inputs import text_value
    from .contact_resolution import identifier_kind

    with ListViews():
        emit("")
        emit("Choose an existing contact to copy shared information from.")
        if replacing:
            emit(
                "Choosing a model replaces the previous shared source and resets its assignments.",
                primary=False,
            )
        while True:
            value = answer(
                "Model contact (name, email, full phone, ID or URL; Enter = return; q = cancel): "
            )
            if not value:
                return None
            try:
                text_value(value, "Model contact")
                identifier_kind(value)
            except SyncError as exc:
                emit(str(exc))
                continue
            source = loader(value)
            if source is None:
                raise CancelReview
            return source


def resolve_pending_names(plan):
    """Advance through unresolved proposals; Enter returns with earlier decisions retained."""
    changed = False
    for number, proposal in plan.proposals.items():
        if proposal.resolved:
            continue
        if not choose_name(plan, number):
            return False, changed
        changed = True
    return True, changed


def review_menu(plan, *, shared=False, saving=False, model=False):
    """Return exactly the controls available for the current proposal state."""
    numbers = list(plan.proposals)
    number_hint = str(numbers[0]) if len(numbers) == 1 else "NUMBER"
    options = [(number_hint, "Review name or company")]
    if len(numbers) > 1:
        options.append(("c", "Combine selected proposals into one contact"))
    if plan.history:
        options.append(("u", "Undo last combination and subsequent name/company edits"))
    if model:
        options.append(("m", "Use information from an existing contact"))
    if shared:
        options.append(("s", "Continue to shared information"))
    elif saving:
        options.append(
            (
                "s",
                "Continue with this 1 proposed contact"
                if len(numbers) == 1
                else f"Continue with these {len(numbers)} proposed contacts",
            )
        )
    options.extend(
        [
            ("r", "Reselect candidates (reset review choices)"),
            ("q", "Close"),
        ]
    )
    for key, label in options:
        emit(f"  {key:<8} {label}", primary=False, menu=True)
    return [key for key, _ in options[1:]]


def review_candidates(
    result, settings, *, email_label=None, shared_loader=None, save_plan=None, model_loader=None
):
    if not result.candidates:
        emit("No candidates to review; no contacts saved.")
        return
    first_selection = True
    shared_source = None
    try:
        while True:
            with ListViews():
                emit("")
                with preview_block():
                    show_candidates(result.candidates, settings)
                    if first_selection:
                        if save_plan is None:
                            emit("Contact saving coming soon.", primary=False)
                        if not result.snapshot["complete"]:
                            emit(
                                "Discovery is incomplete; these are saved participants.",
                                primary=False,
                            )
                        if result.snapshot["gaps"]:
                            emit(
                                "Discovery has omissions; some participants may be missing.",
                                primary=False,
                            )
                        if any(len(name_alternatives([item])) > 1 for item in result.candidates):
                            emit("Choose names after selecting candidates.", primary=False)
                first_selection = False
                emit("")
                selected = select_numbers(
                    [x["number"] for x in result.candidates], noun="candidates"
                )
                if selected is None:
                    raise CancelReview
            plan = CandidatePlan(result.candidates, selected, email_label=email_label)
            reselect = False
            first_preview = True
            while not reselect:
                with ListViews():
                    emit("")
                    emit_list(
                        "Proposed contacts"
                        + (" from incomplete discovery" if not result.snapshot["complete"] else ""),
                        proposal_rows(plan),
                        unit=("contact", "contacts"),
                    )
                    if first_preview:
                        if save_plan is not None:
                            emit(
                                "Each proposal is a separate contact unless you combine them.",
                                primary=False,
                            )
                            emit("Existing contacts will be checked before saving.", primary=False)
                        emit("Review choices last only for this session.", primary=False)
                        first_preview = False
                    emit("")
                    while True:
                        options = review_menu(
                            plan,
                            shared=shared_loader is not None or shared_source is not None,
                            saving=save_plan is not None,
                            model=model_loader is not None,
                        )
                        value = answer(
                            "Choose a contact number or option (Enter = close): "
                        ).casefold()
                        if not value:
                            raise CancelReview
                        if (
                            value == "s"
                            and (
                                shared_loader is not None
                                or shared_source is not None
                                or save_plan is not None
                            )
                        ) or (value == "m" and model_loader is not None):
                            ready, changed = resolve_pending_names(plan)
                            if not ready:
                                if changed:
                                    break  # Refresh edited names once when returning to proposals.
                                continue
                            if value == "m":
                                selected_source = choose_model(
                                    model_loader,
                                    replacing=shared_loader is not None
                                    or shared_source is not None,
                                )
                                if selected_source is None:
                                    if changed:
                                        break
                                    continue
                                shared_source = selected_source
                            if shared_loader is None and shared_source is None:
                                code = save_plan(plan, plan.people())
                                if code is not None:
                                    return code
                                break
                            if shared_source is None:
                                shared_source = shared_loader()
                            if shared_source is None:
                                raise CancelReview
                            from .shared_information_ui import review_shared

                            code = review_shared(plan, shared_source, save_plan=save_plan)
                            if code is not None:
                                return code
                            break
                        if value == "r":
                            reselect = True
                            break
                        if value == "c" and "c" in options:
                            chosen = select_numbers(
                                plan.proposals,
                                noun="proposed contacts to combine",
                                cancel_label="Cancel review",
                            )
                            if chosen is None:
                                raise CancelReview
                            try:
                                plan.combine(chosen)
                            except ValueError as exc:
                                emit(str(exc))
                                continue
                            break
                        if value == "u" and "u" in options:
                            plan.undo()
                            break
                        numbers = {str(n): n for n in plan.proposals}
                        if value in numbers:
                            if choose_name(plan, numbers[value]):
                                break  # Only redraw when the name actually changed.
                            continue
                        number_hint = (
                            f"displayed contact number {next(iter(numbers))}"
                            if len(numbers) == 1
                            else "a displayed contact number"
                        )
                        emit(f"Choose {number_hint}, or {', '.join(options)}.")
    except CancelReview:
        emit("Review closed; no contacts saved. Discovery remains available to resume.")
        return 0

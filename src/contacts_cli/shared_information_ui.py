"""Local shared-field selection and scoped previews; no account access or writes."""

from .candidate_review_ui import CancelReview, answer, choose_name, proposal_rows
from .contact_create import FIELD_NAMES, contact_preview, human_key, readable
from .contact_inputs import validate_entry
from .contact_listing import display_address
from .errors import SyncError
from .field_edit_ui import display_entry
from .list_view import DetailRow, ListViews
from .output import emit, emit_list, preview_block
from .selection import parse_selection, select_one
from .shared_information import (
    SharedAssignments,
    SharedEntry,
    organization_components,
    shared_entries,
)


def entry_text(entry):
    value = (
        display_address(entry.value)
        if entry.field == "addresses"
        else display_entry(entry.field, entry.value)
    )
    return f"{FIELD_NAMES[entry.field]}: {value}".replace("\n", "\n\t  ")


def select_local(numbers, *, prompt, default=None, allow_none=True):
    """Shared fields and recipients have separate explicitly titled number spaces."""
    while True:
        emit(
            "  all     Select all listed items\n  1,3-5   Select by number or range\n"
            + ("  none    Select none\n" if allow_none else "")
            + "  q       Cancel review",
            primary=False,
            menu=True,
        )
        value = answer(prompt)
        if not value and default is not None:
            return list(default)
        if value.casefold() == "none" and allow_none:
            return []
        try:
            return parse_selection(value, numbers)
        except ValueError as exc:
            emit(str(exc))


def select_model(source):
    entries = shared_entries(source.data)
    selected = []
    ordinary = [e for e in entries if e.field != "phoneNumbers"]
    if ordinary:
        with ListViews():
            emit("")
            emit_list("Model information", [(e.number, entry_text(e)) for e in ordinary])
            emit(
                "Company components are chosen next; phones are offered separately.", primary=False
            )
            numbers = select_local(
                [e.number for e in ordinary], prompt="Choose shared entries (no default): "
            )
        for entry in ordinary:
            if entry.number not in numbers:
                continue
            if entry.field != "organizations":
                selected.append(entry)
                continue
            components, defaults = organization_components(entry.value)
            with ListViews():
                emit("")
                emit_list(
                    f"Company components for model entry #{entry.number}",
                    [
                        (
                            n,
                            f"{human_key(k)}: {readable(v)}"
                            + (" (default)" if n in defaults else ""),
                        )
                        for n, (k, v) in enumerate(components, 1)
                    ],
                    unit=("component", "components"),
                )
                while True:
                    chosen = select_local(
                        range(1, len(components) + 1),
                        prompt="Choose components (Enter = marked defaults): ",
                        default=defaults,
                    )
                    value = {
                        key: value for n, (key, value) in enumerate(components, 1) if n in chosen
                    }
                    if not chosen:
                        break
                    try:
                        validate_entry("organizations", value, "Selected company components")
                    except SyncError as exc:
                        emit(str(exc))
                        continue
                    break
            if chosen:
                selected.append(
                    SharedEntry(
                        entry.number,
                        entry.field,
                        {key: value for n, (key, value) in enumerate(components, 1) if n in chosen},
                    )
                )
    phones = [e for e in entries if e.field == "phoneNumbers"]
    if phones:
        with ListViews():
            emit("")
            emit_list("Model phone numbers", [(e.number, entry_text(e)) for e in phones])
            numbers = select_local(
                [e.number for e in phones],
                prompt="Choose phone entries (Enter = none): ",
                default=[],
            )
        selected.extend(e for e in phones if e.number in numbers)
    # Preserve source entry numbers, including gaps left by skipped fields.
    return sorted(selected, key=lambda e: e.number)


def recipient_text(numbers, plan):
    if not numbers:
        return "none"
    if tuple(numbers) == tuple(plan.proposals):
        count = len(numbers)
        return (
            f"the proposed contact (#{numbers[0]})"
            if count == 1
            else f"all {count} proposed contacts"
        )
    return "; ".join(
        f"#{n} {plan.proposals[n].company or plan.proposals[n].name or '(no name)'}"
        for n in numbers
    )


def assignment_rows(assignments, plan):
    rows = []
    for number, entry in assignments.entries.items():
        text = entry_text(entry)
        sections = []
        if len(text) > 80 or "\n" in text:
            # Keep long notes/addresses out of the repeated page heading.
            text, value = text.split(": ", 1)
            sections.append("\t" + value)
        sections.append("\tRecipients: " + recipient_text(assignments.recipients[number], plan))
        rows.append((number, DetailRow(text, sections)))
    return rows


def choose_recipients(plan):
    with ListViews():
        emit("")
        emit_list("Proposed contact recipients", proposal_rows(plan), unit=("contact", "contacts"))
        return select_local(
            plan.proposals, prompt="Choose recipient contact numbers (all/none; no default): "
        )


def review_shared(plan, source, *, save_plan=None):
    """Return to candidate editing only after discarding assignments; q closes all review."""
    entries = select_model(source) if source.model else shared_entries(source.data)
    assignments = SharedAssignments(entries, plan)
    while True:
        # Exercise the same detached materialization used by the later reconciliation stage.
        assignments.people(plan)
        with ListViews():
            emit("")
            with preview_block():
                count = len(plan.proposals)
                emit(
                    f"Shared information for {count} proposed {'contact' if count == 1 else 'contacts'}:"
                )
                emit(source.title, primary=False)
                emit_list("Shared entries", assignment_rows(assignments, plan))
                if not assignments.entries:
                    emit("No shared information selected.", primary=False)
            emit("")
            while True:
                emit(
                    (
                        "  NUMBER(S)  Change recipients for shared entries\n"
                        if assignments.entries
                        else ""
                    )
                    + ("  s          Continue to matching and saving\n" if save_plan else "")
                    + "  c          View proposed contacts\n"
                    "  n          Review a contact name or company\n"
                    + (
                        "  f          Reselect shared information (reset recipients)\n"
                        if source.model
                        else "  f          Reset recipients to all proposed contacts\n"
                    )
                    + "  b          Return to candidate review (reset shared choices)\n"
                    "  q          Close",
                    primary=False,
                    menu=True,
                )
                value = answer("Choose an option (Enter = close): ").casefold()
                if not value:
                    raise CancelReview
                if value == "s" and save_plan is not None:
                    code = save_plan(plan, assignments.people(plan))
                    if code is not None:
                        return code
                    break
                if value == "b":
                    emit(
                        "Shared choices reset; candidate names, companies and combinations are retained."
                    )
                    return
                if value == "f":
                    entries = select_model(source) if source.model else shared_entries(source.data)
                    assignments = SharedAssignments(entries, plan)
                    break
                if value == "c":
                    with ListViews() as views:
                        emit("")
                        emit_list(
                            "Proposed contacts",
                            [(n, contact_preview(p)) for n, p in assignments.people(plan).items()],
                            unit=("contact", "contacts"),
                        )
                        views.finish(close_after_full=True)
                    emit("", primary=False)
                    continue
                if value == "n":
                    with ListViews():
                        emit("")
                        emit_list(
                            "Proposed contacts", proposal_rows(plan), unit=("contact", "contacts")
                        )
                        number = select_one(plan.proposals)
                        if number is None:
                            raise CancelReview
                        changed = choose_name(plan, number, leading_blank=False)
                    if changed:
                        proposal = plan.proposals[number]
                        emit(
                            f"Company for proposed contact #{number}: {proposal.company}"
                            if proposal.company
                            else f"Name for proposed contact #{number}: {proposal.name or '(no name)'}"
                        )
                        break
                    continue
                if assignments.entries:
                    try:
                        chosen = parse_selection(value, assignments.entries)
                    except ValueError as exc:
                        emit(str(exc))
                        continue
                    recipients = choose_recipients(plan)
                    assignments.assign(chosen, recipients)
                    break
                emit("Choose c, n, f, b, or q.")

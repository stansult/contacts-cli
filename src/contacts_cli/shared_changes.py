"""Reusable display grouping; callers supply semantic categories and indivisible detail blocks."""

from dataclasses import dataclass

from .list_view import ACTIVE_LISTS, COMPACT_AFTER, COMPACT_LINES, RepeatedNote, numbered_lines
from .output import emit, preview_block


@dataclass
class SharedChange:
    number: int | None
    contact: int
    identity: str
    category: tuple
    heading: str
    blocks: dict
    label_change: tuple[str, str] | None = None


def change_groups(items):
    groups = {}
    for item in items:
        groups.setdefault(item.category, []).append(item)
    return list(groups.values())


def shared_blocks(items):
    """Share whole labeled blocks, never isolated lines whose context could be lost."""
    return {
        key: value
        for key, value in items[0].blocks.items()
        if all(item.blocks.get(key) == value for item in items[1:])
    }


def group_view(items, *, heading=None):
    common = shared_blocks(items) if len(items) > 1 else {}
    rows = []
    for item in items:
        details = [value for key, value in item.blocks.items() if key not in common]
        text = item.identity
        for detail in details:
            text += "\n" + "\n".join("\t" + line for line in detail.splitlines())
        rows.append((item.number, text))
    count = len({item.contact for item in items})
    title = f"{heading or items[0].heading}: {len(items)} {'entry' if len(items) == 1 else 'entries'} across {count} {'contact' if count == 1 else 'contacts'}"
    return title, rows, RepeatedNote("\n".join(common.values()))


def show_change_group(items, *, heading=None):
    title, rows, note = group_view(items, heading=heading)
    emit(title)
    if note:
        emit(note + "\n", primary=False)
    views = ACTIVE_LISTS.get()
    if views is not None:
        views.render(title, rows, note, ("entry", "entries"))
    else:
        for line in numbered_lines(rows):
            emit(line, primary=False)


def show_changes(title, items):
    groups = change_groups(items)
    data = [group_view(group) for group in groups]
    views = ACTIVE_LISTS.get()
    long = (
        len(items) > COMPACT_AFTER
        or sum(
            len(heading.splitlines()) + len(note.splitlines()) + len(numbered_lines(rows)) + 1
            for heading, rows, note in data
        )
        > COMPACT_LINES
    )
    with preview_block():
        emit(title)
        if views is not None and views.enabled and long:
            # One viewer contains every group, including short groups hidden by the summary.
            views.render("", [], None)
            views.views = data
            views.full_shown = False
            for heading, rows, note in data[:2]:
                emit("\n" + heading, primary=False)
                if note:
                    emit(note + "\n", primary=False)
                for line in numbered_lines(rows[:2]):
                    emit(line, primary=False)
                if len(rows) > 2:
                    emit(f"  … {len(rows) - 2} more entries", primary=False)
            if len(data) > 2:
                hidden = len(data) - 2
                emit(
                    f"  … {hidden} more change {'group' if hidden == 1 else 'groups'}",
                    primary=False,
                )
        else:
            for group in groups:
                emit("", primary=False)
                show_change_group(group)


def decision_labels(items):
    """Name the actual label change when every affected entry has that same change."""
    changes = [item.label_change for item in items]
    if all(change is not None for change in changes):
        if all(change == changes[0] for change in changes):
            old, new = changes[0]
            return f"Keep the {old!r} label", f"Change label from {old!r} to {new!r}"
        return "Keep saved labels", "Use the incoming labels shown above"
    return "Keep saved values", "Use incoming values"


def review_change_group(items, *, both, apply=False, reuse_preview=False):
    """Return explicit decisions by original number; omitted items need individual review."""
    from .merge_conflicts import MergeCancelled
    from .selection import parse_selection
    from .timing import read_input

    decisions = {}
    remaining = list(items)
    subset = None
    redraw = not reuse_preview
    if reuse_preview:
        emit("\nChanges are not saved during review.", primary=False)
    while len(remaining) > 1:
        current = subset if subset is not None else remaining
        if redraw:
            emit("", primary=False)
            show_change_group(
                current,
                heading=("Reviewing selected " if subset else "Review ")
                + current[0].heading.lower(),
            )
            emit(
                "Changes are not saved during review."
                if not apply
                else "With --apply, changes are saved after review without final confirmation.",
                primary=False,
            )
            redraw = False
        scope = "selected entries" if subset else "all listed entries"
        emit("", primary=False)
        keep, replace = decision_labels(current)
        options = f"  k   {keep} for {scope}\n  r   {replace} for {scope}"
        if both:
            options += f"\n  b   Keep both as separate entries for {scope}"
        if subset:
            options += "\n  n   Return to group"
        else:
            example = ",".join(str(item.number) for item in remaining[:2])
            options += (
                f"\n  {example}   Select entries by number or range\n  i   Review individually"
            )
        emit(options + "\n  q   Cancel command", primary=False, menu=True)
        emit(
            "Choose an option (Enter = return to group): "
            if subset
            else "Choose an option (Enter = review individually): ",
            end="",
            primary=False,
        )
        try:
            answer = read_input().strip().casefold()
        except EOFError:
            raise MergeCancelled from None
        if answer == "q":
            raise MergeCancelled
        if subset and answer in {"", "n"}:
            subset, redraw = None, True
            continue
        if subset is None and answer in {"", "i"}:
            break
        if answer in {"k", "r"} or (answer == "b" and both):
            decisions.update((item.number, answer) for item in current)
            remaining = [item for item in remaining if item.number not in decisions]
            emit("", primary=False)
            action = {
                "k": keep[0].lower() + keep[1:],
                "r": replace[0].lower() + replace[1:],
                "b": "keep both entries",
            }[answer]
            emit(
                f"Selected: keep saved entries and add {len(current)} incoming "
                f"{'entry' if len(current) == 1 else 'entries'}."
                if answer == "b"
                else f"Selected: {action} for {len(current)} {'entry' if len(current) == 1 else 'entries'}."
            )
            subset, redraw = None, True
            continue
        if subset is not None:
            emit("Choose k, r, b, n, or q." if both else "Choose k, r, n, or q.")
            continue
        try:
            numbers = parse_selection(answer, [item.number for item in remaining])
        except ValueError as exc:
            emit(str(exc))
            continue
        subset = [item for item in remaining if item.number in numbers]
        redraw = True
    if len(remaining) == 1:
        emit("One entry remains; continuing with individual review.")
    return decisions

"""Shared local wall-clock timestamps for operational output, not help or data."""

import sys
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime

ACTIVE_PREVIEW = ContextVar("preview_block", default=None)


@contextmanager
def preview_block():
    """Stamp only the first primary message; nested renderers share the block."""
    existing = ACTIVE_PREVIEW.get()
    token = ACTIVE_PREVIEW.set(existing if existing is not None else [False])
    try:
        yield
    finally:
        ACTIVE_PREVIEW.reset(token)


ACTIVE_OUTPUT = ContextVar("operational_output", default=None)
ACTIVE_PROGRESS = ContextVar("active_progress", default=None)


def local_now():
    return datetime.now().astimezone()


class OperationalOutput:
    def __init__(self, clock=None):
        self.clock = clock or local_now
        self.start_date = None
        self.last_stream = None

    def __enter__(self):
        self.token = ACTIVE_OUTPUT.set(self)
        return self

    def __exit__(self, *exc):
        try:
            if self.start_date is not None:
                date = self.clock().strftime("%Y-%m-%d")
                if date != self.start_date:
                    print(f"[{date}]", file=self.last_stream, flush=True)
        finally:
            ACTIVE_OUTPUT.reset(self.token)

    def stamp(self, text, stream):
        now = self.clock()
        if self.start_date is None:
            self.start_date = now.strftime("%Y-%m-%d")
            print(f"[{self.start_date}]", file=stream, flush=True)
        self.last_stream = stream
        return f"[{now:%H:%M:%S}] {text}"


def stamp(text, stream):
    output = ACTIVE_OUTPUT.get()
    return output.stamp(text, stream) if output is not None else text


def emit(text, *, file=None, end="\n", flush=True, primary=True, menu=False):
    stream = sys.stdout if file is None else file
    progress = ACTIVE_PROGRESS.get()
    if progress is not None:
        progress.pause()
    output = ACTIVE_OUTPUT.get()
    if output is not None:
        output.last_stream = stream
    block = ACTIVE_PREVIEW.get()
    if primary and text.strip() and block is not None:
        primary = not block[0]
        block[0] = True
    if primary:
        lines = text.split("\n")
        for index, line in enumerate(lines):
            if line:
                lines[index] = stamp(line, stream)
                break
        text = "\n".join(lines)
    from .list_view import ACTIVE_LISTS

    views = ACTIVE_LISTS.get()
    if views is not None:
        if menu:
            views.pending_menu.append((text, stream, end))
        views.remember_prompt(text, stream, end, False)
    print(text, file=stream, end=end, flush=flush)


def email_rows(entries):
    """Format locally numbered email rows with first-occurrence references."""
    rows, first_rows = [], {}
    for number, entry in enumerate(entries, 1):
        address = entry["value"]
        label = f" — {entry['type']}" if entry.get("type") else ""
        first = first_rows.setdefault(address.strip().casefold(), number)
        duplicate = f" [duplicate of #{first}]" if first != number else ""
        rows.append((number, f"{address}{label}{duplicate}"))
    return rows


def emit_list(
    heading,
    rows,
    *,
    unit=("entry", "entries"),
    suffix="",
    primary=True,
    note=None,
    total=None,
    separator=": ",
    compact=True,
    numbered=True,
    summary_rows=None,
    auto_compact=True,
    show_count=True,
):
    """Render an optional total followed by aligned, numbered rows; preserve supplied numbers."""
    rows = [(number if numbered else None, text) for number, text in rows]
    count = len(rows) if total is None else total
    title = f"{heading}{separator}{count} {unit[count != 1]}{suffix}" if show_count else heading
    emit(title, primary=primary)
    if note:
        emit(note + "\n", primary=False)
    from .list_view import ACTIVE_LISTS, numbered_lines

    views = ACTIVE_LISTS.get()
    # Initial block spacing is not part of the title reused by full/page views.
    title = title.lstrip("\n")
    if views is not None and compact:
        views.render(title, rows, note, unit, summary_rows=summary_rows, auto_compact=auto_compact)
    else:
        for line in numbered_lines(rows):
            emit(line, primary=False)


def emit_grouped_list(title, groups):
    """Keep each contact together while numbering only its selectable entry rows."""
    from .list_view import ACTIVE_LISTS, COMPACT_AFTER, COMPACT_LINES, numbered_lines

    groups = [(heading, list(rows)) for heading, rows in groups]
    width = max((len(str(n)) for _, rows in groups for n, _ in rows if n is not None), default=1)

    def group_row(heading, rows, limit=None):
        visible = rows if limit is None else rows[:limit]
        lines = [heading]
        for number, text in visible:
            # Indent multiline entry details consistently under their first line.
            first, *rest = text.split("\n")
            aligned = first + "".join(
                "\n" + " " * (width + 4 if number is not None else 4) + line for line in rest
            )
            lines.extend(numbered_lines([(number, aligned)], width=width))
        if limit is not None and len(rows) > limit:
            lines.append(f"  … {len(rows) - limit} more entries")
        return ("", "\n".join(lines))

    rows = [group_row(heading, items) for heading, items in groups]
    long = (
        sum(len(items) for _, items in groups) > COMPACT_AFTER
        or len(numbered_lines(rows)) > COMPACT_LINES
    )
    summary = [group_row(heading, items, 2) for heading, items in groups] if long else None
    emit(title)
    views = ACTIVE_LISTS.get()
    if views is not None:
        views.render(title, rows, None, ("contact", "contacts"), summary_rows=summary)
    else:
        for line in numbered_lines(rows):
            emit(line, primary=False)

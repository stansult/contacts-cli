"""Command-scoped compact lists and built-in viewing, with no selection or writes."""

import shutil
import sys
import textwrap
from contextvars import ContextVar

ACTIVE_LISTS = ContextVar("list_views", default=None)
COMPACT_AFTER = 10
PREVIEW_ITEMS = 2
COMPACT_LINES = 20


class GroupHeading(str):
    """A row introducing a candidate group; keep its context on paginated rows."""


class RepeatedNote(str):
    """Shared change context that must accompany each page of its entries."""


class DetailRow(str):
    """A contact heading and indivisible field entries, retaining plain-text rendering."""

    def __new__(cls, heading, sections):
        obj = super().__new__(cls, "\n".join([heading, *sections]))
        obj.sections = tuple(sections)
        return obj


def detail_pages(number, row, number_width, width, height, prefix):
    """Keep fields whole where possible, repeating context only when it leaves room."""
    heading = numbered_lines([(number, row.split("\n", 1)[0])], width=number_width)[0]
    identity = wrap_lines([heading], width)
    continued = wrap_lines([heading + " (continued)"], width)
    if len(continued) + 1 >= height:
        # Tiny screens cannot fit useful repeated context; never lose original content.
        lines = prefix + wrap_lines(numbered_lines([(number, row)], width=number_width), width)
        return [lines[i : i + height] for i in range(0, len(lines), height)]
    pages = []
    current = prefix + identity
    for section in row.sections:
        raw = numbered_lines([(number, "heading\n" + section)], width=number_width)[1:]
        block = wrap_lines(raw, width)
        if len(current) + len(block) > height and len(block) <= height - len(continued):
            if len(current) > len(prefix) + len(identity) or pages:
                pages.append(current)
                current = continued.copy()
        while block:
            room = height - len(current)
            if room <= 0:
                pages.append(current)
                current = continued.copy()
                room = height - len(current)
            current.extend(block[:room])
            block = block[room:]
            if block:
                pages.append(current)
                label = section.lstrip().split(":", 1)[0]
                field_context = wrap_lines(
                    [" " * (number_width + 4) + label + " (continued):"], width
                )
                current = continued.copy()
                if len(current) + len(field_context) < height:
                    current.extend(field_context)
    if current:
        pages.append(current)
    return pages


def numbered_lines(rows, *, width=None):
    if width is None:
        width = max((len(str(number)) for number, _ in rows), default=1)
    lines = []
    for number, text in rows:
        first, *details = text.split("\n")
        if number == "" and lines:
            lines.append("")
        # An empty number denotes a plain group heading; None remains an unnumbered item.
        lines.append(
            first
            if number == ""
            else f"  {number:>{width}}. {first}"
            if number is not None
            else f"  - {first}"
        )
        indent = width + 4 if number is not None else 4
        for line in details:
            # A leading tab marks a plain detail aligned to the name, not a literal tab stop.
            if line.startswith("\t"):
                lines.append(" " * indent + line[1:])
            elif line.startswith("- "):
                lines.append(" " * indent + line)
            else:
                lines.append(line)
    return lines


def wrap_lines(lines, width):
    return [
        part
        for line in lines
        for part in (
            textwrap.wrap(line, width=width, replace_whitespace=False, drop_whitespace=False)
            or [""]
        )
    ]


def list_pages(views, width, height, *, context=None, separate_context=False):
    """Pack complete entries; repeat identity when an oversized entry must span pages."""
    if context:
        first = wrap_lines(context.splitlines(), width)
        heading, *details = context.splitlines()
        continued = wrap_lines([heading + " (continued)", *details], width)
        if separate_context:
            first.append("")
            continued.append("")
        reserve = max(len(first), len(continued))
        if reserve < height:
            pages = list_pages(views, width, height - reserve)
            return [(first if i == 0 else continued) + page for i, page in enumerate(pages)]
        # A context taller than the page must still be printed, even when it cannot repeat.
        views = [(context, [], None), *views]
    pages, current = [], []

    def flush():
        nonlocal current
        if current:
            pages.append(current)
            current = []

    for title, rows, note in views:
        if any(isinstance(text, GroupHeading) for _, text in rows):
            flush()
            groups = []
            group_title, group_rows = title, []
            for number, text in rows:
                if isinstance(text, GroupHeading):
                    if group_rows:
                        groups.append((group_title, group_rows, RepeatedNote("")))
                    group_title, group_rows = str(text), []
                else:
                    group_rows.append((number, text))
            if group_rows:
                groups.append((group_title, group_rows, RepeatedNote("")))
            pages.extend(list_pages(groups, width, height))
            continue
        if isinstance(note, RepeatedNote):
            # Render each group independently to preserve its repeated context and entry
            # boundaries, then fit complete group pages beside preceding small groups.
            group_pages = list_pages(
                [("", rows, None)],
                width,
                height,
                context=title + ("\n" + note if note else ""),
                separate_context=True,
            )
            for page in group_pages:
                if current and len(current) + 1 + len(page) > height:
                    flush()
                if current:
                    current.append("")
                current.extend(page)
            continue
        # Ordinary lists retain their existing layout; only shared groups pack together.
        flush()
        header = wrap_lines(
            (title.splitlines() if title else []) + (note.splitlines() if note else []), width
        )
        for line in header:
            if len(current) == height:
                flush()
            current.append(line)
        number_width = max((len(str(n)) for n, _ in rows), default=1)
        for number, text in rows:
            raw = numbered_lines([(number, text)], width=number_width)
            block = wrap_lines(raw, width)
            if isinstance(text, DetailRow) and len(current) + len(block) > height:
                if current != header:
                    flush()
                prefix, current = current, []
                rendered = detail_pages(number, text, number_width, width, height, prefix)
                pages.extend(rendered[:-1])
                current = rendered[-1]
                continue
            if len(block) <= height:
                if len(current) + len(block) > height:
                    flush()
                if number == "" and current and len(current) + len(block) < height:
                    current.append("")
                current.extend(block)
                continue
            flush()
            continuation = wrap_lines([raw[0] + " (continued)"], width)
            # On extremely small terminals a header alone may fill a page. Preserve every
            # content line rather than repeating a header with no space to advance.
            if len(continuation) >= height:
                pages.extend(block[i : i + height] for i in range(0, len(block), height))
                continue
            pages.append(block[:height])
            remaining = block[height:]
            while remaining:
                room = height - len(continuation)
                current = continuation + remaining[:room]
                remaining = remaining[room:]
                if remaining:
                    flush()
        flush()
    flush()
    return pages


class ListViews:
    def __init__(self):
        self.enabled = all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr))
        self.views = []
        self.after_answer = False
        self.prompt = None
        self.pending_menu = []
        self.decision_menu = []
        self.viewing = False
        self.menu_shown = False
        self.closing = False
        self.page_context = None
        self.close_after_full = False
        self.full_shown = False

    def __enter__(self):
        self.token = ACTIVE_LISTS.set(self)
        return self

    def __exit__(self, *exc):
        ACTIVE_LISTS.reset(self.token)

    def remember_prompt(self, text, stream, end, primary):
        if not self.viewing and end == "" and text:
            if self.pending_menu:
                self.decision_menu = self.pending_menu
                self.pending_menu = []
            elif self.prompt is None or self.prompt[0] != text:
                self.decision_menu = []
            self.prompt = (text, stream, primary)
            if self.enabled and self.views and not self.menu_shown:
                from .output import emit

                self.menu_shown = True
                noun = "list" if len(self.views) == 1 else "lists"
                if not self.full_shown:
                    emit(f"\n  v   View full {noun}", file=stream, primary=False)
                if len(self.pages()) > 1:
                    emit("  p   View pages", file=stream, primary=False)
                if self.closing:
                    emit("  q   Close", file=stream, primary=False)

    def pages(self):
        """Use the same current terminal geometry for menu availability and paging."""
        size = shutil.get_terminal_size(fallback=(80, 24))
        width = max(20, size.columns - 1)
        # Reserve space for the page heading, blank lines, and navigation prompt.
        height = max(1, size.lines - 5)
        return list_pages(self.views, width, height, context=self.page_context)

    def render(
        self, title, rows, note, unit=("item", "items"), *, summary_rows=None, auto_compact=True
    ):
        from .output import emit

        if self.after_answer:
            self.views.clear()
            self.full_shown = False
            self.decision_menu = []
            self.pending_menu = []
            self.after_answer = False
            self.menu_shown = False
        if self.enabled and summary_rows is not None:
            view = (title, rows, note)
            if view not in self.views:
                self.views.append(view)
                self.full_shown = False
            rows = list(summary_rows)
        lines = numbered_lines(rows)
        # Multiline entries can overflow a screen even with ten or fewer items.
        compact = (
            auto_compact
            and self.enabled
            and (len(rows) > COMPACT_AFTER or len(lines) > COMPACT_LINES)
        )
        if not compact:
            for line in lines:
                emit(line, primary=False)
            return
        view = (title, rows, note)
        if summary_rows is None and view not in self.views:
            self.views.append(view)
            self.full_shown = False
        preview_rows = rows[:PREVIEW_ITEMS]
        preview_width = max((len(str(n)) for n, _ in preview_rows), default=1)
        for number, text in preview_rows:
            preview = numbered_lines([(number, text)], width=preview_width)
            for line in preview[:8]:
                emit(line, primary=False)
            if len(preview) > 8:
                emit("     … more details", primary=False)
        remaining = max(0, len(rows) - PREVIEW_ITEMS)
        if remaining:
            emit(f"  … {remaining} more {unit[remaining != 1]}", primary=False)

    def restore_selection(self, heading, rows, unit):
        """Restore the complete choices after a subset confirmation returns to selection."""
        from .output import emit_list

        if (
            self.enabled
            and (len(rows) > COMPACT_AFTER or len(numbered_lines(rows)) > COMPACT_LINES)
            and (self.after_answer or not any(v[1] == rows for v in self.views))
        ):
            emit_list(heading, rows, unit=unit)

    def view(self, paged):
        from .output import emit
        from .timing import terminal_input

        self.viewing = True
        try:
            lines = []
            for title, rows, note in self.views:
                if lines:
                    lines.append("")
                lines.append(title)
                if note:
                    lines.extend(note.splitlines())
                if isinstance(note, RepeatedNote):
                    lines.append("")
                lines.extend(numbered_lines(rows))
            if not paged:
                emit("\n" + "\n".join(lines), primary=False)
                self.full_shown = True
                return
            pages = self.pages()
            page = 0
            shown_page = None
            while pages:
                if page != shown_page:
                    emit(f"\nPage {page + 1} of {len(pages)}", primary=False)
                    emit("\n".join(pages[page]), primary=False)
                    shown_page = page
                first = page == 0
                last = page + 1 == len(pages)
                options = []
                if not last:
                    options.append("Enter/n: next page")
                if not first:
                    options.append("b: previous page")
                options.append("Enter/q: return" if last else "q: return")
                emit("; ".join(options) + ": ", end="", primary=False)
                try:
                    answer = terminal_input().strip().casefold()
                except EOFError:
                    return
                if answer == "q" or (last and answer == ""):
                    return
                if answer == "b":
                    if first:
                        emit("\nAlready on the first page.", primary=False)
                    else:
                        page -= 1
                elif answer in {"", "n"}:
                    if last:
                        emit(
                            "\nAlready on the last page. Press Enter or q to return.", primary=False
                        )
                    else:
                        page += 1
                else:
                    choices = (["n"] if not last else []) + (["b"] if not first else []) + ["q"]
                    emit("\nChoose " + ", ".join(choices) + ", or press Enter.", primary=False)
        finally:
            self.viewing = False

    def read(self):
        from .output import emit
        from .timing import terminal_input

        while True:
            try:
                answer = terminal_input()
            except (EOFError, KeyboardInterrupt):
                self.after_answer = True
                raise
            if self.enabled and self.views and answer.strip().casefold() in {"v", "p"}:
                paged = answer.strip().casefold() == "p"
                if not paged and self.full_shown:
                    emit("\nFull list already shown above.", primary=False)
                elif paged and len(self.pages()) <= 1:
                    emit(
                        (
                            "\nFull list already shown above."
                            if self.full_shown
                            else "\nThis list fits on one page. Use v to view the full list."
                        ),
                        primary=False,
                    )
                else:
                    self.view(paged)
                if self.close_after_full and not paged:
                    self.after_answer = True
                    return "q"
                if self.prompt is not None:
                    text, stream, primary = self.prompt
                    self.menu_shown = False
                    if self.decision_menu:
                        emit("", primary=False)
                    for menu_text, menu_stream, menu_end in self.decision_menu:
                        emit(menu_text, file=menu_stream, end=menu_end, primary=False)
                    emit(text, file=stream, end="", primary=primary)
                continue
            self.after_answer = True
            return answer

    def finish(self, *, close_after_full=False):
        """Offer browsing only for fresh results with no subsequent decision prompt."""
        from .output import emit
        from .timing import read_input

        if self.enabled and self.views and not self.after_answer:
            self.closing = True
            self.close_after_full = close_after_full
            self.menu_shown = False
            emit(
                "Choose an option (Enter = close): ",
                end="",
                primary=False,
            )
            try:
                while read_input().strip().casefold() not in {"", "q"}:
                    options = "v, p" if len(self.pages()) > 1 else "v"
                    emit(f"Choose {options}, or Enter/q to close: ", end="", primary=False)
            except (EOFError, KeyboardInterrupt):
                pass
            emit("", primary=False)

"""Command-scoped compact lists and built-in viewing, with no selection or writes."""

import shutil
import sys
import textwrap
from contextvars import ContextVar

ACTIVE_LISTS = ContextVar("list_views", default=None)
COMPACT_AFTER = 10
PREVIEW_ITEMS = 2
PAGE_LINES = 20


def numbered_lines(rows):
    width = max((len(str(number)) for number, _ in rows), default=1)
    return [line for number, text in rows for line in f"  {number:>{width}}. {text}".splitlines()]


class ListViews:
    def __init__(self):
        self.enabled = all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr))
        self.views = []
        self.after_answer = False
        self.prompt = None
        self.viewing = False

    def __enter__(self):
        self.token = ACTIVE_LISTS.set(self)
        return self

    def __exit__(self, *exc):
        ACTIVE_LISTS.reset(self.token)

    def remember_prompt(self, text, stream, end, primary):
        if not self.viewing and end == "" and text:
            self.prompt = (text, stream, primary)

    def render(self, title, rows, note):
        from .output import emit

        if self.after_answer:
            self.views.clear()
            self.after_answer = False
        lines = numbered_lines(rows)
        # Multiline entries can overflow a screen even with ten or fewer items.
        compact = self.enabled and (len(rows) > COMPACT_AFTER or len(lines) > PAGE_LINES)
        if not compact:
            for line in lines:
                emit(line, primary=False)
            return
        view = (title, rows, note)
        if view not in self.views:
            self.views.append(view)
        for line in numbered_lines(
            [(n, (text.splitlines() or [""])[0]) for n, text in rows[:PREVIEW_ITEMS]]
        ):
            emit(line, primary=False)
        remaining = max(0, len(rows) - PREVIEW_ITEMS)
        details = any("\n" in text for _, text in rows)
        summary = f"  … {remaining} more items" if remaining else "  … additional details hidden"
        if remaining and details:
            summary += "; entry details hidden"
        emit(summary, primary=False)
        emit("  v   View full lists    p   View pages (at the next prompt)", primary=False)

    def restore_selection(self, heading, rows, unit):
        """Restore the complete choices after a subset confirmation returns to selection."""
        from .output import emit_list

        if self.enabled and len(rows) > COMPACT_AFTER and not any(v[1] == rows for v in self.views):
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
                lines.extend(numbered_lines(rows))
            if not paged:
                emit("\n" + "\n".join(lines), primary=False)
                return
            size = shutil.get_terminal_size(fallback=(80, 24))
            width = max(20, size.columns - 1)
            height = max(1, min(PAGE_LINES, size.lines - 5))
            wrapped = [
                piece
                for line in lines
                for piece in (
                    textwrap.wrap(
                        line, width=width, replace_whitespace=False, drop_whitespace=False
                    )
                    or [""]
                )
            ]
            pages = [wrapped[i : i + height] for i in range(0, len(wrapped), height)]
            page = 0
            while pages:
                emit(f"\nPage {page + 1} of {len(pages)}", primary=False)
                emit("\n".join(pages[page]), primary=False)
                emit("Enter/n: next page; b: previous page; q: return: ", end="", primary=False)
                try:
                    answer = terminal_input().strip().casefold()
                except EOFError:
                    return
                emit("", primary=False)
                if answer == "q":
                    return
                if answer == "b":
                    page = max(0, page - 1)
                elif answer in {"", "n"}:
                    if page + 1 == len(pages):
                        return
                    page += 1
                else:
                    emit("Choose n, b, or q.", primary=False)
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
                self.view(answer.strip().casefold() == "p")
                if self.prompt is not None:
                    text, stream, primary = self.prompt
                    emit(text, file=stream, end="", primary=primary)
                continue
            self.after_answer = True
            return answer

    def finish(self):
        """Offer browsing only for fresh results with no subsequent decision prompt."""
        from .output import emit
        from .timing import read_input

        if self.enabled and self.views and not self.after_answer:
            emit(
                "\nView results: v = full lists; p = pages; Enter/q = close: ",
                end="",
                primary=False,
            )
            try:
                while read_input().strip().casefold() not in {"", "q"}:
                    emit("Choose v, p, or Enter/q to close: ", end="", primary=False)
            except (EOFError, KeyboardInterrupt):
                pass
            emit("", primary=False)

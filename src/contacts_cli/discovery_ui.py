"""Discovery-only presentation for collect-contact.

This module cannot save contacts. Offline transcript tests exercise it with injected
sources; the command supplies the verified metadata source.
"""

import shlex
import shutil
import sys
import textwrap
from dataclasses import replace

from .duration import format_duration
from .errors import SyncError
from .list_view import ACTIVE_LISTS, DetailRow, ListViews, RepeatedNote
from .output import emit, emit_list
from .participant_discovery import discover
from .progress import DURATION_AFTER, StageProgress
from .timing import read_input


def _choice(options, prompt, default, *, trailing_blank=True):
    while True:
        emit("")
        for key, text in options.items():
            emit(f"  {key}   {text}", primary=False, menu=True)
        emit(prompt, end="", file=sys.stderr, flush=True, primary=False, menu=True)
        try:
            answer = read_input().strip().casefold() or default
        except EOFError:
            return "q"
        if answer in options:
            if trailing_blank:
                emit("")
            return answer
        emit("Choose " + ", ".join(options) + ".")


def resume_command(session, invocation=None):
    if invocation is None:
        from .collect_contact import command_invocation

        invocation = command_invocation()
    return shlex.join(
        [
            *invocation,
            "collect-contact",
            "--resume",
            session.scan_id,
            "--scan-store",
            str(session.store.path.resolve()),
        ]
    )


def inspected_messages(state):
    messages = "message" if state["inspected"] == 1 else "messages"
    return f"{state['inspected']} {messages} inspected"


def discovery_counts(state):
    candidates = "candidate" if state["candidates"] == 1 else "candidates"
    return f"{inspected_messages(state)}; {state['candidates']} unique {candidates}"


def review_discovery(session, source, *, allow_large=False, interactive=None, invocation=None):
    if interactive is None:
        interactive = all(x.isatty() for x in (sys.stdin, sys.stdout, sys.stderr))
    showing_saved = session.snapshot()["complete"]
    with StageProgress() as progress:

        def event(kind, state):
            if kind in {"progress", "counting"}:
                label = (
                    "Listing matching message IDs"
                    if kind == "counting"
                    else "Discovering participants"
                )
                if progress.label != label:
                    progress.start(label)
                progress.update(
                    f"{state['listed']} unique message IDs listed"
                    if kind == "counting"
                    else discovery_counts(state)
                )
                return
            elapsed = max(0, progress.clock() - progress.started) if progress.label else 0
            duration = f" (took {format_duration(elapsed)})" if elapsed >= DURATION_AFTER else ""
            progress.clear(complete=True)
            if kind == "saved":
                emit("This scan is complete. Showing saved results; no messages reread.")
            elif kind == "start":
                emit("Starting participant discovery.")
            elif kind == "resume":
                emit(f"Resuming saved discovery: {discovery_counts(state)}.")
                emit(
                    "Previously inspected messages are not refreshed; the mailbox may have changed.",
                    primary=False,
                )
                if not state["enumerated"]:
                    emit("Remaining message count is unknown.", primary=False)
            elif kind == "workload":
                count = state["listed"]
                if state["enumerated"]:
                    emit(f"Matching messages listed: {count}{duration}.")
                else:
                    emit(
                        f"At least {count} matching messages listed; total is not yet known{duration}."
                    )
            elif kind == "restart_listing":
                emit(
                    f"Gmail pagination expired; restarting the list and skipping inspected messages{duration}."
                )
            elif kind == "interrupted":
                emit(f"Discovery paused: {discovery_counts(state)}{duration}. Progress is saved.")
            elif kind == "continuing":
                emit("Continuing discovery.")
            elif kind == "complete":
                heading = "Saved results" if showing_saved else "Discovery finished"
                emit(f"{heading}: {inspected_messages(state)}{duration}.")
                if state["gaps"]:
                    emit(
                        f"Discovery has gaps in {state['gaps']} {'message' if state['gaps'] == 1 else 'messages'}; results are incomplete.",
                        primary=False,
                    )
            elif kind in {"partial", "paused"}:
                emit(
                    "Reviewing incomplete discovery results."
                    if kind == "partial"
                    else "Discovery stopped; no contacts saved."
                )
                if kind == "paused":
                    emit(f"Resume: {resume_command(session, invocation)}", primary=False)

        def confirm_large(count):
            if not interactive:
                emit(
                    "Large or undetermined scan needs explicit --allow-large-scan; progress retained."
                )
                return False
            emit("Reading these messages may take a while; a narrower search can help.")
            return (
                _choice(
                    {"y": "Continue scanning", "q": "Stop and resume later"},
                    "Choose an option (Enter = stop): ",
                    "q",
                )
                == "y"
            )

        def pause():
            if not interactive:
                return "exit"
            key = _choice(
                {
                    "c": "Continue scanning",
                    "r": "Review incomplete results",
                    "q": "Exit and resume later",
                },
                "Choose an option (Enter = exit): ",
                "q",
            )
            return {"c": "continue", "r": "review", "q": "exit"}[key]

        try:
            result = discover(
                session,
                source,
                event=event,
                pause=pause,
                confirm_large=confirm_large,
                allow_large=allow_large,
            )
        except (SyncError, KeyboardInterrupt):
            progress.clear(complete=True)
            emit(
                f"Saved scan: {session.scan_id}. Resume with {resume_command(session, invocation)}"
            )
            raise
        if not interactive and result.reason == "paused" and result.exit_code == 0:
            result = replace(result, exit_code=1)
        return result


def show_discovered_candidates(result):
    """Bound terminal previews; redirected output preserves all observed names."""
    rows = []
    terminal = all(x.isatty() for x in (sys.stdin, sys.stdout, sys.stderr))
    width = max(12, min(100, shutil.get_terminal_size().columns - 24))
    for item in result.candidates:
        names = item["names"]
        title = f"{names[0]} — {item['email']}" if len(names) == 1 else item["email"]
        if len(names) > 1:
            shown = names[:2] if terminal else names
            details = ["\tObserved names:"] + [
                "\t  "
                + (textwrap.shorten(name, width=width, placeholder="…") if terminal else name)
                for name in shown
            ]
            if terminal and len(names) > 2:
                remaining = len(names) - 2
                details.append(f"\t  … {remaining} more {'name' if remaining == 1 else 'names'}")
            title = DetailRow(title, details)
        rows.append((item["number"], title))
    emit("")
    title = (
        "Discovered participants"
        if result.snapshot["clean"]
        else "Participants from incomplete discovery"
    )
    emit_list(title, rows, unit=("candidate", "candidates"))


def review_observed_names(result):
    """Read-only detail navigation; never changes candidate identity or scan state."""
    views = ACTIVE_LISTS.get()
    if views is None or not views.enabled:
        return
    candidates = {str(item["number"]): item for item in result.candidates if len(item["names"]) > 1}
    if not candidates:
        return
    views.close_after_full = True
    while True:
        emit("")
        emit("  n NUMBER   View all observed names for one candidate", primary=False, menu=True)
        emit("  q          Close", primary=False, menu=True)
        emit("Choose an option (Enter = close): ", end="", primary=False)
        try:
            answer = read_input().strip().casefold()
        except (EOFError, KeyboardInterrupt):
            return
        if answer in {"", "q"}:
            return
        parts = answer.split()
        if len(parts) != 2 or parts[0] != "n" or parts[1] not in candidates:
            emit("Use n followed by a candidate number with observed names, or q to close.")
            continue
        item = candidates[parts[1]]
        # Pre-wrap names with hanging indentation, so continuation lines stay aligned.
        width = max(20, shutil.get_terminal_size().columns - 1)
        indent = len(str(len(item["names"]))) + 4
        rows = []
        for number, name in enumerate(item["names"], 1):
            lines = textwrap.wrap(name, width=max(1, width - indent)) or [""]
            rows.append((number, lines[0] + "".join("\n\t" + line for line in lines[1:])))
        with ListViews() as details:
            details.views = [("Observed names", rows, RepeatedNote(item["email"]))]
            details.view(paged=True)
        # Keep the candidate list available after returning from a separate detail view.
        views.after_answer = False
        views.menu_shown = False

"""Discovery-only presentation for collect-contact.

This module cannot save contacts. Offline transcript tests exercise it with injected
sources; the command supplies the verified metadata source.
"""

import shlex
import sys
from dataclasses import replace

from .errors import SyncError
from .list_view import DetailRow
from .output import emit, emit_list
from .participant_discovery import discover
from .progress import StageProgress
from .timing import read_input


def _choice(options, prompt, default):
    while True:
        emit("")
        for key, text in options.items():
            emit(f"  {key}   {text}", primary=False, menu=True)
        emit(prompt, end="", file=sys.stderr, flush=True, primary=False, menu=True)
        try:
            answer = read_input().strip().casefold() or default
        except EOFError:
            return "q"
        emit("")
        if answer in options:
            return answer
        emit("Choose " + ", ".join(options) + ".")


def resume_command(session):
    return f"contacts-cli collect-contact --resume {session.scan_id} --scan-store {shlex.quote(str(session.store.path.resolve()))}"


def review_discovery(session, source, *, allow_large=False, interactive=None):
    if interactive is None:
        interactive = all(x.isatty() for x in (sys.stdin, sys.stdout, sys.stderr))
    with StageProgress() as progress:

        def event(kind, state):
            if kind == "progress":
                if progress.label is None:
                    progress.start("Discovering participants")
                progress.update(
                    f"{state['inspected']} messages inspected; {state['candidates']} unique candidates"
                )
                return
            progress.clear(complete=True)
            if kind == "start":
                emit("Starting participant discovery.")
            elif kind == "resume":
                emit("Resuming discovery; already inspected messages will not be read again.")
                emit(
                    "Gmail and relative-date searches may have changed. Previously inspected messages are not refreshed.",
                    primary=False,
                )
            elif kind == "estimate":
                emit(
                    f"Estimated matching messages: about {state['estimate']} (not an exact count)."
                )
            elif kind == "restart_listing":
                emit(
                    "Gmail pagination expired; restarting the list and skipping inspected messages."
                )
            elif kind == "large_actual":
                emit(
                    "This scan exceeded 500 inspected messages despite the smaller or unavailable estimate."
                )
            elif kind == "interrupted":
                emit("Discovery paused; progress is saved.")
            elif kind == "continuing":
                emit("Continuing discovery.")
            elif kind == "complete":
                emit(
                    f"Discovery finished: {state['inspected']} messages inspected; {state['candidates']} unique candidates."
                )
                if state["gaps"]:
                    emit(
                        f"Discovery has gaps in {state['gaps']} {'message' if state['gaps'] == 1 else 'messages'}; results are incomplete.",
                        primary=False,
                    )
            elif kind == "partial":
                emit("Reviewing incomplete discovery results.")
            elif kind == "paused":
                emit("Discovery stopped; no contacts saved.")
                emit(f"Resume: {resume_command(session)}", primary=False)

        def confirm_large(estimate):
            if not interactive:
                emit("Large scan needs explicit --allow-large-scan; progress retained.")
                return False
            emit(
                f"Reading approximately {estimate} messages may take a while; a narrower query can help."
            )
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
            emit(f"Saved scan: {session.scan_id}. Resume with {resume_command(session)}")
            raise
        if not interactive and result.reason == "paused" and result.exit_code == 0:
            result = replace(result, exit_code=1)
        return result


def show_discovered_candidates(result):
    """Read-only preview; selecting/saving candidates belongs to the next implementation stage."""
    rows = []
    for item in result.candidates:
        names = item["names"]
        title = f"{names[0]} — {item['email']}" if len(names) == 1 else item["email"]
        if len(names) > 1:
            title = DetailRow(
                title + " — multiple names to review", ["\tNames: " + " / ".join(names)]
            )
        rows.append((item["number"], title))
    emit("")
    title = (
        "Discovered participants"
        if result.snapshot["clean"]
        else "Participants from incomplete discovery"
    )
    emit_list(title, rows, unit=("candidate", "candidates"))

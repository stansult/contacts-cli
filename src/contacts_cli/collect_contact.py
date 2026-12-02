"""Discovery-only collect-contact CLI and private local scan management."""

import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .discovery_store import DiscoveryStore
from .discovery_ui import (
    _choice,
    review_discovery,
    review_observed_names,
    show_discovered_candidates,
)
from .errors import SyncError
from .gmail_discovery import GmailParticipantSource
from .list_view import DetailRow, RepeatedNote
from .output import emit, emit_list, preview_block
from .participants import DiscoverySettings
from .progress import StageProgress


def repository_launcher():
    root = Path(__file__).resolve().parents[2]
    launcher = root / "contacts-cli"
    return launcher if launcher.is_file() and (root / "pyproject.toml").is_file() else None


def command_invocation():
    launcher = repository_launcher()
    if launcher is not None:
        return [str(launcher)]
    invoked = Path(sys.argv[0])
    if invoked.is_file():
        return [str(invoked.resolve())]
    return [shutil.which("contacts-cli") or "contacts-cli"]


def is_interactive():
    return all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def prepare(args, file_exclusions):
    management = args.list_scans or args.delete_scan is not None
    if (management or args.resume is not None) and (
        args.exclude or args.exclude_file or args.exclude_other
    ):
        raise SyncError(
            "Exclusions belong to a new scan; resume uses its saved search and exclusions."
        )
    if management and args.allow_large_scan:
        raise SyncError("--allow-large-scan is only for discovery or resuming discovery.")
    scan_id = args.resume or args.delete_scan
    if scan_id is not None and not re.fullmatch(r"[0-9a-f]{32}", scan_id):
        raise SyncError("Invalid scan ID; use an ID shown by --list-scans.")
    if management or args.resume is not None:
        return ()
    exclusions = tuple(sorted(set(args.exclude) | file_exclusions(args.exclude_file)))
    # Validate source and criteria before loading credentials. Real identity follows authorization.
    DiscoverySettings(
        "preflight@example.com",
        ("preflight@example.com",),
        query=args.search,
        label_id=args.label,
        label_name=args.label,
        exclusions=exclusions,
        exclude_other=args.exclude_other,
    )
    return exclusions


def scan_rows(store):
    rows = store.list_scans()
    rendered = []
    try:
        accounts = {
            DiscoverySettings.from_dict(json.loads(row["settings"])).account for row in rows
        }
    except (ValueError, TypeError, KeyError) as exc:
        raise SyncError("Invalid saved scan metadata; keep the store for diagnosis.") from exc
    for number, row in enumerate(rows, 1):
        try:
            settings = DiscoverySettings.from_dict(json.loads(row["settings"]))
            pending = row["listed"] - row["inspected"] - row["missing"]
            state = "complete" if row["enumerated"] and pending == 0 else "incomplete"
            if row["gaps"]:
                state += "; omissions recorded"
            updated = datetime.fromtimestamp(row["updated"]).astimezone().strftime("%Y-%m-%d %H:%M")
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise SyncError("Invalid saved scan metadata; keep the store for diagnosis.") from exc
        source = (
            f"Query: {settings.query}"
            if settings.query is not None
            else f"Gmail label: {settings.label_name or settings.label_id}"
        )
        rendered.append(
            (
                number,
                DetailRow(
                    f"{row['id']} — {state}",
                    [
                        *([f"\tAccount: {settings.account}"] if len(accounts) > 1 else []),
                        f"\t{source}",
                        f"\t{row['inspected']} messages inspected; {row['candidates']} candidates; updated {updated}",
                    ],
                ),
            )
        )
    return rows, rendered


def local_command(args, store):
    if args.list_scans:
        records, rows = scan_rows(store)
        if not rows:
            emit("No saved discovery scans. No Google access.")
        else:
            accounts = {
                DiscoverySettings.from_dict(json.loads(row["settings"])).account for row in records
            }
            note = RepeatedNote(f"Account: {next(iter(accounts))}") if len(accounts) == 1 else None
            emit_list("Saved discovery scans", rows, unit=("scan", "scans"), note=note)
        return 0
    rows, _ = scan_rows(store)
    record = next((row for row in rows if row["id"] == args.delete_scan), None)
    if record is None:
        raise SyncError("Scan not found; use --list-scans.")
    emit(f"Delete saved discovery scan {args.delete_scan}?")
    emit(
        "This deletes local discovery progress and candidates only. Google data is not affected.",
        primary=False,
    )
    if (
        not is_interactive()
        or _choice(
            {"y": "Delete this saved scan", "q": "Cancel"},
            "Choose an option (Enter = cancel): ",
            "q",
        )
        != "y"
    ):
        emit("Cancelled; saved scan kept.")
        return 0
    store.delete(args.delete_scan, confirmed=True)
    emit("Deleted saved scan. Google data was not changed.")
    return 0


def describe_settings(settings):
    with preview_block():
        emit(
            f"Gmail search: {settings.query}"
            if settings.query is not None
            else f"Gmail label: {settings.label_name or settings.label_id}"
        )
        emit(
            "Discovery reads From, To, and Cc, including Spam and Trash; own sending addresses are excluded.",
            primary=False,
        )
        if settings.exclusions:
            emit_list(
                "Excluded address patterns",
                [(i, value) for i, value in enumerate(settings.exclusions, 1)],
                numbered=False,
            )
        criteria = settings.criteria()
        if criteria:
            if criteria.addresses:
                emit("Allowed addresses: " + ", ".join(sorted(criteria.addresses)), primary=False)
            if criteria.domains:
                emit(
                    "Allowed domains (including subdomains): "
                    + ", ".join(sorted(criteria.domains)),
                    primary=False,
                )
            emit(
                "These criteria filter candidates from every header; messages are not pruned.",
                primary=False,
            )


def run_collect_contact(args, connect_account, file_exclusions):
    exclusions = prepare(args, file_exclusions)
    store = DiscoveryStore(args.scan_store)
    if args.list_scans or args.delete_scan is not None:
        return local_command(args, store)
    if args.resume is not None:
        # Reject missing/corrupt stores before account access; session validates identity under lock.
        if not any(row["id"] == args.resume for row in store.list_scans()):
            raise SyncError("Scan not found; use --list-scans or begin a new search.")
    api = connect_account(args.token, args.auth_timeout)
    if api is None:
        return 1
    try:
        with StageProgress() as progress:
            progress.start("Checking Gmail sending identities")
            source = GmailParticipantSource(api)
            scan_id = args.resume
            if scan_id is None:
                label_id = None
                if args.label is not None:
                    progress.start("Finding Gmail label")
                    label_id = source.resolve_label(args.label)
                settings = DiscoverySettings(
                    source.account,
                    source.own_addresses,
                    query=args.search,
                    label_id=label_id,
                    label_name=args.label,
                    exclusions=exclusions,
                    exclude_other=args.exclude_other,
                )
                scan_id = store.create(settings)
        with store.session(scan_id, source.account) as session:
            emit(f"Saved scan: {scan_id}")
            describe_settings(session.settings)
            emit("Discovery only: no contacts will be created or changed.", primary=False)
            invocation = command_invocation()
            if args.token is not None:
                invocation += ["--token", str(Path(args.token).resolve())]
            result = review_discovery(
                session, source, allow_large=args.allow_large_scan, invocation=invocation
            )
            if result.reason != "paused":
                with preview_block():
                    if result.warnings:
                        emit_list(
                            "Discovery omissions",
                            [
                                (i, f"Message {item['message']}: " + "; ".join(item["warnings"]))
                                for i, item in enumerate(result.warnings, 1)
                            ],
                            numbered=False,
                            unit=("message", "messages"),
                        )
                    show_discovered_candidates(result)
                emit("No contacts created or changed. Discovery is saved for later review.")
                review_observed_names(result)
            return result.exit_code or (1 if result.snapshot["gaps"] else 0)
    finally:
        api.close()

"""Participant discovery, automatic candidate review, and local scan management."""

import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .candidate_review_ui import review_candidates
from .contact_inputs import text_value
from .discovery_store import DiscoveryStore
from .discovery_ui import (
    _choice,
    review_discovery,
    show_discovered_candidates,
)
from .errors import SyncError
from .gmail_discovery import GmailParticipantSource
from .list_view import DetailRow, ListViews, RepeatedNote, list_pages, numbered_lines, wrap_lines
from .output import emit, emit_list, preview_block
from .participant_discovery import DiscoveryResult
from .participants import DiscoverySettings
from .progress import StageProgress
from .timing import read_input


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
    args.shared_data = None
    if management and (args.apply or args.contact_label):
        raise SyncError("Saving options require --search, --label, or --resume.")
    if args.contact_label and not is_interactive() and not args.apply:
        raise SyncError("--contact-label requires interactive review or --apply.")
    for label in args.contact_label:
        text_value(label, "--contact-label")
    if args.shared_file is not None or args.shared_from is not None:
        if management:
            raise SyncError("Shared information requires --search, --label, or --resume.")
        if not is_interactive() and (args.shared_from is not None or not args.apply):
            raise SyncError(
                "Shared information requires interactive review, or --shared-file with --apply."
            )
        if args.shared_file is not None:
            from .shared_information import load_shared_file

            args.shared_data = load_shared_file(args.shared_file)
        else:
            from .contact_resolution import identifier_kind

            text_value(args.shared_from, "--shared-from")
            identifier_kind(args.shared_from)
    if args.email_label is not None:
        if management:
            raise SyncError("--email-label requires --search, --label, or --resume.")
        text_value(args.email_label, "--email-label")
        if not is_interactive() and not args.apply:
            raise SyncError("--email-label requires interactive review or --apply.")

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


def scan_complete(row):
    return bool(row["enumerated"] and row["listed"] == row["inspected"] + row["missing"])


def scan_rows(store, *, picker=False, records=None):
    rows = store.list_scans() if records is None else records
    if picker:
        rows = sorted(rows, key=lambda row: (scan_complete(row), -row["updated"], row["id"]))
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
            state = "complete" if scan_complete(row) else "incomplete"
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
                    (
                        str(row["id"]) + (" — omissions recorded" if row["gaps"] else "")
                        if picker
                        else f"{row['id']} — {state}"
                    ),
                    [
                        *([f"\tAccount: {settings.account}"] if len(accounts) > 1 else []),
                        f"\t{source}",
                        f"\t{row['inspected']} messages inspected; {row['candidates']} candidates; updated {updated}",
                    ],
                ),
            )
        )
    return rows, rendered


def pick_scan(store, *, records=None, announce_cancel=True):
    """Select exactly one local record before authorization; never choose a default."""
    if not is_interactive():
        raise SyncError(
            "Use --resume SCAN_ID without an interactive terminal; use --list-scans to find IDs."
        )
    records, rows = scan_rows(store, picker=True, records=records)
    if not records:
        emit("No saved discovery scans. Start one with --search or --label; no Google access.")
        return None
    accounts = {DiscoverySettings.from_dict(json.loads(row["settings"])).account for row in records}
    note = f"Account: {next(iter(accounts))}" if len(accounts) == 1 else None
    grouped_rows, preview_rows = [], []
    size = shutil.get_terminal_size(fallback=(80, 24))
    groups = []
    for complete, heading in (
        (False, "Incomplete scans"),
        (True, "Completed scans — view saved results"),
    ):
        group = [
            row
            for record, row in zip(records, rows, strict=True)
            if scan_complete(record) == complete
        ]
        if not group:
            continue
        header = ("", f"{heading}: {len(group)} {'scan' if len(group) == 1 else 'scans'}")
        grouped_rows.extend([header, *group])
        groups.append((header, group))
    for limit in (2, 1):
        preview_rows = []
        for header, group in groups:
            preview_rows.extend([header, *group[:limit]])
            remaining = len(group) - limit
            if remaining > 0:
                preview_rows.append(
                    ("", f"  … {remaining} more {'scan' if remaining == 1 else 'scans'}")
                )
        # Leave room for the overall heading, account, and decision/view menu.
        if (
            len(wrap_lines(numbered_lines(preview_rows), max(20, size.columns - 1)))
            <= size.lines - 10
        ):
            break
    title = f"Saved discovery scans: {len(records)} scans"
    overflow = (
        len(
            list_pages(
                [(title, grouped_rows, note)], max(20, size.columns - 1), max(1, size.lines - 5)
            )
        )
        > 1
    )
    with ListViews():
        emit_list(
            "Saved discovery scans",
            grouped_rows,
            unit=("scan", "scans"),
            total=len(records),
            note=note,
            summary_rows=preview_rows if overflow else None,
            # This grouped preview already accounts for terminal geometry and scan counts.
            auto_compact=False,
        )
        emit("")
        while True:
            emit("  q   Cancel", primary=False, menu=True)
            emit("Choose one scan number (q = cancel; no default): ", end="", primary=False)
            try:
                answer = read_input().strip().casefold()
            except EOFError:
                answer = "q"
            if answer == "q":
                if announce_cancel:
                    emit("Cancelled; no scan resumed.")
                return None
            if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(records):
                return records[int(answer) - 1]["id"]
            emit("Choose one displayed scan number, or q to cancel. Enter has no default.")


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
        "This deletes local discovery progress, candidates, and save/recovery evidence. Google data is not affected.",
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
    if args.resume == "":
        args.resume = pick_scan(store)
        if args.resume is None:
            return 0
    if args.resume is not None:
        # Reject missing/corrupt stores before account access; session validates identity under lock.
        if not any(row["id"] == args.resume for row in store.list_scans()):
            raise SyncError("Scan not found; use --list-scans or begin a new search.")
    api = connect_account(args.token, args.auth_timeout)
    if api is None:
        return 1
    try:
        reuse_action = None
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
        if scan_id is None:
            if is_interactive():
                from .scan_reuse import matching_scans, offer_scan

                matches = matching_scans(store, settings)
                if matches:
                    record, reuse_action = offer_scan(
                        matches,
                        lambda records: pick_scan(store, records=records, announce_cancel=False),
                        scan_complete,
                    )
                    if reuse_action == "q":
                        emit("Cancelled; no scan started or resumed.")
                        return 0
                    if reuse_action in {"r", "c"}:
                        scan_id = record["id"]
                        args.resume = scan_id
            if scan_id is None:
                scan_id = store.create(settings)
        with store.session(scan_id, source.account) as session:
            emit(f"Saved scan: {scan_id}")
            describe_settings(session.settings)
            invocation = command_invocation()
            if args.token is not None:
                invocation += ["--token", str(Path(args.token).resolve())]
            result = None
            if args.resume is not None and not session.snapshot()["complete"] and is_interactive():
                emit("Saved discovery is incomplete.")
                choice = reuse_action or _choice(
                    {"r": "Review saved participants", "c": "Continue scanning", "q": "Exit"},
                    "Choose an option (Enter = review saved participants): ",
                    "r",
                    trailing_blank=False,
                )
                if choice == "q":
                    emit("Closed; discovery remains saved.")
                    return 0
                if choice == "r":
                    result = DiscoveryResult(
                        session.scan_id,
                        "partial",
                        session.snapshot(),
                        session.candidates(),
                        session.warnings(),
                        session.outcomes(),
                    )
            if result is None:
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
                    if not is_interactive():
                        show_discovered_candidates(result)
                if is_interactive():
                    loader = None
                    if args.shared_file is not None or args.shared_from is not None:

                        def loader():
                            return load_shared_source(args, api)

                    from .collection_save import collect_save

                    code = review_candidates(
                        result,
                        session.settings,
                        email_label=args.email_label,
                        shared_loader=loader,
                        company_loader=lambda identifier: load_company_source(api, identifier),
                        company_suggestions=lambda emails: suggested_company_sources(api, emails),
                        model_loader=lambda identifier: load_company_source(
                            api, identifier, company_only=False
                        ),
                        copy_suggestions=lambda emails: suggested_copy_sources(api, emails),
                        save_plan=lambda plan, people: collect_save(
                            args, api, session, result, plan, people
                        ),
                    )
                    if code is not None:
                        return code or result.exit_code or (1 if result.snapshot["gaps"] else 0)
                elif args.apply:
                    from .candidate_review import CandidatePlan
                    from .collection_save import collect_save
                    from .shared_information import SharedAssignments, shared_entries

                    if not result.automatic_save_allowed:
                        raise SyncError(
                            "Incomplete or uncertain discovery requires interactive review; no contacts saved."
                        )
                    if not result.candidates:
                        emit("No candidates to save.")
                        return 0
                    plan = CandidatePlan(
                        result.candidates,
                        [c["number"] for c in result.candidates],
                        email_label=args.email_label,
                    )
                    if any(not p.resolved for p in plan.proposals.values()):
                        raise SyncError(
                            "Name alternatives require interactive review; no contacts saved."
                        )
                    people = plan.people()
                    if args.shared_data is not None:
                        people = SharedAssignments(shared_entries(args.shared_data), plan).people(
                            plan
                        )
                    return collect_save(args, api, session, result, plan, people, interactive=False)
                else:
                    emit("Discovery saved. Use --resume in a terminal to review participants.")
            return result.exit_code or (1 if result.snapshot["gaps"] else 0)
    finally:
        api.close()


def load_shared_source(args, api, *, identifier=None):
    """Lazy model reads reuse the established resolver and full contact read contract."""
    from .contact_resolution import describe_contact, resolve_single_contact
    from .duplicate import READ_FIELDS
    from .shared_information import SharedSource, model_information

    if args.shared_file is not None and identifier is None:
        return SharedSource(args.shared_data, f"Shared file: {args.shared_file}", False)
    resource = resolve_single_contact(
        api, identifier if identifier is not None else args.shared_from
    )
    if resource is None:
        return None
    with StageProgress() as progress:
        progress.start("Reading source contact")
        person = api.get_contact(resource, READ_FIELDS)
    data = model_information(person, api.people._rootDesc["schemas"])
    return SharedSource(data, "Source contact: " + describe_contact(person), True)


def company_source(api, resource):
    from .contact_resolution import describe_contact
    from .duplicate import READ_FIELDS
    from .shared_information import SharedSource, model_information

    with StageProgress() as progress:
        progress.start("Reading source contact")
        person = api.get_contact(resource, READ_FIELDS)
    return SharedSource(
        model_information(person, api.people._rootDesc["schemas"]),
        "Source contact: " + describe_contact(person),
        True,
    )


def suggested_copy_sources(api, emails):
    """Suggest saved sources from exact email matches, never inferred companies."""
    from .contact_matches import read_match_contacts
    from .core import address_key

    keys = {address_key(value) for value in emails}
    with StageProgress() as progress:
        progress.start("Finding saved contacts for selected emails")
        matches = [
            person
            for person in read_match_contacts(api)
            if any(
                address_key(e.get("value", "")) in keys for e in person.get("emailAddresses", [])
            )
        ]
    return [company_source(api, person["resourceName"]) for person in matches]


def suggested_company_sources(api, emails):
    return [
        (source, organization)
        for source in suggested_copy_sources(api, emails)
        for organization in source.data.get("organizations", [])
        if organization.get("name", "").strip()
    ]


def load_company_source(api, identifier, *, company_only=True):
    """Search company text or exact identifiers; distinguish lookup misses from API failures."""
    from .collection_editor import search_result
    from .contact_matches import read_match_contacts
    from .contact_resolution import contact_filters, identifier_kind, matches
    from .contact_search import find_contacts
    from .errors import CompanySourceNotFound, ContactNotFound

    kind, value = identifier_kind(identifier)
    if kind == "id":
        resource = value
    else:
        if kind == "identity" and company_only:
            found = find_contacts(api, contact_filters(company=identifier))
        else:
            with StageProgress() as progress:
                progress.start("Finding matching contacts")
                found = [p for p in read_match_contacts(api) if matches(p, kind, value)]
        if not found:
            raise CompanySourceNotFound("No saved contacts match that lookup. Try another contact.")
        if kind == "identity" or len(found) > 1:
            selected = search_result(found, company_only=company_only)
            if selected is None:
                return None
        else:
            selected = 1
        resource = found[selected - 1]["resourceName"]
    try:
        return company_source(api, resource)
    except ContactNotFound as exc:
        raise CompanySourceNotFound("That contact no longer exists. Try another contact.") from exc

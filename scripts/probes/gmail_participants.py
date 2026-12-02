"""Bounded opt-in Gmail search/header probe; never used by normal CLI commands."""

import argparse
import json
import os
import signal
import time
from pathlib import Path

from contacts_cli.auth import connect, default_token_path
from contacts_cli.deadline import read_budget
from contacts_cli.discovery_requests import (
    exact_label,
    labels_request,
    message_request,
    page_request,
    sending_request,
)
from contacts_cli.errors import SyncError
from contacts_cli.participants import DiscoverySettings, extract_participants, sending_identity


class EvidenceRunner:
    """One attempt per read; hard per-operation and total deadlines, including authentication."""

    def __init__(self, log, *, clock=time.monotonic):
        self.log, self.clock, self.started = log, clock, clock()

    def call(self, stage, operation):
        remaining = 60 - (self.clock() - self.started)
        if remaining <= 0:
            raise TimeoutError("Probe exceeded its 60-second total deadline; no retry")
        started = self.clock()
        record = {"stage": stage}
        try:
            signal.setitimer(signal.ITIMER_REAL, min(15, remaining))
            result = operation()
            record["status"] = "finished"
            return result
        except BaseException as exc:
            record.update(
                status="failed",
                error=type(exc).__name__,
                detail=str(exc),
                http_status=getattr(getattr(exc, "resp", None), "status", None),
            )
            raise
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            record["seconds"] = round(self.clock() - started, 3)
            self.log.write(json.dumps(record) + "\n")
            self.log.flush()
            print(
                f"{stage}: {record['seconds']}s; {record.get('status', 'interrupted')}", flush=True
            )

    def perform(self, stage, request):
        if request.method != "GET":
            raise SyncError("Probe permits GET requests only")

        def execute():
            with read_budget("Gmail discovery probe", request):
                return request.execute(num_retries=0)

        return self.call(stage, execute)


def run_probe(api, perform, *, query=None, label=None, max_messages=3, max_pages=1, page_size=100):
    if type(max_messages) is not int or not 1 <= max_messages <= 5:
        raise SyncError("Probe header limit must be 1–5 messages.")
    if type(max_pages) is not int or not 1 <= max_pages <= 2:
        raise SyncError("Probe page limit must be 1–2 pages.")
    if (query is None) == (label is None):
        raise SyncError("Choose one Gmail query or label.")
    account, own = sending_identity(perform("sending-identities", sending_request(api.gmail)))
    label_id = None
    if label is not None:
        label_id = exact_label(perform("labels", labels_request(api.gmail)), label)
    settings = DiscoverySettings(
        account=account, own_addresses=own, query=query, label_id=label_id, label_name=label
    )
    token, seen, ids, estimates = None, set(), [], []
    pages = 0
    for _ in range(max_pages):
        response = perform(
            "message-list", page_request(api.gmail, settings, token, page_size=page_size)
        )
        pages += 1
        if not isinstance(response, dict) or not isinstance(response.get("messages", []), list):
            raise SyncError("Incomplete message list.")
        for item in response.get("messages", []):
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                raise SyncError("Message list lacks valid IDs.")
            if item["id"] not in ids:
                ids.append(item["id"])
        estimates.append(response.get("resultSizeEstimate"))
        token = response.get("nextPageToken")
        if token is None:
            break
        if not isinstance(token, str) or not token or token in seen:
            raise SyncError("Invalid or repeated page token.")
        seen.add(token)
    details = []
    for message_id in ids[:max_messages]:
        response = perform("message-headers", message_request(api.gmail, message_id))
        observations, warnings = extract_participants(response, message_id, settings)
        details.append({"message": message_id, "participants": observations, "warnings": warnings})
    return {
        "pages": pages,
        "estimated_matches": estimates,
        "listed_ids": len(ids),
        "headers_read": len(details),
        "more_pages": token is not None,
        "metadata_verified": bool(details),
        "sample_only": True,
        "messages": details,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--search", help="Gmail query; no web conversation links")
    source.add_argument("--label", help="Exact existing Gmail label name")
    parser.add_argument("--token", type=Path, default=default_token_path())
    parser.add_argument("--max-messages", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--max-pages", type=int, choices=(1, 2), default=1)
    parser.add_argument("--page-size", type=int, choices=range(1, 101), default=100)
    parser.add_argument(
        "--run", action="store_true", help="Perform the separately authorized read-only probe"
    )
    parser.add_argument(
        "--log", type=Path, default=Path(".contacts-cli/logs/gmail-discovery-probe.jsonl")
    )
    args = parser.parse_args(argv)
    if not (args.search if args.search is not None else args.label).strip():
        parser.error("Gmail source must not be blank")
    print(
        f"Read sending identities, {'label definitions, ' if args.label is not None else ''}at most {args.max_pages} message-list pages and {args.max_messages} messages' From/To/Cc headers."
    )
    print(
        "No contact access, bodies, attachments, or Gmail changes. Each operation: 15s; total: 60s; no retries."
    )
    if not args.run:
        print("Offline preview only. Add --run only after authorizing these account reads.")
        return 0

    def expired(*_):
        raise TimeoutError("Probe deadline exceeded; no retry")

    previous = signal.signal(signal.SIGALRM, expired)
    api = None
    try:
        args.log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(args.log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as log:
            runner = EvidenceRunner(log)
            api = runner.call("connect", lambda: connect(args.token))
            result = run_probe(
                api,
                runner.perform,
                query=args.search,
                label=args.label,
                max_messages=args.max_messages,
                max_pages=args.max_pages,
                page_size=args.page_size,
            )
            log.write(json.dumps({"result": result}) + "\n")
            print(json.dumps(result, indent=2))
            print(f"Private evidence: {args.log}")
            if not result["metadata_verified"]:
                print("No matching messages; header reads remain unverified.")
                return 2
        return 0
    except Exception as exc:
        print(f"Probe failed: {type(exc).__name__}: {exc}")
        return 1
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if api is not None:
            api.close()


if __name__ == "__main__":
    raise SystemExit(main())

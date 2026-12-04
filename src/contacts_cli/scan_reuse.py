"""Discover matching local scans without treating an old scan as a fresh search."""

import json
from datetime import datetime

from .discovery_ui import _choice
from .errors import SyncError
from .output import emit, preview_block
from .participants import DiscoverySettings


def matching_scans(store, settings):
    def key(value):
        return (
            value.account,
            value.own_addresses,
            value.query,
            value.label_id,
            value.exclusions,
            value.exclude_other,
        )

    found = []
    for row in store.list_scans():
        try:
            saved = DiscoverySettings.from_dict(json.loads(row["settings"]))
        except (ValueError, TypeError, KeyError) as exc:
            raise SyncError("Invalid saved scan metadata; keep the store for diagnosis.") from exc
        if key(saved) == key(settings):
            found.append(row)
    return sorted(found, key=lambda row: (-row["updated"], row["id"]))


def scan_date(timestamp, *, now=None):
    date = (
        datetime.fromtimestamp(timestamp).astimezone()
        if now is None
        else datetime.fromtimestamp(timestamp, now.tzinfo)
    )
    now = now or datetime.now().astimezone()
    return (
        date.strftime("%B") + f" {date.day}" + (f", {date.year}" if date.year != now.year else "")
    )


def offer_scan(records, choose_older, complete):
    """Return (record, action); fresh/quit never create a checkpoint here."""
    selected = records[0]
    while True:
        state = "complete" if complete(selected) else "incomplete"
        with preview_block():
            emit("A saved scan matches this search:")
            emit(
                f"{selected['inspected']} message{'s' if selected['inspected'] != 1 else ''} inspected; "
                f"{selected['candidates']} candidate{'s' if selected['candidates'] != 1 else ''}; "
                f"{state}; last updated {scan_date(selected['updated'])}.",
                primary=False,
            )
            if selected["gaps"]:
                emit("Omissions were recorded in this scan.", primary=False)
            emit("Saved results do not refresh previously inspected messages.", primary=False)
        choices = {"r": "Review saved results"}
        if not complete(selected):
            choices["c"] = "Continue scanning"
        choices["n"] = "Start a fresh scan"
        if len(records) > 1:
            choices["o"] = "Choose another matching scan"
        choices["q"] = "Cancel"
        action = _choice(choices, "Choose an option (Enter = start fresh): ", "n")
        if action != "o":
            return selected, action
        scan_id = choose_older(records)
        if scan_id is None:
            return selected, "q"
        selected = next(row for row in records if row["id"] == scan_id)

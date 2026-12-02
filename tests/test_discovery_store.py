"""Checkpoint atomicity, privacy, identity, and independent OS-lock contracts."""

import json
import os
import selectors
import sqlite3
import subprocess
import sys

import pytest

from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.errors import SyncError
from contacts_cli.participants import DiscoverySettings


@pytest.fixture
def store(tmp_path):
    return DiscoveryStore(tmp_path / "scans" / "discovery.sqlite3")


@pytest.fixture
def config():
    return DiscoverySettings("owner@example.com", ("owner@example.com",), query="from:example.com")


def queue(session, *ids, token=None):
    session.enqueue_page(
        session.snapshot()["cursor"],
        {"messages": [{"id": x} for x in ids], **({"nextPageToken": token} if token else {})},
    )


def observation(email="a@example.com", name="Jane", header="To"):
    return {"email": email, "names": [name], "headers": [header]}


def test_roundtrip_and_one_message_transaction(store, config):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        queue(session, "m1", "m2")
        session.record_message("m1", [observation()], [])
    reopened = DiscoveryStore(store.path)
    with reopened.session(scan, config.account) as session:
        assert session.settings == config
        assert session.pending() == "m2"
        assert session.snapshot()["inspected"] == 1
        assert session.candidates()[0]["email"] == "a@example.com"
        assert not session.snapshot()["complete"]
        session.record_message(
            "m2", [observation("A@example.com", "Other Name", "Cc")], ["From omitted"]
        )
        assert session.snapshot()["complete"] and not session.snapshot()["clean"]
        assert session.candidates()[0]["names"] == ["Jane", "Other Name"]
        assert session.candidates()[0]["occurrences"] == 2


def test_interruption_rolls_back_candidate_and_processed_marker(store, config, monkeypatch):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        queue(session, "m1")
        original = session._record_candidate

        def interrupted(db, message_id, item):
            original(db, message_id, item)
            raise KeyboardInterrupt

        monkeypatch.setattr(session, "_record_candidate", interrupted)
        with pytest.raises(KeyboardInterrupt):
            session.record_message("m1", [observation()], [])
        assert session.pending() == "m1"
        assert session.candidates() == []
        monkeypatch.setattr(session, "_record_candidate", original)
        session.record_message("m1", [observation()], [])
        assert session.snapshot()["clean"]


def test_replayed_page_and_messages_do_not_double_count(store, config):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        queue(session, "m1", "m1", token="next")
        session.record_message("m1", [observation()], [])
        session.restart_listing()
        queue(session, "m1", "m2")
        assert session.pending() == "m2"
        with pytest.raises(SyncError, match="not pending"):
            session.record_message("m1", [observation()], [])
        assert session.candidates()[0]["occurrences"] == 1


def test_provenance_examples_bounded_but_count_and_names_retained(store, config):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        queue(session, *(f"m{i}" for i in range(8)))
        for i in range(8):
            session.record_message(f"m{i}", [observation(name="JANE" if i else "Jane")], [])
        candidate = session.candidates()[0]
        assert candidate["occurrences"] == 8
        assert candidate["names"] == ["Jane"]
        assert candidate["examples"] == [f"m{i}" for i in range(5)]


def test_changed_account_or_settings_rejected(store, config):
    scan = store.create(config)
    with (
        pytest.raises(SyncError, match="different Gmail account"),
        store.session(scan, "other@example.com"),
    ):
        pytest.fail("wrong account got a session")
    changed = DiscoverySettings(config.account, config.own_addresses, query="new query")
    with (
        pytest.raises(SyncError, match="changed settings"),
        store.session(scan, config.account, expected_settings=changed),
    ):
        pytest.fail("changed query got a session")


def test_private_permissions_and_explicit_deletion(store, config):
    scan = store.create(config)
    assert os.stat(store.path).st_mode & 0o777 == 0o600
    assert os.stat(store.path.parent).st_mode & 0o777 == 0o700
    assert len(store.list_scans()) == 1
    with pytest.raises(SyncError, match="confirmation"):
        store.delete(scan)
    assert len(store.list_scans()) == 1
    store.delete(scan, confirmed=True)
    assert store.list_scans() == []


def test_same_scan_exclusive_but_other_scan_usable(store, config):
    first, second = store.create(config), store.create(config)
    with store.session(first, config.account) as session:
        with pytest.raises(SyncError, match="already in use"), store.session(first, config.account):
            pytest.fail("second scan owner")
        with pytest.raises(SyncError, match="already in use"):
            store.delete(first, confirmed=True)
        with store.session(second, config.account) as other:
            queue(other, "m2")
        assert session.snapshot()["pending"] == 0
    with pytest.raises(SyncError, match="closed"):
        session.snapshot()


def test_process_death_releases_os_lock(store, config):
    scan = store.create(config)
    code = """import sys
from contacts_cli.discovery_store import DiscoveryStore
with DiscoveryStore(sys.argv[1]).session(sys.argv[2], 'owner@example.com'):
    print('lock-held', flush=True)
    input()
"""
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(store.path), scan],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with selectors.DefaultSelector() as ready:
            ready.register(child.stdout, selectors.EVENT_READ)
            assert ready.select(5), "child did not report lock ownership"
        assert child.stdout.readline().strip() == "lock-held"
        with pytest.raises(SyncError, match="already in use"), store.session(scan, config.account):
            pytest.fail("live child did not hold lock")
        child.kill()
        child.wait(timeout=5)
        with store.session(scan, config.account) as session:
            assert session.snapshot()["pending"] == 0
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=5)


@pytest.mark.parametrize("kind", ["corrupt", "future", "foreign", "bad-settings"])
def test_bad_state_is_not_reset(store, config, kind):
    scan = store.create(config)
    if kind == "corrupt":
        store.path.write_bytes(b"Not a database")
    else:
        with sqlite3.connect(store.path) as db:
            if kind == "future":
                db.execute("PRAGMA user_version=999")
            elif kind == "foreign":
                db.execute("PRAGMA user_version=0")
            else:
                db.execute("UPDATE scans SET settings='{}'")
    original = store.path.read_bytes()
    with pytest.raises(SyncError), store.session(scan, config.account):
        pytest.fail("accepted invalid state")
    assert store.path.read_bytes() == original


@pytest.mark.parametrize(
    "response",
    [
        {"messages": [None]},
        {"nextPageToken": ""},
        {"resultSizeEstimate": -1},
        {"resultSizeEstimate": True},
    ],
)
def test_invalid_page_does_not_move_cursor(store, config, response):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        with pytest.raises(SyncError):
            session.enqueue_page(None, response)
        assert session.snapshot()["cursor"] is None
        assert not session.snapshot()["enumerated"]


def test_repeated_and_stale_tokens_stop_without_losing_pending(store, config):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        queue(session, "m1", token="next")
        with pytest.raises(SyncError, match="Repeated"):
            session.enqueue_page("next", {"nextPageToken": "next"})
        with pytest.raises(SyncError, match="Stale"):
            session.enqueue_page(None, {})
        assert session.pending() == "m1"


def test_unknown_scan_does_not_read_or_delete_existing(store, config):
    scan = store.create(config)
    with pytest.raises(SyncError, match="not found"), store.session("0" * 32, config.account):
        pass
    with (
        pytest.raises(SyncError, match="Invalid scan ID"),
        store.session("../../file", config.account),
    ):
        pass
    assert store.list_scans()[0]["id"] == scan


def test_outcomes_persist_without_approval_or_payload(store, config):
    scan = store.create(config)
    with store.session(scan, config.account) as session:
        session.record_outcome("creation-1", "pending")
        session.record_outcome("merge-2", "verified", "people/c123")
    with store.session(scan, config.account) as session:
        assert session.outcomes() == [
            {"operation": "creation-1", "target": None, "status": "pending"},
            {"operation": "merge-2", "target": "people/c123", "status": "verified"},
        ]
        assert "approval" not in json.dumps(session.outcomes())
        with pytest.raises(SyncError):
            session.record_outcome("anything", "approved")


def test_symlink_store_rejected(tmp_path, config):
    target = tmp_path / "target"
    target.write_text("private data")
    link = tmp_path / "db"
    link.symlink_to(target)
    with pytest.raises(SyncError):
        DiscoveryStore(link).create(config)
    assert target.read_text() == "private data"

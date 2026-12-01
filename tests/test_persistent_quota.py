"""Real disk and process coordination with synthetic time; no Google requests."""

import sqlite3
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from contacts_cli.errors import SyncError
from contacts_cli.quota import PeopleQuota, with_quota
from contacts_cli.quota_state import PersistentBudget
from tests.test_people_quota import Clock, rate_error


def budget(tmp_path, clock):
    return PersistentBudget(tmp_path / "budget.sqlite3", clock=clock)


def test_consecutive_instances_share_remaining_window(tmp_path):
    clock = Clock()
    first = budget(tmp_path, clock)
    for _ in range(70):
        assert first.reserve() == 0
    clock.now = 10
    second = budget(tmp_path, clock)
    for _ in range(10):
        assert second.reserve() == 0
    assert second.reserve() == 50
    clock.now = 60
    assert budget(tmp_path, clock).reserve() == 0
    with sqlite3.connect(first.path) as db:
        assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 11


def reserve_many(path):
    # A fresh interpreter/process uses a separate connection, but the same database.
    store = PersistentBudget(Path(path), clock=lambda: 100.0)
    return [store.reserve() for _ in range(30)]


def test_processes_atomically_share_one_budget(tmp_path):
    path = tmp_path / "budget.sqlite3"
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(reserve_many, [str(path)] * 4))
    waits = [v for result in results for v in result]
    assert waits.count(0) == 80
    assert waits.count(60) == 40
    assert list(tmp_path.iterdir()) == [path]  # No permanent journal/lock file.


def test_sqlite_lock_and_rollback_contract(tmp_path):
    store = budget(tmp_path, Clock())
    store.reserve()
    with sqlite3.connect(store.path, isolation_level=None) as owner:
        owner.execute("BEGIN IMMEDIATE")
        owner.execute("INSERT INTO requests VALUES (0)")
        with sqlite3.connect(store.path, timeout=0) as contender:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                contender.execute("BEGIN IMMEDIATE")
        owner.rollback()
        assert owner.execute("SELECT count(*) FROM requests").fetchone()[0] == 1
    assert store.reserve() == 0


def test_cooldown_survives_interruption_and_does_not_shorten(tmp_path):
    clock = Clock()
    first = budget(tmp_path, clock)
    first.defer(65)
    clock.now = 10
    budget(tmp_path, clock).defer(30)
    assert budget(tmp_path, clock).reserve() == 55
    clock.now = 65
    assert budget(tmp_path, clock).reserve() == 0


def test_monotonic_reset_preserves_remaining_budget(tmp_path):
    clock = Clock()
    clock.now = 1000
    store = budget(tmp_path, clock)
    for _ in range(80):
        store.reserve()
    store.defer(90)
    clock.now = 5  # Reboot/clock reset: conservatively retain remaining wait.
    assert budget(tmp_path, clock).reserve() == 90
    clock.now = 95
    assert budget(tmp_path, clock).reserve() == 0


def test_wait_releases_lock_and_rechecks_extended_cooldown(tmp_path):
    clock = Clock()
    store = budget(tmp_path, clock)
    store.defer(30)

    def sleep(seconds):
        clock.sleep(seconds)
        if len(clock.waits) == 1:
            budget(tmp_path, clock).defer(20)

    PeopleQuota(clock=clock, sleep=sleep, store=store).acquire()
    assert clock.waits == [30, 20]


def test_interrupt_reserves_no_extra_slot(tmp_path):
    clock = Clock()
    store = budget(tmp_path, clock)
    for _ in range(80):
        store.reserve()

    def interrupt(seconds):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        PeopleQuota(clock=clock, sleep=interrupt, store=store).acquire()
    assert budget(tmp_path, clock).reserve() == 60
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 80


def test_retry_records_cooldown_before_interrupt(tmp_path):
    from types import SimpleNamespace

    clock = Clock()

    def interrupt(seconds):
        raise KeyboardInterrupt

    quota = PeopleQuota(clock=clock, sleep=interrupt, store=budget(tmp_path, clock))
    request = SimpleNamespace(http=SimpleNamespace(contacts_quota=quota))
    calls = []

    def attempt():
        calls.append(1)
        raise rate_error(header="65")

    with pytest.raises(KeyboardInterrupt):
        with_quota(request, attempt)
    assert len(calls) == 1
    assert budget(tmp_path, clock).reserve() == 65


@pytest.mark.parametrize("damage", ["garbage", "version", "future", "nonfinite"])
def test_invalid_state_fails_closed_without_overwriting(tmp_path, damage):
    store = budget(tmp_path, Clock())
    store.reserve()
    if damage == "garbage":
        store.path.write_bytes(b"not a database")
    else:
        with sqlite3.connect(store.path) as db:
            if damage == "version":
                db.execute("PRAGMA user_version=99")
            elif damage == "future":
                db.execute("UPDATE requests SET sent=1000")
            else:
                db.execute("UPDATE requests SET sent=?", (float("inf"),))
    before = store.path.read_bytes()
    with pytest.raises(SyncError, match="request budget"):
        store.reserve()
    assert store.path.read_bytes() == before


def test_unwritable_path_does_not_silently_use_empty_budget(tmp_path):
    parent = tmp_path / "file"
    parent.write_text("occupied")
    with pytest.raises(SyncError, match="request budget"):
        PersistentBudget(parent / "budget.sqlite3").reserve()


def test_default_location_is_independent_of_working_directory(tmp_path, monkeypatch):
    from contacts_cli.quota_state import default_budget_path

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_budget_path() == tmp_path / ".config/contacts-cli/request-budget.sqlite3"


def test_production_connections_share_path_without_touching_disk_until_request(
    tmp_path, monkeypatch
):
    from unittest.mock import Mock

    from contacts_cli import auth

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(auth, "load_credentials", lambda _: Mock(universe_domain="googleapis.com"))
    first = auth.connect(tmp_path / "one-token.json")
    second = auth.connect(tmp_path / "two-token.json")
    try:
        a = first.people._http.contacts_quota
        b = second.people._http.contacts_quota
        assert isinstance(a.store, PersistentBudget)
        assert a.store.path == b.store.path
        assert not a.store.path.exists()
        assert first.gmail._http is first.people._http
        a.acquire()
        b.acquire()
        with sqlite3.connect(a.store.path) as db:
            assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 2
        assert a.store.path.stat().st_mode & 0o777 == 0o600
    finally:
        first.close()
        second.close()


def test_read_write_attempts_share_persistent_budget_but_gmail_does_not(tmp_path):
    from contacts_cli.api import execute
    from tests.test_people_quota import ScriptedHTTP, req

    clock = Clock()
    for _run in range(2):
        http = ScriptedHTTP([None] * 41, clock)
        http.contacts_quota = PeopleQuota(
            clock=clock, sleep=clock.sleep, store=budget(tmp_path, clock)
        )
        for i in range(40):
            execute(
                req(http, "people.people.get" if i % 2 else "people.people.createContact"),
                write=not i % 2,
            )
        execute(req(http, "gmail.users.labels.list"))
    assert clock.waits == []
    PeopleQuota(clock=clock, sleep=clock.sleep, store=budget(tmp_path, clock)).acquire()
    assert clock.waits == [60]


def test_failed_reservation_never_calls_attempt(tmp_path):
    from types import SimpleNamespace

    store = budget(tmp_path, Clock())
    store.path.write_bytes(b"broken")
    request = SimpleNamespace(http=SimpleNamespace(contacts_quota=PeopleQuota(store=store)))
    with pytest.raises(SyncError, match="request budget"):
        with_quota(request, lambda: pytest.fail("sent despite invalid state"))


def test_terminal_rate_rejection_also_preserves_cooldown(tmp_path):
    from types import SimpleNamespace

    from googleapiclient.errors import HttpError

    clock = Clock()
    quota = PeopleQuota(clock=clock, sleep=clock.sleep, store=budget(tmp_path, clock))
    request = SimpleNamespace(http=SimpleNamespace(contacts_quota=quota))
    calls = []

    def reject():
        calls.append(1)
        raise rate_error()

    with pytest.raises(HttpError):
        with_quota(request, reject)
    assert len(calls) == 4
    assert len(clock.waits) == 3
    assert 120 <= budget(tmp_path, clock).reserve() <= 121


def test_atomic_failure_rolls_back_reservation(tmp_path, monkeypatch):
    store = budget(tmp_path, Clock())
    store.reserve()
    original = store.current

    def fail(db):
        original(db)
        db.execute("INSERT INTO requests VALUES (0)")
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(store, "current", fail)
    with pytest.raises(SyncError, match="request budget"):
        store.reserve()
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 1


def test_stale_rows_pruned_and_no_credentials_written(tmp_path):
    clock = Clock()
    store = budget(tmp_path, clock)
    for _ in range(100):
        store.reserve()
        clock.now += 61
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 1
        assert {
            row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        } == {"requests", "budget"}
    assert store.path.stat().st_size < 32768

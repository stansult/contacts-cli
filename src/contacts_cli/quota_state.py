"""One local, transactional People request budget shared by CLI processes."""

import math
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .errors import SyncError

PEOPLE_REQUESTS_PER_MINUTE = 80
WINDOW_SECONDS = 60
MAX_COOLDOWN = 121


def default_budget_path():
    return Path.home() / ".config" / "contacts-cli" / "request-budget.sqlite3"


class PersistentBudget:
    """Reserve before sending; never hold a database lock during network work or sleep.

    Monotonic timestamps have the same reference across processes on one computer.
    A backwards reset rebases existing state, conservatively retaining its remaining
    lifetime. No wall-clock changes can prematurely refill the budget.
    """

    def __init__(self, path=None, *, clock=None):
        self.path = Path(path) if path is not None else default_budget_path()
        self.clock = clock or time.monotonic

    @contextmanager
    def transaction(self):
        db = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # SQLite journals are temporary; the database is the only persistent file.
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
                    raise ValueError("Unrecognized budget schema")
                db.execute("CREATE TABLE requests (sent REAL NOT NULL)")
                db.execute(
                    "CREATE TABLE budget (id INTEGER PRIMARY KEY CHECK(id=1), last REAL NOT NULL, cooldown REAL NOT NULL)"
                )
                db.execute("INSERT INTO budget VALUES (1, 0, 0)")
                db.execute("PRAGMA user_version=1")
            elif version != 1:
                raise ValueError("Unsupported budget version")
            yield db
            db.commit()
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError) as exc:
            raise SyncError(
                f"Cannot use the shared Google Contacts request budget at {self.path}. "
                "The file may be locked, inaccessible, or invalid; no further API request was sent. "
                "Do not delete the budget while other commands are running."
            ) from exc
        finally:
            if db is not None:
                # Closing rolls back uncommitted work, including on Ctrl+C.
                db.close()

    def current(self, db):
        rows = db.execute("SELECT last, cooldown FROM budget WHERE id=1").fetchall()
        sent = [row[0] for row in db.execute("SELECT sent FROM requests")]
        now = self.clock()
        if len(rows) != 1:
            raise ValueError("Missing budget clock")
        last, cooldown = rows[0]
        if (
            not all(
                isinstance(v, (int, float)) and math.isfinite(v)
                for v in [now, last, cooldown, *sent]
            )
            or len(sent) > PEOPLE_REQUESTS_PER_MINUTE
            or last < 0
            or now < 0
            or cooldown > last + MAX_COOLDOWN
            or any(t > last for t in sent)
        ):
            raise ValueError("Invalid budget timestamps")
        if now < last:
            shift = now - last
            db.execute("UPDATE requests SET sent=sent+?", (shift,))
            cooldown += shift
        db.execute("DELETE FROM requests WHERE sent <= ?", (now - WINDOW_SECONDS,))
        cooldown = max(now, cooldown)
        db.execute("UPDATE budget SET last=?, cooldown=? WHERE id=1", (now, cooldown))
        return now, cooldown

    def reserve(self):
        """Return required wait, or atomically reserve one request and return zero."""
        with self.transaction() as db:
            now, cooldown = self.current(db)
            count, oldest = db.execute("SELECT count(*), min(sent) FROM requests").fetchone()
            delay = max(0, cooldown - now)
            if count >= PEOPLE_REQUESTS_PER_MINUTE:
                delay = max(delay, oldest + WINDOW_SECONDS - now)
            if delay == 0:
                db.execute("INSERT INTO requests VALUES (?)", (now,))
            return delay

    def defer(self, seconds):
        """Publish a known bounded rate-rejection cooldown before waiting/rethrowing."""
        with self.transaction() as db:
            now, cooldown = self.current(db)
            if not math.isfinite(seconds) or not 0 <= seconds <= MAX_COOLDOWN:
                raise ValueError("Invalid cooldown")
            db.execute("UPDATE budget SET cooldown=? WHERE id=1", (max(cooldown, now + seconds),))

"""Private transactional participant checkpoints, independent of request pacing.

Each scan has an OS lock, released by the kernel after a crash. Database transactions
are short; no lock on the shared database spans a network call, sleep, or prompt.
"""

import json
import os
import re
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .core import address_key
from .errors import SyncError
from .participants import DiscoverySettings

VERSION = 1
SCHEMA = (
    "CREATE TABLE scans (id TEXT PRIMARY KEY, settings TEXT NOT NULL, created REAL NOT NULL, "
    "updated REAL NOT NULL, cursor TEXT, enumerated INTEGER NOT NULL DEFAULT 0, "
    "generation INTEGER NOT NULL DEFAULT 0, estimate INTEGER, listed INTEGER NOT NULL DEFAULT 0, "
    "inspected INTEGER NOT NULL DEFAULT 0, missing INTEGER NOT NULL DEFAULT 0, "
    "gaps INTEGER NOT NULL DEFAULT 0, candidates INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE pages (scan TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE, "
    "generation INTEGER NOT NULL, token TEXT NOT NULL, PRIMARY KEY(scan,generation,token))",
    "CREATE TABLE messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
    "scan TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE, id TEXT NOT NULL, "
    "state TEXT NOT NULL DEFAULT 'pending', warnings TEXT NOT NULL DEFAULT '[]', UNIQUE(scan,id))",
    "CREATE INDEX pending_messages ON messages(scan,state,seq)",
    "CREATE TABLE candidates (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
    "scan TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE, address TEXT NOT NULL, "
    "email TEXT NOT NULL, names TEXT NOT NULL, headers TEXT NOT NULL, examples TEXT NOT NULL, "
    "occurrences INTEGER NOT NULL, UNIQUE(scan,address))",
    "CREATE TABLE outcomes (scan TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE, "
    "operation TEXT NOT NULL, target TEXT, status TEXT NOT NULL, PRIMARY KEY(scan,operation))",
)


def default_scan_path():
    return Path(".contacts-cli/scans/discovery.sqlite3")


def _private_file(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("Not a regular file")
    os.fchmod(fd, 0o600)
    return fd


class DiscoveryStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_scan_path()

    @contextmanager
    def transaction(self):
        db = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.close(_private_file(self.path))
            db = sqlite3.connect(self.path, timeout=5)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
                    raise ValueError("Unrecognized scan schema")
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA user_version={VERSION}")
            elif version != VERSION:
                raise ValueError("Unsupported scan schema version")
            yield db
            db.commit()
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError) as exc:
            raise SyncError(
                f"Cannot use scan storage at {self.path}: {type(exc).__name__}. "
                "Keep the file for diagnosis; use a compatible version or a separate new scan store. "
                "No checkpoint was discarded."
            ) from exc
        finally:
            if db is not None:
                db.close()  # Roll back uncommitted writes, including Ctrl+C.

    def create(self, settings):
        if not isinstance(settings, DiscoverySettings):
            raise SyncError("Scan creation requires validated effective settings.")
        scan_id = uuid4().hex
        now = time.time()
        with self.transaction() as db:
            db.execute(
                "INSERT INTO scans(id,settings,created,updated) VALUES (?,?,?,?)",
                (scan_id, json.dumps(settings.to_dict()), now, now),
            )
        return scan_id

    @contextmanager
    def _lock(self, scan_id):
        import fcntl

        if not isinstance(scan_id, str) or not re.fullmatch(r"[0-9a-f]{32}", scan_id):
            raise SyncError("Invalid scan ID; use an ID shown by the scan list.")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = self.path.with_name(f"{self.path.name}.{scan_id}.lock")
        fd = None
        try:
            fd = _private_file(lock_path)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SyncError("This scan is already in use by another process.") from exc
            yield
        except OSError as exc:
            raise SyncError("Cannot lock this scan; no scan work started.") from exc
        finally:
            if fd is not None:
                os.close(fd)
            # Keep the inode: unlinking a lock can allow two owners of different inodes.

    @contextmanager
    def session(self, scan_id, account, *, expected_settings=None):
        with self._lock(scan_id):
            with self.transaction() as db:
                row = db.execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
                if row is None:
                    raise SyncError("Scan not found; list saved scans or start a new scan.")
                settings = DiscoverySettings.from_dict(json.loads(row["settings"]))
                if address_key(account) != settings.account:
                    raise SyncError(
                        "This scan belongs to a different Gmail account; no messages read."
                    )
                if expected_settings is not None and expected_settings != settings:
                    raise SyncError(
                        "Resume uses the saved search and exclusions; changed settings require a new scan."
                    )
            session = DiscoverySession(self, scan_id, settings)
            try:
                yield session
            finally:
                session.active = False

    def list_scans(self):
        if not self.path.exists():
            return []
        with self.transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM scans ORDER BY created,id")]

    def delete(self, scan_id, *, confirmed=False):
        if not confirmed:
            raise SyncError("Deleting a saved scan requires explicit confirmation.")
        with self._lock(scan_id), self.transaction() as db:
            if db.execute("DELETE FROM scans WHERE id=?", (scan_id,)).rowcount != 1:
                raise SyncError("Scan not found.")


class DiscoverySession:
    def __init__(self, store, scan_id, settings):
        self.store, self.scan_id, self.settings = store, scan_id, settings
        self.active = True

    @contextmanager
    def transaction(self):
        if not self.active:
            raise SyncError("Scan session is closed; reacquire its lock before continuing.")
        with self.store.transaction() as db:
            yield db

    def snapshot(self):
        with self.transaction() as db:
            row = dict(db.execute("SELECT * FROM scans WHERE id=?", (self.scan_id,)).fetchone())
            row.pop("settings")
            row["pending"] = row["listed"] - row["inspected"] - row["missing"]
            if any(
                type(row[k]) is not int or row[k] < 0
                for k in ("pending", "listed", "inspected", "missing", "gaps", "candidates")
            ):
                raise ValueError("Invalid checkpoint counters")
            row["complete"] = bool(row["enumerated"] and row["pending"] == 0)
            row["clean"] = row["complete"] and row["gaps"] == 0
            return row

    def pending(self):
        with self.transaction() as db:
            row = db.execute(
                "SELECT id FROM messages WHERE scan=? AND state='pending' ORDER BY seq LIMIT 1",
                (self.scan_id,),
            ).fetchone()
            return row[0] if row else None

    def enqueue_page(self, requested_token, response):
        if not isinstance(response, dict):
            raise SyncError("Incomplete message-list response; scan remains resumable.")
        items = response.get("messages", [])
        token = response.get("nextPageToken")
        estimate = response.get("resultSizeEstimate")
        if (
            not isinstance(items, list)
            or any(
                not isinstance(x, dict) or not isinstance(x.get("id"), str) or not x["id"]
                for x in items
            )
            or token is not None
            and (not isinstance(token, str) or not token)
            or estimate is not None
            and (type(estimate) is not int or estimate < 0)
        ):
            raise SyncError("Invalid message-list response; scan remains resumable.")
        with self.transaction() as db:
            scan = db.execute(
                "SELECT cursor,enumerated,generation FROM scans WHERE id=?", (self.scan_id,)
            ).fetchone()
            if scan["enumerated"] or scan["cursor"] != requested_token:
                raise SyncError("Stale page does not match the saved scan position.")
            if (
                token == requested_token
                and token is not None
                or token is not None
                and db.execute(
                    "SELECT 1 FROM pages WHERE scan=? AND generation=? AND token=?",
                    (self.scan_id, scan["generation"], token),
                ).fetchone()
            ):
                raise SyncError("Repeated Gmail pagination token; stopped without losing progress.")
            db.execute(
                "INSERT INTO pages VALUES (?,?,?)",
                (self.scan_id, scan["generation"], requested_token or ""),
            )
            added = 0
            for item in items:
                added += db.execute(
                    "INSERT OR IGNORE INTO messages(scan,id) VALUES (?,?)",
                    (self.scan_id, item["id"]),
                ).rowcount
            db.execute(
                "UPDATE scans SET cursor=?,enumerated=?,estimate=COALESCE(estimate,?),listed=listed+?,updated=? WHERE id=?",
                (token, int(token is None), estimate, added, time.time(), self.scan_id),
            )

    def restart_listing(self):
        with self.transaction() as db:
            db.execute(
                "UPDATE scans SET cursor=NULL,enumerated=0,generation=generation+1,updated=? WHERE id=?",
                (time.time(), self.scan_id),
            )

    def record_message(self, message_id, observations, warnings, *, missing=False):
        with self.transaction() as db:
            row = db.execute(
                "SELECT state FROM messages WHERE scan=? AND id=?", (self.scan_id, message_id)
            ).fetchone()
            if row is None or row[0] != "pending":
                raise SyncError("Message is not pending; refusing duplicate checkpoint results.")
            new_candidates = sum(
                self._record_candidate(db, message_id, item) for item in observations
            )
            db.execute(
                "UPDATE messages SET state=?,warnings=? WHERE scan=? AND id=?",
                (
                    "missing" if missing else "inspected",
                    json.dumps(warnings),
                    self.scan_id,
                    message_id,
                ),
            )
            db.execute(
                "UPDATE scans SET inspected=inspected+?,missing=missing+?,gaps=gaps+?,candidates=candidates+?,updated=? WHERE id=?",
                (
                    int(not missing),
                    int(missing),
                    int(bool(warnings)),
                    new_candidates,
                    time.time(),
                    self.scan_id,
                ),
            )

    def _record_candidate(self, db, message_id, item):
        key = address_key(item["email"])
        old = db.execute(
            "SELECT * FROM candidates WHERE scan=? AND address=?", (self.scan_id, key)
        ).fetchone()
        names, headers, examples = [], [], []
        occurrences = 0
        if old:
            names, headers, examples = (
                json.loads(old[k]) for k in ("names", "headers", "examples")
            )
            occurrences = old["occurrences"]
        for name in item["names"]:
            if name.casefold() not in {x.casefold() for x in names}:
                names.append(name)
        for header in item["headers"]:
            if header not in headers:
                headers.append(header)
        if len(examples) < 5 and message_id not in examples:
            examples.append(message_id)
        db.execute(
            "INSERT INTO candidates(scan,address,email,names,headers,examples,occurrences) VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(scan,address) DO UPDATE SET names=excluded.names,headers=excluded.headers,examples=excluded.examples,occurrences=excluded.occurrences",
            (
                self.scan_id,
                key,
                item["email"],
                json.dumps(names),
                json.dumps(headers),
                json.dumps(examples),
                occurrences + 1,
            ),
        )

        return int(old is None)

    def candidates(self):
        with self.transaction() as db:
            result = []
            for number, row in enumerate(
                db.execute("SELECT * FROM candidates WHERE scan=? ORDER BY seq", (self.scan_id,)), 1
            ):
                result.append(
                    {
                        "number": number,
                        "email": row["email"],
                        "occurrences": row["occurrences"],
                        **{key: json.loads(row[key]) for key in ("names", "headers", "examples")},
                    }
                )
            return result

    def warnings(self):
        with self.transaction() as db:
            return [
                {"message": row["id"], "warnings": json.loads(row["warnings"])}
                for row in db.execute(
                    "SELECT id,warnings FROM messages WHERE scan=? AND warnings != '[]' ORDER BY seq",
                    (self.scan_id,),
                )
            ]

    def record_outcome(self, operation, status, target=None):
        """Future saver records intent before a write, then its verified/uncertain outcome.

        This journal is evidence, never consent to replay a mutation. No contact data lives here.
        """
        if (
            status not in {"pending", "verified", "failed", "unverified", "reconciled"}
            or not operation
        ):
            raise SyncError("Invalid save-outcome record.")
        with self.transaction() as db:
            db.execute(
                "INSERT INTO outcomes VALUES (?,?,?,?) ON CONFLICT(scan,operation) DO UPDATE SET target=excluded.target,status=excluded.status",
                (self.scan_id, operation, target, status),
            )

    def outcomes(self):
        with self.transaction() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT operation,target,status FROM outcomes WHERE scan=? ORDER BY operation",
                    (self.scan_id,),
                )
            ]

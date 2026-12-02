"""Shared People API pacing and bounded retries of explicit rate rejections."""

import json
import random
import sys
import time
from collections import deque
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from googleapiclient.errors import HttpError

from .duration import format_duration
from .output import ACTIVE_PROGRESS, emit
from .progress import StageProgress
from .quota_state import PEOPLE_REQUESTS_PER_MINUTE, WINDOW_SECONDS

MAX_RATE_RETRIES = 3
MAX_RETRY_WAIT = 120


class PeopleQuota:
    """Conservative request budget shared by reads and writes.

    This is not a complete model of Google's multiple quota buckets. In particular,
    create/update also consume critical reads. Production connections use a persistent
    store; injected test clients can use a command-local budget.
    """

    def __init__(self, *, clock=None, sleep=None, store=None):
        self.clock = clock or time.monotonic
        self.sleep = sleep or time.sleep
        self.sent = deque()
        self.store = store

    def wait(self, seconds, message, *, retry=None):
        if not sys.stderr.isatty():
            emit(f"{message} Waiting {format_duration(seconds)}; Ctrl+C cancels.")
            self.sleep(seconds)
            return
        outer = ACTIVE_PROGRESS.get()
        if outer is not None:
            outer.clear()
        started = self.clock()
        deadline = started + seconds
        with StageProgress(
            clock=self.clock, background=False, show_elapsed=False, show_spinner=False
        ) as progress:
            progress.start(
                message.rstrip("."), details=f"{format_duration(seconds)} remaining; Ctrl+C cancels"
            )
            try:
                while (remaining := max(0.0, deadline - self.clock())) > 0:
                    self.sleep(min(1.0, remaining))
                    remaining = max(0.0, deadline - self.clock())
                    progress.update(
                        f"{format_duration(remaining)} remaining; Ctrl+C cancels", force=True
                    )
            except KeyboardInterrupt:
                remaining = max(0.0, deadline - self.clock())
                progress.clear(complete=True)
                emit(
                    f"{message.rstrip('.')}: interrupted with {format_duration(remaining)} remaining.",
                    file=sys.stderr,
                )
                raise
            progress.clear(complete=True)
        elapsed = max(0.0, self.clock() - started)
        if retry is not None or elapsed >= 1:
            summary = (
                f"Google Contacts rate limit reached: waited {format_duration(elapsed)} "
                f"before retry {retry}/{MAX_RATE_RETRIES}."
                if retry is not None
                else f"{message.rstrip('.')}: waited {format_duration(elapsed)}."
            )
            emit(summary, file=sys.stderr)
        if outer is not None:
            outer.resume()

    def defer(self, seconds):
        if self.store is not None:
            self.store.defer(seconds)

    def acquire(self):
        if self.store is not None:
            while (delay := self.store.reserve()) > 0:
                self.wait(delay, "Pacing Google Contacts requests.")
            return
        while True:
            now = self.clock()
            while self.sent and now - self.sent[0] >= WINDOW_SECONDS:
                self.sent.popleft()
            if len(self.sent) < PEOPLE_REQUESTS_PER_MINUTE:
                self.sent.append(now)
                return
            self.wait(
                max(0, WINDOW_SECONDS - (now - self.sent[0])), "Pacing Google Contacts requests."
            )


def retry_delay(error, retry):
    """Only explicit per-minute/rate rejections qualify, not daily exhaustion."""
    if error.resp.status != 429:
        return None
    try:
        details = json.loads(error.content)["error"]["details"]
        rate = any(
            d.get("@type", "").endswith("google.rpc.ErrorInfo")
            and d.get("reason") == "RATE_LIMIT_EXCEEDED"
            and "day" not in str(d.get("metadata", {})).casefold()
            for d in details
            if isinstance(d, dict)
        )
    except (ValueError, KeyError, TypeError):
        return None
    if not rate:
        return None
    delay = 30 * 2**retry + random.uniform(0, 1)
    header = error.resp.get("retry-after")
    if header:
        try:
            requested = float(header)
        except ValueError:
            try:
                requested = (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                return None
        delay = max(delay, requested)
    # Do not shorten Google's requested delay; stop if it exceeds our bounded wait.
    return delay if delay <= MAX_RETRY_WAIT + 1 else None


def with_quota(request, attempt):
    quota = getattr(request.http, "contacts_quota", None)
    if not isinstance(quota, PeopleQuota):
        quota = PeopleQuota()
    for retry in range(MAX_RATE_RETRIES + 1):
        quota.acquire()
        try:
            return attempt()
        except HttpError as error:
            delay = retry_delay(error, min(retry, MAX_RATE_RETRIES - 1))
            if delay is not None:
                quota.defer(delay)
            if delay is None or retry >= MAX_RATE_RETRIES:
                raise
            quota.wait(
                delay,
                f"Google Contacts rate limit reached. Retry {retry + 1}/{MAX_RATE_RETRIES}.",
                retry=retry + 1,
            )

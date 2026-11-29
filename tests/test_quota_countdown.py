"""Virtual-time countdown tests; no network calls or real waiting."""

import io
import sys

import pytest

from contacts_cli.api import execute
from contacts_cli.progress import StageProgress
from contacts_cli.quota import PeopleQuota
from contacts_cli.timing import CommandTimer
from tests.test_people_quota import Clock, ScriptedHTTP, rate_error, req


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_countdown_updates_and_preserves_duration(monkeypatch):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=clock.sleep).wait(2.5, "Pacing Google Contacts requests.")
    assert clock.waits == [1, 1, 0.5]
    text = stream.getvalue()
    assert "2.5s remaining" in text
    assert "1.5s remaining" in text
    assert "0.5s remaining" in text
    assert "Quota wait finished" not in text
    assert text.endswith("\r")


def test_redirected_wait_is_single_clean_message(monkeypatch, capsys):
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=clock.sleep).wait(51, "Pacing Google Contacts requests.")
    assert clock.waits == [51]
    text = capsys.readouterr().out
    assert "Waiting 51.0s; Ctrl+C cancels." in text
    assert "\r" not in text and not stream.getvalue()


def test_monotonic_deadline_handles_sleep_overshoot(monkeypatch):
    monkeypatch.setattr(sys, "stderr", Terminal())
    clock = Clock()

    def sleep(seconds):
        clock.sleep(seconds + 0.4)

    PeopleQuota(clock=clock, sleep=sleep).wait(2.5, "Wait.")
    assert clock.now == pytest.approx(2.8)
    assert len(clock.waits) == 2


def test_retry_interruption_cleans_line_without_second_write(monkeypatch):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    http = ScriptedHTTP([rate_error(header="65"), None], clock)

    def interrupt(seconds):
        raise KeyboardInterrupt

    http.contacts_quota.sleep = interrupt
    with pytest.raises(KeyboardInterrupt):
        execute(req(http), write=True)
    assert http.calls == 1
    assert "interrupted" in stream.getvalue()
    assert stream.getvalue().endswith("\n")


def test_nested_stage_and_timer_restored(monkeypatch):
    from contacts_cli.output import ACTIVE_PROGRESS

    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    with CommandTimer(clock=clock) as timer, StageProgress(background=False) as outer:
        outer.start("Reading contact")
        PeopleQuota(clock=clock, sleep=clock.sleep).wait(2, "Wait.")
        assert ACTIVE_PROGRESS.get() is outer
        assert timer.waited == 0
        assert clock.now == 2
        assert outer.thread is None
    assert ACTIVE_PROGRESS.get() is None


def test_terminal_retry_waits_full_retry_after_before_replay(monkeypatch):
    monkeypatch.setattr(sys, "stderr", Terminal())
    clock = Clock()
    http = ScriptedHTTP([rate_error(header="65"), None], clock)
    assert execute(req(http), write=True) == {"saved": True}
    assert http.calls == 2
    assert clock.now == 65
    assert clock.waits == [1] * 65


@pytest.mark.parametrize("seconds", [0, 0.25, 1, 60, 121])
def test_countdown_wait_boundaries(monkeypatch, seconds):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=clock.sleep).wait(seconds, "Wait.")
    assert clock.now == seconds
    assert all(0 < delay <= 1 for delay in clock.waits)
    assert "Quota wait finished" not in stream.getvalue()
    assert stream.getvalue().endswith("\r")


def test_countdown_sleep_failure_restores_progress(monkeypatch):
    from contacts_cli.output import ACTIVE_PROGRESS

    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()

    def fail(seconds):
        raise RuntimeError("sleep failed")

    with pytest.raises(RuntimeError, match="sleep failed"):
        PeopleQuota(clock=clock, sleep=fail).wait(3, "Wait.")
    assert ACTIVE_PROGRESS.get() is None
    assert "failed" in stream.getvalue()
    assert stream.getvalue().endswith("\n")


def test_countdown_has_only_remaining_and_no_completion_lines(monkeypatch):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    with StageProgress(clock=clock, background=False) as outer:
        outer.start("Reading contact details")
        quota = PeopleQuota(clock=clock, sleep=clock.sleep)
        quota.wait(7, "Pacing Google Contacts requests.")
        quota.wait(0.2, "Pacing Google Contacts requests.")
        text = stream.getvalue()
        assert "Quota wait finished" not in text
        wait_lines = [line for line in text.split("\r") if "remaining" in line]
        assert wait_lines and all("elapsed" not in line for line in wait_lines)
        from contacts_cli.progress import SPINNER

        assert all(not any(frame in line for frame in SPINNER) for line in wait_lines)
        assert text.rsplit("\r", 1)[-1].startswith("Reading contact details")
        assert outer.started == 0
        assert any(frame in text.rsplit("\r", 1)[-1] for frame in SPINNER)

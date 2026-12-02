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
    assert text.endswith("Pacing Google Contacts requests: waited 2.5s.\n")


def test_redirected_wait_is_single_clean_message(monkeypatch, capsys):
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=clock.sleep).wait(51, "Pacing Google Contacts requests.")
    assert clock.waits == [51]
    text = capsys.readouterr().out
    assert "Waiting 51s; Ctrl+C cancels." in text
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
    assert "before retry" not in stream.getvalue()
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
    assert stream.getvalue().endswith("\n" if seconds >= 1 else "\r")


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
    assert "waited" not in stream.getvalue()
    assert stream.getvalue().endswith("\n")


def test_countdown_has_only_remaining_and_retains_substantial_wait(monkeypatch):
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
        assert text.count("Pacing Google Contacts requests: waited 7s.") == 1
        assert "waited 0.2s" not in text
        wait_lines = [line for line in text.split("\r") if "remaining" in line]
        assert wait_lines and all("elapsed" not in line for line in wait_lines)
        from contacts_cli.progress import SPINNER

        assert all(not any(frame in line for frame in SPINNER) for line in wait_lines)
        assert text.rsplit("\r", 1)[-1].startswith("Reading contact details")
        assert outer.started == 0
        assert any(frame in text.rsplit("\r", 1)[-1] for frame in SPINNER)


@pytest.mark.parametrize("seconds", [0.25, 0.999, 1, 2.5])
def test_retained_pacing_summary_threshold(monkeypatch, seconds):
    from tests.transcript_capture import screen_text

    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=clock.sleep).wait(seconds, "Pacing Google Contacts requests.")
    text = screen_text(stream.getvalue())
    duration = {0.25: "0.2s", 0.999: "1s", 1: "1s", 2.5: "2.5s"}[seconds]
    expected = f"Pacing Google Contacts requests: waited {duration}."
    assert text.count(expected) == int(seconds >= 1)
    assert "remaining" not in text
    assert clock.now == seconds


def test_retained_retry_summary_identifies_google_and_retry(monkeypatch):
    from tests.transcript_capture import screen_text

    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    http = ScriptedHTTP([rate_error(header="65"), None], clock)
    assert execute(req(http), write=True) == {"saved": True}
    text = screen_text(stream.getvalue())
    assert text.count("Google Contacts rate limit reached: waited 1m 5s before retry 1/3.") == 1
    assert "remaining" not in text
    assert http.calls == 2


def test_retained_summary_uses_actual_elapsed_time(monkeypatch):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=lambda seconds: clock.sleep(seconds + 0.4)).wait(
        2.5, "Pacing Google Contacts requests."
    )
    assert "Pacing Google Contacts requests: waited 2.8s." in stream.getvalue()


def test_retry_summary_is_retained_even_for_short_wait(monkeypatch):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()
    PeopleQuota(clock=clock, sleep=clock.sleep).wait(
        0.25, "Google Contacts rate limit reached. Retry 2/3.", retry=2
    )
    assert stream.getvalue().endswith(
        "Google Contacts rate limit reached: waited 0.2s before retry 2/3.\n"
    )


@pytest.mark.parametrize("retry", [None, 1])
def test_interrupted_countdown_has_no_cancel_instruction(monkeypatch, retry):
    from tests.transcript_capture import screen_text

    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    clock = Clock()

    def interrupt(seconds):
        clock.sleep(0.2)
        raise KeyboardInterrupt

    message = (
        "Pacing Google Contacts requests."
        if retry is None
        else "Google Contacts rate limit reached. Retry 1/3."
    )
    with pytest.raises(KeyboardInterrupt):
        PeopleQuota(clock=clock, sleep=interrupt).wait(30, message, retry=retry)
    assert "Ctrl+C cancels" in stream.getvalue()  # Still shown while waiting.
    visible = screen_text(stream.getvalue())
    assert f"{message.rstrip('.')}: interrupted with 29.8s remaining." in visible
    assert "Ctrl+C cancels" not in visible
    assert "waited" not in visible

"""Readable durations at real presentation boundaries, using virtual time."""

import io
import sys

import pytest

from contacts_cli.progress import StageProgress
from contacts_cli.quota import PeopleQuota
from contacts_cli.timing import CommandTimer


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize(
    "seconds,summary,live",
    [
        (0, "0s", None),
        (2.3, "2.3s", None),
        (60.2, "1m 0.2s", "1m"),
        (62, "1m 2s", "1m 2s"),
        (59.96, "1m", "59s"),
        (62.7, "1m 2.7s", "1m 2s"),
        (282.3, "4m 42.3s", "4m 42s"),
        (3599.96, "1h", "59m 59s"),
        (3723, "1h 2m 3s", "1h 2m 3s"),
        (86400, "24h", "24h"),
    ],
)
def test_active_and_stage_duration_outputs(monkeypatch, seconds, summary, live):
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    now = [0.0]
    with (
        CommandTimer(lambda: now[0]),
        StageProgress(clock=lambda: now[0], background=False) as stage,
    ):
        stage.start("Reading details")
        now[0] = seconds
        stage.tick()
        if live:
            assert f"elapsed {live}" in stream.getvalue()
    text = stream.getvalue()
    assert f"Active time: {summary}" in text
    if seconds >= 10:
        assert f"(took {summary})" in text


@pytest.mark.parametrize("terminal", [True, False])
def test_long_quota_wait_display_preserves_wait(monkeypatch, capsys, terminal):
    stream = Terminal() if terminal else io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    PeopleQuota(clock=lambda: now[0], sleep=sleep).wait(62.7, "Pacing requests.")
    assert now[0] == pytest.approx(62.7)
    if terminal:
        assert "1m 2.7s remaining" in stream.getvalue()
        assert "waited 1m 2.7s." in stream.getvalue()
    else:
        assert "Waiting 1m 2.7s;" in capsys.readouterr().out

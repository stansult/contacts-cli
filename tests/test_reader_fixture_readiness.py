"""Independently verify readiness evidence without relying on a product timeout."""

import io
import runpy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from .test_persistent_reader_probe import WORKER


def test_slow_body_ready_only_after_successful_flush(monkeypatch):
    fixture = runpy.run_path(WORKER[1])
    handler = object.__new__(fixture["Handler"])
    ready = Mock()
    handler.server = SimpleNamespace(ready=ready)
    handler.path = "/slow-body"
    events = []
    handler.send_response = lambda status: events.append(("status", status))
    handler.send_header = lambda key, value: events.append((key, value))
    handler.end_headers = lambda: events.append("headers-ended")

    class Stream(io.BytesIO):
        def flush(self):
            assert self.getvalue() == b"{"
            ready.set.assert_not_called()
            events.append("flushed")

    handler.wfile = Stream()

    def blocked(seconds):
        assert events == [("status", 200), ("Content-Length", "100"), "headers-ended", "flushed"]
        ready.set.assert_called_once_with()

    monkeypatch.setattr(fixture["time"], "sleep", blocked)
    handler.do_GET()


def test_failed_partial_body_flush_never_announces_ready(monkeypatch):
    fixture = runpy.run_path(WORKER[1])
    handler = object.__new__(fixture["Handler"])
    ready = Mock()
    handler.server = SimpleNamespace(ready=ready)
    handler.path = "/slow-body"
    handler.send_response = Mock()
    handler.send_header = Mock()
    handler.end_headers = Mock()
    handler.wfile = Mock()
    handler.wfile.flush.side_effect = OSError("simulated broken connection")
    monkeypatch.setattr(fixture["time"], "sleep", lambda _: pytest.fail("entered stall"))
    with pytest.raises(OSError, match="broken connection"):
        handler.do_GET()
    ready.set.assert_not_called()


@pytest.mark.parametrize("mode", ["dns", "slow-body"])
def test_preparation_protocol_independent_of_reader(mode):
    import json
    import os
    import selectors
    import subprocess
    import time

    process = subprocess.Popen(
        WORKER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    try:
        process.stdin.write(
            (json.dumps({"id": 1, "payload": {"mode": "prepare", "target": mode}}) + "\n").encode()
        )
        process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 5
            wire = b""
            while b"\n" not in wire:
                left = deadline - time.monotonic()
                assert left > 0 and selector.select(left), "fixture did not acknowledge preparation"
                chunk = os.read(process.stdout.fileno(), 4096)
                assert chunk, "fixture exited before acknowledging preparation"
                wire += chunk
            reply = json.loads(wire)
            assert reply == {"id": 1, "result": {"ready": mode}}
            process.stdin.write(b'{"id":2,"payload":{"mode":"run-prepared"}}\n')
            process.stdin.flush()
            assert not selector.select(0.1), "prepared operation returned instead of blocking"
            assert process.poll() is None
    finally:
        process.kill()
        process.communicate(timeout=5)

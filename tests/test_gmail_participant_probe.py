"""Isolated probe bounds and real client request shapes, using only a fake HTTP transport."""

import io
import json
import os
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from googleapiclient.discovery import build

from contacts_cli.discovery_requests import message_request, page_request
from contacts_cli.errors import SyncError
from contacts_cli.participants import DiscoverySettings
from scripts.probes import gmail_participants as probe

from .participant_fixture import FakeDiscoveryHTTP


@pytest.fixture
def probe_api():
    http = FakeDiscoveryHTTP()
    gmail = build("gmail", "v1", http=http, static_discovery=True, cache_discovery=False)
    closed = []
    return SimpleNamespace(gmail=gmail, close=lambda: closed.append(True)), http, closed


def test_preview_does_not_connect(monkeypatch, capsys):
    monkeypatch.setattr(probe, "connect", lambda *_: pytest.fail("unauthorized account access"))
    assert probe.main(["--search", "from:example.com"]) == 0
    assert "Offline preview only" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--search", ""],
        ["--search", "hi", "--max-messages", "6"],
        ["--search", "hi", "--max-pages", "3"],
        ["--thread", "some-url"],
    ],
)
def test_invalid_probe_input_before_connect(args, monkeypatch):
    monkeypatch.setattr(probe, "connect", lambda *_: pytest.fail("invalid input connected"))
    with pytest.raises(SystemExit):
        probe.main(args)


def test_fixture_independently_rejects_body_reads_and_mutations(probe_api):
    api, http, _ = probe_api
    request = message_request(api.gmail, "m1")
    valid = request.execute(num_retries=0)
    assert valid["id"] == "m1" and valid["payload"]["headers"][1]["name"] == "To"
    with pytest.raises(AssertionError):
        http.request(request.uri.replace("format=metadata", "format=full"))
    with pytest.raises(AssertionError):
        http.request(request.uri, method="POST", body="{}")
    with pytest.raises(AssertionError):
        http.request("https://people.googleapis.com/v1/people/c123")


@pytest.mark.parametrize("mode", ["query", "label"])
def test_probe_bounds_and_complete_header_request_shape(probe_api, mode):
    api, http, _ = probe_api
    kwargs = (
        {"query": http.source.data["query"]} if mode == "query" else {"label": "Example/People"}
    )

    def perform(stage, request):
        return request.execute(num_retries=0)

    result = probe.run_probe(api, perform, max_messages=3, max_pages=2, **kwargs)
    assert result["pages"] == 2 and result["headers_read"] == 3
    assert result["listed_ids"] == 4  # Repeated m2 is deduplicated.
    assert result["metadata_verified"] and result["sample_only"]
    assert "owner@example.com" not in json.dumps(result)
    participants = [p["email"] for msg in result["messages"] for p in msg["participants"]]
    assert "john@example.com" in participants  # Cc, not merely From.
    lists = [uri for uri in http.calls if urlsplit(uri).path.endswith("/messages")]
    headers = [uri for uri in http.calls if "/messages/" in urlsplit(uri).path]
    assert len(lists) == 2 and len(headers) == 3
    for uri in headers:
        query = parse_qs(urlsplit(uri).query)
        assert query["format"] == ["metadata"]
        assert query["metadataHeaders"] == ["From", "To", "Cc"]
        assert query["fields"] == ["id,payload(headers(name,value))"]


def test_request_uses_original_query_without_sender_pruning(probe_api):
    api, http, _ = probe_api
    config = DiscoverySettings(
        http.source.account,
        tuple(http.source.data["own_addresses"]),
        query=http.source.data["query"],
        exclusions=("jane@example.com",),
    )
    request = page_request(api.gmail, config, "page2")
    params = parse_qs(urlsplit(request.uri).query)
    assert params["q"] == [config.query]
    assert params["pageToken"] == ["page2"]
    assert params["includeSpamTrash"] == ["true"]
    assert params["fields"] == ["messages(id),nextPageToken,resultSizeEstimate"]


def test_no_results_is_not_claimed_header_verification(probe_api):
    api, http, _ = probe_api
    http.source.pages = {"": {"resultSizeEstimate": 0}}
    result = probe.run_probe(
        api, lambda stage, request: request.execute(num_retries=0), query=http.source.data["query"]
    )
    assert not result["metadata_verified"] and result["headers_read"] == 0


def test_live_flag_uses_only_fake_transport_and_private_exclusive_log(
    probe_api, tmp_path, monkeypatch
):
    api, http, closed = probe_api
    monkeypatch.setattr(probe, "connect", lambda *_: api)
    path = tmp_path / "evidence.jsonl"
    args = ["--search", http.source.data["query"], "--run", "--log", str(path)]
    assert probe.main(args) == 0
    assert closed == [True]
    assert os.stat(path).st_mode & 0o777 == 0o600
    records = [json.loads(x) for x in path.read_text().splitlines()]
    assert records[-1]["result"]["headers_read"] == 2
    original = path.read_bytes()
    monkeypatch.setattr(probe, "connect", lambda *_: pytest.fail("existing log allowed connection"))
    assert probe.main(args) == 1
    assert path.read_bytes() == original


def test_timeout_budget_and_zero_retries(monkeypatch):
    now, alarms, retries = [0], [], []
    monkeypatch.setattr(probe.signal, "setitimer", lambda _, seconds: alarms.append(seconds))
    log = io.StringIO()
    runner = probe.EvidenceRunner(log, clock=lambda: now[0])
    request = SimpleNamespace(
        method="GET",
        http=object(),
        methodId="gmail.users.messages.get",
        execute=lambda **kwargs: retries.append(kwargs) or {},
    )
    now[0] = 51
    assert runner.perform("headers", request) == {}
    assert alarms == [9, 0] and retries == [{"num_retries": 0}]
    now[0] = 60
    with pytest.raises(TimeoutError):
        runner.perform("headers", request)
    assert len(retries) == 1


def test_probe_does_not_retry_failures_and_records_evidence(monkeypatch):
    monkeypatch.setattr(probe.signal, "setitimer", lambda *_: None)
    log, attempts = io.StringIO(), []
    runner = probe.EvidenceRunner(log)

    def fail():
        attempts.append(True)
        raise TimeoutError("synthetic timeout")

    with pytest.raises(TimeoutError):
        runner.call("headers", fail)
    assert attempts == [True]
    assert json.loads(log.getvalue())["error"] == "TimeoutError"


def test_mutation_rejected_before_execute():
    runner = probe.EvidenceRunner(io.StringIO())
    with pytest.raises(SyncError, match="GET"):
        runner.perform(
            "bad", SimpleNamespace(method="POST", execute=lambda **_: pytest.fail("write"))
        )

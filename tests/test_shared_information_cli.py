"""CLI preflight and model reads share existing independently validated API fixtures."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from contacts_cli import cli
from contacts_cli.duplicate import READ_FIELDS
from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.test_collect_contact_flow import partial_scan
from tests.test_scan_picker import terminal
from tests.test_shared_information import source
from tests.transcript_capture import screen_text

discovery_api = fixture_discovery_api


@pytest.mark.parametrize(
    "args",
    [
        ["--list-scans", "--shared-from", "c123"],
        ["--delete-scan", "a" * 32, "--shared-file", "missing.json"],
        ["--search", "x", "--shared-file", "missing.json"],
        ["--search", "x", "--shared-from", " "],
        ["--search", "x", "--shared-from", "c123", "--shared-file", "missing.json"],
        ["--search", "x", "--shared-from", "c123", "--shared-from", "c456"],
    ],
)
def test_bad_shared_input_before_account_or_store(args, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    terminal(monkeypatch, [])
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("invalid input connected"))
    try:
        code = cli.main(["collect-contact", *args])
    except SystemExit as error:
        code = error.code
    assert code in {1, 2}
    assert not Path(".contacts-cli/scans/discovery.sqlite3").exists()


@pytest.mark.parametrize(
    "option,value", [("--shared-file", "missing.json"), ("--shared-from", "c123")]
)
def test_shared_review_requires_terminal_before_connect(option, value, monkeypatch):
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("redirected shared input connected"))
    assert cli.main(["collect-contact", "--search", "x", option, value]) == 1


def test_file_partial_review_does_not_read_messages_or_change_checkpoint(
    discovery_api, monkeypatch, tmp_path
):
    api, http, _ = discovery_api
    store, scan, before = partial_scan(http)
    path = tmp_path / "shared.json"
    path.write_text(json.dumps(source()))
    stream, replies = terminal(monkeypatch, ["r", "2", "s", "3", "none", "q"])
    assert cli.main(["collect-contact", "--resume", scan, "--shared-file", str(path)]) == 0
    replies.assert_finished()
    assert len(http.calls) == 1 and not api.write_started
    with store.session(scan, http.source.account) as session:
        assert (
            session.snapshot(),
            session.candidates(),
            session.warnings(),
            session.outcomes(),
        ) == before
    assert "Recipients: none" in screen_text(stream.getvalue())


@pytest.mark.parametrize("cancel_early", [True, False])
def test_model_is_read_only_and_lazy(discovery_api, api, server, monkeypatch, cancel_early):
    discovery, http, _ = discovery_api
    api.gmail = discovery.gmail
    server.person.update(source())
    original = deepcopy(server.person)
    monkeypatch.setattr(cli, "connect", lambda _: api)
    replies_list = ["q"] if cancel_early else ["2", "s", "all", "", "all", "q"]
    stream, replies = terminal(monkeypatch, replies_list)
    assert (
        cli.main(
            ["collect-contact", "--search", http.source.data["query"], "--shared-from", "c123"]
        )
        == 0
    )
    replies.assert_finished()
    reads = [c for c in server.calls if c[1].endswith("people:batchGet")]
    assert len(reads) == (0 if cancel_early else 1)
    if reads:
        assert reads[0][2]["personFields"] == [READ_FIELDS]
        assert reads[0][2]["sources"] == ["READ_SOURCE_TYPE_CONTACT"]
    assert server.writes == 0 and server.person == original
    if not cancel_early:
        final = screen_text(stream.getvalue()).split("Shared information for 1 proposed contact:")[
            1
        ]
        assert "+1 202-555-0142 ext. 42" in final
        assert "Manager" not in final


def test_model_ambiguity_uses_explicit_choice(discovery_api, api, server, monkeypatch):
    discovery, http, _ = discovery_api
    api.gmail = discovery.gmail
    server.person["names"] = [{"displayName": "Model Example"}]
    other = deepcopy(server.person)
    other["resourceName"] = "people/c456"
    other["metadata"]["sources"][0]["id"] = "456"
    for values in other.values():
        if isinstance(values, list):
            for entry in values:
                origin = entry.get("metadata", {}).get("source")
                if origin:
                    origin["id"] = "456"
    other["organizations"] = [{"name": "Chosen Company"}]
    server.created["people/c456"] = other
    monkeypatch.setattr(cli, "connect", lambda _: api)
    # Sort places the first contact before the second by the shared identity formatter.
    stream, replies = terminal(monkeypatch, ["2", "s", "2", "all", "", "q"])
    code = cli.main(
        ["collect-contact", "--search", http.source.data["query"], "--shared-from", "Model Example"]
    )
    assert code == 0, screen_text(stream.getvalue())
    replies.assert_finished()
    assert "Multiple contacts match" in screen_text(stream.getvalue())
    reads = [c for c in server.calls if c[1].endswith("people:batchGet")]
    assert reads[0][2]["resourceNames"] == ["people/c456"]
    assert server.writes == 0


def test_cancel_model_ambiguity_does_not_read_details(discovery_api, api, server, monkeypatch):
    discovery, http, _ = discovery_api
    api.gmail = discovery.gmail
    first = deepcopy(server.person)
    first["names"] = [{"displayName": "Model Example"}]
    second = deepcopy(first)
    second["resourceName"] = "people/c456"
    server.connections = [first, second]
    monkeypatch.setattr(cli, "connect", lambda _: api)
    stream, replies = terminal(monkeypatch, ["2", "s", "q"])
    assert (
        cli.main(
            [
                "collect-contact",
                "--search",
                http.source.data["query"],
                "--shared-from",
                "Model Example",
            ]
        )
        == 0
    )
    replies.assert_finished()
    assert "Multiple contacts match" in screen_text(stream.getvalue())
    assert not any(c[1].endswith("people:batchGet") for c in server.calls)
    assert server.writes == 0


def test_invalid_shared_field_fails_before_discovery(monkeypatch, tmp_path):
    terminal(monkeypatch, [])
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"names": [{"givenName": "Not shared"}]}))
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("invalid shared field connected"))
    assert cli.main(["collect-contact", "--search", "x", "--shared-file", str(path)]) == 1


def test_missing_model_reports_failure_without_writes(discovery_api, api, server, monkeypatch):
    discovery, http, _ = discovery_api
    api.gmail = discovery.gmail
    closed = []
    original_close = api.close
    monkeypatch.setattr(api, "close", lambda: (closed.append(True), original_close()))
    monkeypatch.setattr(cli, "connect", lambda _: api)
    stream, replies = terminal(monkeypatch, ["2", "s"])
    assert (
        cli.main(
            ["collect-contact", "--search", http.source.data["query"], "--shared-from", "c999"]
        )
        == 1
    )
    replies.assert_finished()
    assert "Error:" in screen_text(stream.getvalue())
    assert server.writes == 0 and closed == [True]


def test_shared_source_options_are_in_help(capsys):
    with pytest.raises(SystemExit) as result:
        cli.main(["collect-contact", "--help"])
    assert result.value.code == 0
    text = capsys.readouterr().out
    assert "--shared-file PATH" in text and "--shared-from CONTACT" in text

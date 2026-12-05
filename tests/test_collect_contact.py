"""Real CLI routing through an independently checked, metadata-only HTTP fixture."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from googleapiclient.discovery import build

from contacts_cli import cli
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.participants import DiscoverySettings

from .participant_fixture import FakeDiscoveryHTTP


@pytest.fixture
def discovery_api(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    http = FakeDiscoveryHTTP()
    api = SimpleNamespace(
        gmail=build("gmail", "v1", http=http, static_discovery=True, cache_discovery=False),
        write_started=False,
    )
    closed = []
    api.close = lambda: closed.append(True)
    monkeypatch.setattr(cli, "connect", lambda _: api)
    return api, http, closed


@pytest.mark.parametrize("source", ["search", "label"])
def test_cli_discovery_then_resume_uses_saved_queue_without_contact_access(
    discovery_api, capsys, source
):
    _, http, closed = discovery_api
    value = http.source.data["query"] if source == "search" else "Example/People"
    assert cli.main(["collect-contact", "--" + source, value]) == 0
    output = capsys.readouterr().out
    assert "Discovered participants: 7 candidates" in output
    assert "John Smith" in output
    assert "Discovery saved." in output
    store = DiscoveryStore()
    rows = store.list_scans()
    assert len(rows) == 1
    old_calls = len(http.calls)
    assert cli.main(["collect-contact", "--resume", rows[0]["id"]]) == 0
    # Verifies account again, but neither re-lists nor re-reads completed messages.
    assert len(http.calls) == old_calls + 1
    assert closed == [True, True]


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--search", ""],
        ["--label", " "],
        ["--search", "x", "--label", "x"],
        ["--resume", "invalid"],
        ["--resume", "0" * 32, "--exclude", "x@example.com"],
        ["--list-scans", "--allow-large-scan"],
        ["--label", "Example", "--exclude-other"],
        ["--search", "cc:Jane", "--exclude-other"],
        ["--list-scans", "--apply"],
        ["--search", "x", "--search", "y"],
    ],
)
def test_bad_input_does_not_connect(args, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("invalid input connected"))
    try:
        result = cli.main(["collect-contact", *args])
    except SystemExit as error:
        result = error.code
    assert result in {1, 2}
    assert not Path(".contacts-cli/scans/discovery.sqlite3").exists()


def test_empty_scan_list_is_local_and_does_not_create_store(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("local list connected"))
    assert cli.main(["collect-contact", "--list-scans"]) == 0
    assert "No saved discovery scans" in capsys.readouterr().out
    assert not Path(".contacts-cli/scans").exists()


def test_delete_requires_confirmation_and_never_connects(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    store = DiscoveryStore()
    scan = store.create(
        DiscoverySettings("owner@example.com", ("owner@example.com",), query="example")
    )
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("local deletion connected"))
    assert cli.main(["collect-contact", "--delete-scan", scan]) == 0  # redirected: no confirmation
    assert len(store.list_scans()) == 1
    from contacts_cli import collect_contact

    monkeypatch.setattr(collect_contact, "is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: "y")
    assert cli.main(["collect-contact", "--delete-scan", scan]) == 0
    assert not store.list_scans()
    assert "Google data was not changed" in capsys.readouterr().out


def test_resume_wrong_account_refuses_message_reads(discovery_api, capsys):
    _, http, _ = discovery_api
    store = DiscoveryStore()
    scan = store.create(
        DiscoverySettings("different@example.com", ("different@example.com",), query="example")
    )
    assert cli.main(["collect-contact", "--resume", scan]) == 1
    assert len(http.calls) == 1
    assert "different Gmail account" in capsys.readouterr().err


def test_missing_exclusion_file_is_rejected_before_authorization(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("file error connected"))
    assert cli.main(["collect-contact", "--search", "x", "--exclude-file", "absent.txt"]) == 1


def test_noninteractive_large_scan_checkpoints_before_headers(discovery_api, capsys, monkeypatch):
    _, http, _ = discovery_api
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    query = http.source.data["query"]
    assert cli.main(["collect-contact", "--search", query]) == 1
    assert not any("/messages/" in call for call in http.calls)
    scan = DiscoveryStore().list_scans()[0]["id"]
    assert cli.main(["collect-contact", "--resume", scan, "--allow-large-scan"]) == 0
    assert "Discovered participants" in capsys.readouterr().out


def test_saved_exclusions_are_used_after_input_file_changes(
    discovery_api, tmp_path, capsys, monkeypatch
):
    _, http, _ = discovery_api
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    path = tmp_path / "exclude.txt"
    path.write_text("john@example.com\n")
    assert (
        cli.main(
            ["collect-contact", "--search", http.source.data["query"], "--exclude-file", str(path)]
        )
        == 1
    )
    path.unlink()
    scan = DiscoveryStore().list_scans()[0]["id"]
    assert cli.main(["collect-contact", "--resume", scan, "--allow-large-scan"]) == 0
    with DiscoveryStore().session(scan, http.source.account) as session:
        assert "john@example.com" not in {x["email"] for x in session.candidates()}


def test_criteria_visible_before_first_page(discovery_api, capsys):
    _, http, _ = discovery_api
    assert (
        cli.main(["collect-contact", "--search", http.source.data["query"], "--exclude-other"]) == 0
    )
    output = capsys.readouterr().out
    assert "Allowed domains (including subdomains): example.com" in output
    assert output.index("Allowed domains") < output.index("Matching messages listed")


def test_read_error_reports_correct_custom_store_resume_command(
    discovery_api, monkeypatch, tmp_path, capsys
):
    _, http, closed = discovery_api
    from contacts_cli import gmail_discovery
    from contacts_cli.errors import SyncError

    original = gmail_discovery.GmailParticipantSource.read_message

    def fail(self, message_id):
        raise SyncError("synthetic read failure")

    monkeypatch.setattr(gmail_discovery.GmailParticipantSource, "read_message", fail)
    path = tmp_path / "custom store.sqlite3"
    assert (
        cli.main(
            ["collect-contact", "--search", http.source.data["query"], "--scan-store", str(path)]
        )
        == 1
    )
    output = capsys.readouterr().out
    assert "--scan-store" in output and str(path) in output
    scan = DiscoveryStore(path).list_scans()[0]["id"]
    monkeypatch.setattr(gmail_discovery.GmailParticipantSource, "read_message", original)
    assert cli.main(["collect-contact", "--resume", scan, "--scan-store", str(path)]) == 0
    assert closed == [True, True]


def test_label_resume_keeps_saved_id_without_resolving_name_again(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    assert cli.main(["collect-contact", "--label", "Example/People"]) == 1
    scan = DiscoveryStore().list_scans()[0]["id"]
    start = len(http.calls)
    assert cli.main(["collect-contact", "--resume", scan, "--allow-large-scan"]) == 0
    assert not any("/labels?" in call for call in http.calls[start:])
    assert any("labelIds=Label_1" in call for call in http.calls)
    assert not any("/messages?" in call for call in http.calls[start:])


def test_unknown_label_is_not_a_successful_empty_scan(discovery_api, capsys):
    assert cli.main(["collect-contact", "--label", "Absent"]) == 1
    assert "exact" in capsys.readouterr().err
    assert DiscoveryStore().list_scans() == []


def test_header_omissions_are_visible_and_return_nonzero(discovery_api, capsys):
    _, http, _ = discovery_api
    http.source.messages["m2"]["payload"]["headers"][0]["value"] = "broken"
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 1
    out = capsys.readouterr().out
    assert "Discovery omissions" in out and "From:" in out
    assert "Participants from incomplete discovery" in out
    assert "John Smith" in out


def test_noninteractive_interrupt_keeps_checkpoint_and_closes_api(discovery_api, monkeypatch):
    _, http, closed = discovery_api
    from contacts_cli import gmail_discovery

    def interrupt(self, message_id):
        raise KeyboardInterrupt

    monkeypatch.setattr(gmail_discovery.GmailParticipantSource, "read_message", interrupt)
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 130
    scan = DiscoveryStore().list_scans()[0]["id"]
    with DiscoveryStore().session(scan, http.source.account) as session:
        assert session.pending() == "m1"
    assert closed == [True]


def test_resume_active_scan_rejected_without_message_reads(discovery_api):
    _, http, _ = discovery_api
    store = DiscoveryStore()
    settings = DiscoverySettings(
        http.source.account,
        tuple(http.source.data["own_addresses"]),
        query=http.source.data["query"],
    )
    scan = store.create(settings)
    with store.session(scan, settings.account):
        assert cli.main(["collect-contact", "--resume", scan]) == 1
    assert len(http.calls) == 1  # account validation only, no discovery


def test_list_scan_shows_identity_source_and_progress_without_google(
    discovery_api, monkeypatch, capsys
):
    _, http, _ = discovery_api
    monkeypatch.setattr("contacts_cli.participant_discovery.LARGE_SCAN_MESSAGES", 3)
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 1
    capsys.readouterr()
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("local scan listing connected"))
    assert cli.main(["collect-contact", "--list-scans"]) == 0
    out = capsys.readouterr().out
    assert "owner@example.com" in out and "incomplete" in out
    assert "0 messages inspected; 0 candidates" in out
    assert http.source.data["query"] in out


def test_second_interrupt_exits_and_releases_scan_lock(discovery_api, monkeypatch):
    _, http, closed = discovery_api
    from contacts_cli import discovery_ui, gmail_discovery

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(gmail_discovery.GmailParticipantSource, "read_message", interrupt)
    monkeypatch.setattr(discovery_ui, "_choice", interrupt)
    import sys

    for stream in (sys.stdin, sys.stdout, sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 130
    scan = DiscoveryStore().list_scans()[0]["id"]
    with DiscoveryStore().session(scan, http.source.account) as session:
        assert session.pending() == "m1"
    assert closed == [True]


@pytest.mark.parametrize(
    "mode,expected", [("success", 0), ("failure", 1), ("interrupt", 130), ("storage", 0)]
)
def test_collection_diagnostic_lifecycle(discovery_api, monkeypatch, tmp_path, mode, expected):
    import json

    from contacts_cli import error_logs
    from contacts_cli.metrics import ACTIVE, default_path

    _, http, closed = discovery_api
    original = http.request
    attempts = []

    def request(*args, **kwargs):
        attempts.append(True)
        if mode != "storage":
            paths = list(error_logs.log_directory().glob("run-*.jsonl"))
            rows = [json.loads(line) for line in paths[0].read_text().splitlines()]
            assert rows[-1]["event"] == "attempt_start"
        if mode == "failure":
            raise ValueError("Synthetic transport failure")
        if mode == "interrupt":
            raise KeyboardInterrupt
        return original(*args, **kwargs)

    monkeypatch.setattr(http, "request", request)
    if mode == "storage":
        blocked = tmp_path / "blocked"
        blocked.write_text("file")
        monkeypatch.setenv("CONTACTS_CLI_ERROR_LOG_DIR", str(blocked))
    assert (
        cli.main(["collect-contact", "--search", http.source.data["query"], "--diagnostics"])
        == expected
    )
    assert attempts
    if mode != "storage":
        path = next(error_logs.log_directory().glob("run-*.jsonl"))
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert rows[-1]["event"] == "command_exit"
        assert rows[-1]["exit_code"] == expected
    assert error_logs.TRACE.get() is None and ACTIVE.get() is None
    assert not default_path().exists()

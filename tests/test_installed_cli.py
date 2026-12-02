"""Run the real entry point outside the checkout with synthetic files only."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CASES = json.loads((Path(__file__).parent / "fixtures/auth-errors.json").read_text())


@pytest.fixture
def guarded_cli(tmp_path, request):
    executable = Path(
        request.config.getoption("--installed-cli") or Path(sys.executable).parent / "contacts-cli"
    )
    assert executable.is_file(), executable
    guard = tmp_path / "guard"
    guard.mkdir()
    (guard / "sitecustomize.py").write_text(
        Path(__file__).with_name("subprocess_guard.py").read_text()
    )
    log = tmp_path / "guard.log"
    env = dict(os.environ, PYTHONPATH=str(guard), CONTACTS_CLI_GUARD_LOG=str(log))

    def run(args, *, python=False):
        command = [str(executable.parent / "python")] if python else [str(executable)]
        result = subprocess.run(
            command + args,
            cwd=tmp_path,
            env=env,
            input="",
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert log.is_file(), "Subprocess guard did not load"
        return result, log.read_text()

    return run


@pytest.mark.parametrize(
    "code",
    ["import socket; socket.socket()", "import webbrowser; webbrowser.open('https://example.com')"],
)
def test_subprocess_guard_contract(guarded_cli, code):
    result, log = guarded_cli(["-c", code], python=True)
    assert result.returncode != 0
    assert "External action blocked" in result.stderr
    assert log == "guard ready\nblocked external action\n"


@pytest.mark.parametrize(
    "command",
    [
        [],
        ["list-contact"],
        ["format-phone"],
        ["add-phone"],
        ["remove-phone"],
        ["authorize"],
        ["collect-email"],
        ["collect-contact"],
        ["sender-sync"],
        ["duplicate"],
        ["add-custom-field"],
        ["remove-custom-field"],
    ],
)
def test_installed_help(guarded_cli, command):
    result, log = guarded_cli(command + ["--help"])
    assert result.returncode == 0
    assert "usage: contacts-cli" in result.stdout
    if not command or command[0] in {"collect-email", "sender-sync"}:
        assert "collect-email" in result.stdout
        assert "sender-sync" not in result.stdout
    assert log == "guard ready\n"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["case"])
def test_authorization_file_errors(guarded_cli, tmp_path, case):
    client, token = tmp_path / "client.json", tmp_path / "token.json"
    target = client if case["file"] == "client" else token
    if case["content"] is not None:
        target.write_text(case["content"])
    args = [case["command"], "--token", str(token)]
    if case["command"] == "authorize":
        args += ["--credentials", str(client)]
    else:
        args += ["--contact", "people/c123"]
        if case["command"] == "collect-email":
            args += ["--label", "Example/Delivery"]
    result, log = guarded_cli(args)
    assert result.returncode == 1, result.stderr
    assert case["message"] in result.stderr
    assert "Traceback" not in result.stderr
    assert "Authorize now in your browser?" not in result.stderr
    assert log == "guard ready\n"
    if case["file"] == "token" and case["content"] is not None:
        assert token.read_text() == case["content"]
    else:
        assert not token.exists()


def test_installed_persistent_worker_rejects_write_without_network(guarded_cli):
    code = (
        "from contacts_cli.persistent_reader import PersistentReader; "
        "reader = PersistentReader(); "
        "result = reader.request({'action': 'read', 'method': 'PATCH', 'headers': {}}); "
        "assert result['error']['kind'] == 'read'; "
        "assert reader.process is None; reader.close()"
    )
    result, log = guarded_cli(["-c", code], python=True)
    assert result.returncode == 0, result.stderr
    assert "blocked external action" not in log
    assert log.count("guard ready") == 2  # Both installed parent and worker load the guard.


def test_installed_phone_formatter(guarded_cli):
    code = (
        "from contacts_cli.phone_format import formatted_phone; "
        "assert formatted_phone({'value': '+442079460018 x0042'}) == "
        "('+44 20 7946 0018 ext. 0042', None)"
    )
    result, log = guarded_cli(["-c", code], python=True)
    assert result.returncode == 0, result.stderr
    assert log == "guard ready\n"


def test_installed_phone_edit_inputs(guarded_cli):
    code = (
        "from contacts_cli.phone_inputs import phone_inputs; "
        "from contacts_cli.phone_addition import PhoneChange; "
        "assert phone_inputs(['+12025550142 - work'], [], remove=False)[0][:2] == "
        "('+12025550142', 'work')"
    )
    result, log = guarded_cli(["-c", code], python=True)
    assert result.returncode == 0, result.stderr
    assert log == "guard ready\n"


def test_installed_generic_field_modules_are_available_without_network(guarded_cli):
    code = (
        "from contacts_cli.field_inputs import EDIT_FIELDS; "
        "from contacts_cli.field_edit import selector_matches; "
        "from contacts_cli.field_change_groups import conflict_fingerprint; "
        "from contacts_cli.shared_changes import SharedChange, group_view; "
        "assert group_view([SharedChange(1, 1, 'Example', ('urls',), 'Websites', {})])[1] == [(1, 'Example')]; "
        "assert len(EDIT_FIELDS) == 11 and 'userDefined' in EDIT_FIELDS and 'emailAddresses' in EDIT_FIELDS; "
        "from contacts_cli.field_values import merge_values; "
        "assert merge_values({}, {'userDefined': [{'key': 'Status', 'value': 'Active'}]})[0] "
        "== {'userDefined': [{'key': 'Status', 'value': 'Active'}]}; "
        "assert selector_matches('organizations', {'name': 'example'}, {'name': 'Example'})"
    )
    result, log = guarded_cli(["-c", code], python=True)
    assert result.returncode == 0, result.stderr
    assert log == "guard ready\n"


def test_installed_removal_module_without_network(guarded_cli):
    result, log = guarded_cli(
        [
            "-c",
            "from contacts_cli.contact_removal import TRASH_URL; assert TRASH_URL == 'https://contacts.google.com/trash'",
        ],
        python=True,
    )
    assert result.returncode == 0, result.stderr
    assert log == "guard ready\n"


def test_installed_persistent_budget_uses_shared_local_file(guarded_cli):
    result, log = guarded_cli(
        [
            "-c",
            "from pathlib import Path; from contacts_cli.quota_state import PersistentBudget; "
            'p=Path("budget.sqlite3"); a=PersistentBudget(p,clock=lambda:100.0); '
            "assert all(a.reserve()==0 for _ in range(80)); "
            "assert PersistentBudget(p,clock=lambda:110.0).reserve()==50",
        ],
        python=True,
    )
    assert result.returncode == 0, result.stderr
    assert log == "guard ready\n"


def test_installed_discovery_local_scan_management(guarded_cli):
    result, log = guarded_cli(["collect-contact", "--list-scans"])
    assert result.returncode == 0
    assert "No saved discovery scans" in result.stdout
    assert log == "guard ready\n"

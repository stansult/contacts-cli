"""Batch phone cleanup preserves occurrence identity and contact boundaries."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup
from .test_phone_edit import phones


def prepare(api, server, monkeypatch, answers=None):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["phoneNumbers"] = phones()
    return other, baseline


def test_file_and_inline_targets(api, server, monkeypatch, tmp_path):
    other, baseline = prepare(api, server, monkeypatch)
    before = deepcopy(server.person)
    path = tmp_path / "contacts.txt"
    path.write_text("\ufeff# contacts\nc123\nc456\n")
    assert (
        cli.main(
            [
                "remove-phone",
                "--contact",
                "c123",
                "--contact-file",
                str(path),
                "--duplicates",
                "--apply",
            ]
        )
        == 0
    )
    for person in (server.person, other):
        assert person["phoneNumbers"] == [phones()[i] for i in (1, 3, 4)]
    assert server.person["emailAddresses"] == before["emailAddresses"]
    assert server.writes == baseline + 2


def test_partial_selection(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch, ["3", "y"])
    before = deepcopy(server.person)
    assert cli.main(["remove-phone", "--contact", "c123", "--contact", "c456", "--duplicates"]) == 0
    assert server.person == before
    assert other["phoneNumbers"] == phones()[1:]
    assert server.writes == baseline + 1


@pytest.mark.parametrize("interactive", [True, False])
@pytest.mark.parametrize("apply", [True, False])
def test_no_duplicates_no_viewer(api, server, monkeypatch, capsys, interactive, apply):
    other, baseline = prepare(api, server, monkeypatch, [] if interactive else None)
    for person in (server.person, other):
        person["phoneNumbers"] = [{"value": "+12025550142"}]
    argv = ["remove-phone", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("all-clear must not prompt"))
    assert cli.main([*argv, "--duplicates", *(["--apply"] if apply else [])]) == 0
    out = capsys.readouterr().out
    assert "No duplicate phone entries found across 12 contacts; no changes made." in out
    assert "View full" not in out and "Proposed" not in out and "Jane Example" not in out
    assert server.writes == baseline


@pytest.mark.parametrize(
    "kind,code,continues",
    [
        ("stale", 1, True),
        ("rejection", 1, True),
        ("content", 3, True),
        ("readback", 3, False),
        ("uncertain", 3, False),
        ("auth", 1, False),
        ("interrupt", 130, False),
    ],
)
def test_failure_policy_real_save(api, server, monkeypatch, capsys, kind, code, continues):
    from contacts_cli.errors import ContactFailure, SyncError, WriteUnverified

    other, baseline = prepare(api, server, monkeypatch)
    real_apply, real_get, real_write = api.apply_field_change, api.get_contact, api.write
    started = False
    wrote = False

    def apply(person, body, verify, field):
        nonlocal started
        started = True
        if person["resourceName"] == "people/c123":
            if kind == "stale":
                server.person["phoneNumbers"].append({"value": "+12025550999"})
            elif kind == "rejection":
                raise ContactFailure("explicit rejection")
            elif kind == "uncertain":
                raise WriteUnverified("unknown write outcome")
            elif kind == "auth":
                raise SyncError("authorization failed")
        return real_apply(person, body, verify, field)

    def write(*args, **kwargs):
        nonlocal wrote
        result = real_write(*args, **kwargs)
        if not wrote:
            wrote = True
            if kind == "content":
                result["phoneNumbers"] = []
            if kind == "interrupt":
                raise KeyboardInterrupt()
        return result

    def get(resource, *args, **kwargs):
        if started and wrote and resource == "people/c123" and kind == "readback":
            raise SyncError("readback connection failed")
        return real_get(resource, *args, **kwargs)

    monkeypatch.setattr(api, "apply_field_change", apply)
    monkeypatch.setattr(api, "get_contact", get)
    monkeypatch.setattr(api, "write", write)
    assert (
        cli.main(
            ["remove-phone", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == code
    )
    assert len(other["phoneNumbers"]) == (3 if continues else 5)
    output = capsys.readouterr().out
    assert ("1 not attempted" in output) is (not continues)
    assert "0 not attempted" not in output
    if kind == "stale":
        assert server.person["phoneNumbers"][-1]["value"] == "+12025550999"
        assert server.writes == baseline + 1
    if kind == "interrupt":
        assert "1 unverified" in output


@pytest.mark.parametrize("answers", [["q"], ["all", "n", "q"], ["5", "q"]])
def test_cancel_and_kept_rejection(api, server, monkeypatch, answers, capsys):
    _, baseline = prepare(api, server, monkeypatch, answers)
    assert cli.main(["remove-phone", "--name", "Example", "--duplicates"]) == 0
    assert server.writes == baseline
    if answers[0] == "5":
        assert "Use only item numbers from this list." in capsys.readouterr().out


def test_preview_and_contact_local_identity(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch)
    values = [
        {"value": "+12025550142"},
        {"value": "2025550142"},
        {"value": "+12025550142 x42"},
        {"value": "+12025550142 x43"},
        {"value": "CALL-ME"},
        {"value": "CALL-ME"},
        {"value": "123 x42", "canonicalForm": "+123 x43"},
    ]
    for person in (server.person, other):
        person["phoneNumbers"] = deepcopy(values)
    assert cli.main(["remove-phone", "--name", "Example", "--duplicates", "--apply"]) == 0
    assert other["phoneNumbers"] == server.person["phoneNumbers"] == values
    assert server.writes == baseline
    assert "No duplicate phone entries found across 2 contacts" in capsys.readouterr().out


def test_redirected_preview(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch)
    assert cli.main(["remove-phone", "--name", "Example", "--duplicates"]) == 0
    out = capsys.readouterr().out
    assert "4 phone entries across 2 contacts" in out
    assert "Preview only" in out
    assert server.writes == baseline


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "q", "12", "y"]])
def test_long_list_selection(api, server, monkeypatch, answers, capsys):
    other, baseline = prepare(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["phoneNumbers"] = [{"value": "123"}, {"value": "123"}]
    argv = ["remove-phone", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    assert cli.main([*argv, "--duplicates"]) == 0
    assert len(server.created["people/c1009"]["phoneNumbers"]) == 1
    assert len(server.person["phoneNumbers"]) == len(other["phoneNumbers"]) == 2
    assert server.writes == baseline + 1
    assert "12. 123" in capsys.readouterr().out


@pytest.mark.parametrize("answers,expected", [(None, 1), (["s"], 0), (["q"], 0)])
def test_ambiguity_apply(api, server, monkeypatch, answers, expected):
    other, baseline = prepare(api, server, monkeypatch, answers)
    other["names"] = deepcopy(server.person["names"])
    assert (
        cli.main(["remove-phone", "--contact", "Jane Example", "--duplicates", "--apply"])
        == expected
    )
    assert server.writes == baseline


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--exact"],
        ["--contact-file", "missing.txt"],
        ["--contact", "c123", "--company", "Example"],
    ],
)
def test_invalid_targets_before_auth(monkeypatch, args):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["remove-phone", "--duplicates", *args]) == 1


def test_incomplete_reads_never_write(api, server, monkeypatch):
    from contacts_cli.errors import SyncError

    _, baseline = prepare(api, server, monkeypatch)
    real = api.get_contact

    def get(resource, *args, **kwargs):
        if resource == "people/c456":
            raise SyncError("preview read failed")
        return real(resource, *args, **kwargs)

    monkeypatch.setattr(api, "get_contact", get)
    assert (
        cli.main(
            ["remove-phone", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == 1
    )
    assert server.writes == baseline


def test_missing_target_single_survivor(api, server, monkeypatch):
    _, baseline = prepare(api, server, monkeypatch)
    assert (
        cli.main(
            [
                "remove-phones",
                "--contact",
                "c999999",
                "--contact",
                "c123",
                "--duplicates",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"] == [phones()[i] for i in (1, 3, 4)]
    assert server.writes == baseline + 1


def test_empty_and_identical_entries(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch, ["2", "y"])
    other["phoneNumbers"] = []
    server.person["phoneNumbers"] = [{"value": "123"}] * 3
    assert cli.main(["remove-phone", "--contact", "c123", "--contact", "c456", "--duplicates"]) == 0
    assert server.person["phoneNumbers"] == [{"value": "123"}] * 2
    assert other["phoneNumbers"] == []
    assert server.writes == baseline + 1
    assert "Left 1 contact unchanged." in capsys.readouterr().out


def test_invalid_second_contact_blocks_all_writes(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch)
    other["phoneNumbers"] = [{"value": 123}]
    assert (
        cli.main(
            ["remove-phone", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == 1
    )
    assert server.writes == baseline

"""Batch additions preserve exact-pair identity, order, and per-contact selection."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup

VALUES = [
    {"key": "Status", "value": "Old"},
    {"key": "Status", "value": "Old"},
    {"key": "Keep", "value": "Original", "metadata": {"primary": False}},
]


def prepare(api, server, monkeypatch, answers=None):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["userDefined"] = deepcopy(VALUES)
    return other, baseline


def test_file_targets_and_input_dedup(api, server, monkeypatch, tmp_path):
    other, baseline = prepare(api, server, monkeypatch)
    path = tmp_path / "contacts.txt"
    path.write_text("\ufeff# targets\nc123\nc456\n")
    original = deepcopy(server.person)
    assert (
        cli.main(
            [
                "add-custom-field",
                "--contact",
                "c123",
                "--contact-file",
                str(path),
                "--field",
                "Status",
                "New",
                "--field",
                "Status",
                "Old",
                "--field",
                "Status",
                "New",
                "--apply",
            ]
        )
        == 0
    )
    for person in (server.person, other):
        assert person["userDefined"] == VALUES + [{"key": "Status", "value": "New"}]
    assert server.person["emailAddresses"] == original["emailAddresses"]
    assert server.writes == baseline + 2


def test_select_contact_field_pairs(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch, ["2,3", "y"])
    assert (
        cli.main(
            [
                "add-custom-field",
                "--name",
                "Example",
                "--field",
                "Status",
                "New",
                "--field",
                "Team",
                "Example",
            ]
        )
        == 0
    )
    assert server.person["userDefined"] == VALUES + [{"key": "Team", "value": "Example"}]
    assert other["userDefined"] == VALUES + [{"key": "Status", "value": "New"}]
    assert server.writes == baseline + 2
    out = capsys.readouterr().out
    assert "Selected custom field additions: 2 entries across 2 contacts" in out


@pytest.mark.parametrize("apply", [True, False])
@pytest.mark.parametrize("interactive", [True, False])
def test_all_present_summary(api, server, monkeypatch, capsys, apply, interactive):
    other, baseline = prepare(api, server, monkeypatch, [] if interactive else None)
    argv = ["add-custom-field", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("no-op must not prompt"))
    assert cli.main([*argv, "--field", "Status", "Old", *(["--apply"] if apply else [])]) == 0
    out = capsys.readouterr().out
    assert (
        "All supplied custom field pairs already exist across 12 contacts; no changes made." in out
    )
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
                server.person["userDefined"].append({"key": "Late", "value": "New"})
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
                result["userDefined"] = []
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
            [
                "add-custom-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--field",
                "Status",
                "New",
                "--apply",
            ]
        )
        == code
    )
    assert len(other["userDefined"]) == (4 if continues else 3)
    output = capsys.readouterr().out
    assert ("1 not attempted" in output) is (not continues)
    assert "0 not attempted" not in output
    if kind == "stale":
        assert server.person["userDefined"][-1]["value"] == "New"
        assert server.writes == baseline + 1
    if kind == "interrupt":
        assert "1 unverified" in output


@pytest.mark.parametrize("answers", [["q"], ["all", "n", "q"], ["1", "n", "2", "y"]])
def test_return_and_cancel(api, server, monkeypatch, answers):
    other, baseline = prepare(api, server, monkeypatch, answers)
    assert cli.main(["add-custom-field", "--name", "Example", "--field", "New", "Value"]) == 0
    assert server.person["userDefined"] == VALUES
    assert other["userDefined"] == VALUES + (
        [{"key": "New", "value": "Value"}] if answers[-1] == "y" else []
    )
    assert server.writes == baseline + int(answers[-1] == "y")


def test_case_variants_significant_and_similar_not_selectable(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch, ["7", "1,5", "y"])
    assert (
        cli.main(
            [
                "add-custom-field",
                "--name",
                "Example",
                "--field",
                "status",
                "old",
                "--field",
                "Status",
                "New",
                "--field",
                " Status ",
                "Old",
            ]
        )
        == 0
    )
    assert server.person["userDefined"] == VALUES + [{"key": "status", "value": "old"}]
    assert other["userDefined"] == VALUES + [{"key": "Status", "value": "New"}]
    out = capsys.readouterr().out
    assert "Similar existing entries (case differs)" in out
    assert "Use only item numbers from this list." in out
    assert server.writes == baseline + 2


def test_empty_contact_noop_contact_and_order(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch, ["2,1", "y"])
    other["userDefined"] = [{"key": "A", "value": "1"}, {"key": "B", "value": "2"}]
    server.person.pop("userDefined")
    assert (
        cli.main(
            ["add-custom-fields", "--name", "Example", "--field", "A", "1", "--field", "B", "2"]
        )
        == 0
    )
    assert (
        server.person["userDefined"]
        == other["userDefined"]
        == [{"key": "A", "value": "1"}, {"key": "B", "value": "2"}]
    )
    assert server.writes == baseline + 1


def test_redirected_preview(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch)
    assert cli.main(["add-custom-field", "--name", "Example", "--field", "New", "Value"]) == 0
    assert server.writes == baseline
    assert "Proposed custom field additions: 2 entries across 2 contacts" in capsys.readouterr().out


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "q", "12", "y"]])
def test_long_view_hidden_number(api, server, monkeypatch, answers, capsys):
    import os

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    other, baseline = prepare(api, server, monkeypatch, answers)
    argv = ["add-custom-field", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    assert cli.main([*argv, "--field", "New", "Value"]) == 0
    assert server.person["userDefined"] == other["userDefined"] == VALUES
    assert server.created["people/c1009"]["userDefined"] == VALUES + [
        {"key": "New", "value": "Value"}
    ]
    assert server.writes == baseline + 1
    assert "12. New — Value" in capsys.readouterr().out


@pytest.mark.parametrize("answers,expected", [(None, 1), (["s"], 0), (["q"], 0)])
def test_ambiguity_with_apply(api, server, monkeypatch, answers, expected):
    other, baseline = prepare(api, server, monkeypatch, answers)
    other["names"] = deepcopy(server.person["names"])
    assert (
        cli.main(
            ["add-custom-field", "--contact", "Jane Example", "--field", "New", "Value", "--apply"]
        )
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
def test_invalid_target_before_auth(monkeypatch, args):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["add-custom-field", "--field", "New", "Value", *args]) == 1


@pytest.mark.parametrize("pair", [[" ", "Value"], ["New", ""], ["New", "bad\nvalue"]])
def test_all_input_pairs_validated_before_auth(monkeypatch, pair):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert (
        cli.main(
            ["add-custom-field", "--name", "Example", "--field", "Good", "Value", "--field", *pair]
        )
        == 1
    )


@pytest.mark.parametrize("kind", ["read", "data", "size"])
def test_preview_failure_blocks_all_writes(api, server, monkeypatch, kind):
    from contacts_cli.errors import SyncError

    other, baseline = prepare(api, server, monkeypatch)
    real = api.get_contact

    def get(resource, *a, **kw):
        if kind == "read" and resource == "people/c456":
            raise SyncError("preview unavailable")
        return real(resource, *a, **kw)

    monkeypatch.setattr(api, "get_contact", get)
    if kind == "data":
        other["userDefined"] = [{"key": "Invalid", "value": 123}]
    value = "x" * (128 * 1024) if kind == "size" else "Value"
    assert (
        cli.main(["add-custom-field", "--name", "Example", "--field", "New", value, "--apply"]) == 1
    )
    assert server.writes == baseline


def test_missing_target_single_layout(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch, ["y"])
    assert (
        cli.main(
            [
                "add-custom-field",
                "--contact",
                "c999999",
                "--contact",
                "c123",
                "--field",
                "New",
                "Value",
            ]
        )
        == 0
    )
    assert server.person["userDefined"] == VALUES + [{"key": "New", "value": "Value"}]
    assert "Added and verified 1 custom field entry." in capsys.readouterr().out
    assert server.writes == baseline + 1

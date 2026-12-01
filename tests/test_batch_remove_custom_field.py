"""Batch custom-field removals keep exact pairs local to each contact."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup
from .test_custom_field_selection import VALUES


def prepare(api, server, monkeypatch, answers=None):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["userDefined"] = deepcopy(VALUES)
    return other, baseline


def test_file_and_inline(api, server, monkeypatch, tmp_path):
    other, baseline = prepare(api, server, monkeypatch)
    before = deepcopy(server.person)
    path = tmp_path / "contacts.txt"
    path.write_text("\ufeff# contacts\nc123\nc456\n")
    assert (
        cli.main(
            [
                "remove-custom-field",
                "--contact",
                "c123",
                "--contact-file",
                str(path),
                "--key",
                "ID",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["userDefined"] == other["userDefined"] == VALUES[5:]
    assert server.person["emailAddresses"] == before["emailAddresses"]
    assert server.writes == baseline + 2


def test_exact_and_similar_subset(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch, ["1,8", "y"])
    assert cli.main(["remove-custom-field", "--name", "Example", "--key", "ID"]) == 0
    assert server.person["userDefined"] == [e for e in VALUES if e["value"] != "A"]
    assert other["userDefined"] == [e for e in VALUES if e["key"] != "id"]
    out = capsys.readouterr().out
    assert "Exact matches: 8 entries" in out
    assert "Similar entries (case differs): 2 entries" in out
    assert "Selected custom field removals: 3 entries across 2 contacts" in out
    assert server.writes == baseline + 2


@pytest.mark.parametrize("apply", [True, False])
@pytest.mark.parametrize("interactive", [True, False])
def test_no_matches_summary(api, server, monkeypatch, capsys, apply, interactive):
    other, baseline = prepare(api, server, monkeypatch, [] if interactive else None)
    argv = ["remove-custom-field", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("no-op must not prompt"))
    assert cli.main([*argv, "--key", "Absent", *(["--apply"] if apply else [])]) == 0
    out = capsys.readouterr().out
    assert "No matching custom fields found across 12 contacts; no changes made." in out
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
                "remove-custom-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--key",
                "ID",
                "--apply",
            ]
        )
        == code
    )
    assert len(other["userDefined"]) == (1 if continues else 6)
    output = capsys.readouterr().out
    assert ("1 not attempted" in output) is (not continues)
    assert "0 not attempted" not in output
    if kind == "stale":
        assert server.person["userDefined"][-1]["value"] == "New"
        assert server.writes == baseline + 1
    if kind == "interrupt":
        assert "1 unverified" in output


@pytest.mark.parametrize("answers", [["q"], ["all", "n", "q"], ["99", "q"]])
def test_cancellation(api, server, monkeypatch, answers, capsys):
    _, baseline = prepare(api, server, monkeypatch, answers)
    assert cli.main(["remove-custom-field", "--name", "Example", "--key", "ID"]) == 0
    assert server.writes == baseline
    if answers[0] == "99":
        assert "Use only item numbers from this list." in capsys.readouterr().out


def test_value_case_and_whitespace(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch)
    before = deepcopy(VALUES + [{"key": " ID ", "value": "B"}, {"key": "ID", "value": " B "}])
    for person in (server.person, other):
        person["userDefined"] = deepcopy(before)
    assert (
        cli.main(
            ["remove-custom-field", "--name", "Example", "--key", "ID", "--value", "B", "--apply"]
        )
        == 0
    )
    for person in (server.person, other):
        assert person["userDefined"] == [
            e for e in before if e["key"] != "ID" or e["value"] not in {"B", "b"}
        ]
    out = capsys.readouterr().out
    assert "Exact matches: 2 entries" in out
    assert "Similar entries (case differs): 2 entries" in out
    assert server.writes == baseline + 2


def test_empty_values_duplicates_and_final_field(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch, ["all", "y"])
    kept = {"key": "Other", "value": "Keep", "metadata": {"primary": False}}
    server.person["userDefined"] = [{"key": "ID", "value": ""}, kept, {"key": "ID", "value": ""}]
    other["userDefined"] = [{"key": "id", "value": ""}]
    assert cli.main(["remove-custom-field", "--name", "Example", "--key", "ID"]) == 0
    assert server.person["userDefined"] == [kept]
    assert other["userDefined"] == []
    assert server.writes == baseline + 2
    assert "Removed and verified 3 custom field entries on 2 contacts." in capsys.readouterr().out


def test_redirected_preview(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch)
    assert cli.main(["remove-custom-field", "--name", "Example", "--key", "ID"]) == 0
    assert server.writes == baseline
    out = capsys.readouterr().out
    assert "Proposed custom field removals: 10 entries across 2 contacts" in out
    assert "Preview only" in out


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "q", "12", "y"]])
def test_long_list_selection(api, server, monkeypatch, answers, capsys):
    import os

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    other, baseline = prepare(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["userDefined"] = [{"key": "ID", "value": "A"}]
    argv = ["remove-custom-field", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    assert cli.main([*argv, "--key", "ID"]) == 0
    assert server.created["people/c1009"]["userDefined"] == []
    assert server.person["userDefined"] == other["userDefined"] == [{"key": "ID", "value": "A"}]
    assert server.writes == baseline + 1
    assert "12. ID — A" in capsys.readouterr().out


@pytest.mark.parametrize("answers,expected", [(None, 1), (["s"], 0), (["q"], 0)])
def test_ambiguity(api, server, monkeypatch, answers, expected):
    other, baseline = prepare(api, server, monkeypatch, answers)
    other["names"] = deepcopy(server.person["names"])
    assert (
        cli.main(["remove-custom-field", "--contact", "Jane Example", "--key", "ID", "--apply"])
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
def test_invalid_targets(monkeypatch, args):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["remove-custom-field", "--key", "ID", *args]) == 1


def test_incomplete_preview_never_writes(api, server, monkeypatch):
    from contacts_cli.errors import SyncError

    _, baseline = prepare(api, server, monkeypatch)
    real = api.get_contact

    def get(resource, *a, **kw):
        if resource == "people/c456":
            raise SyncError("preview unavailable")
        return real(resource, *a, **kw)

    monkeypatch.setattr(api, "get_contact", get)
    assert (
        cli.main(
            [
                "remove-custom-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--key",
                "ID",
                "--apply",
            ]
        )
        == 1
    )
    assert server.writes == baseline


def test_missing_target_single_layout(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch)
    assert (
        cli.main(
            [
                "remove-custom-fields",
                "--contact",
                "c999999",
                "--contact",
                "c123",
                "--key",
                "ID",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["userDefined"] == VALUES[5:]
    assert server.writes == baseline + 1
    assert "Removed and verified 5 custom field entries." in capsys.readouterr().out


def test_invalid_data_blocks_batch(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch)
    other["userDefined"] = [{"key": "ID", "value": 123}]
    assert cli.main(["remove-custom-field", "--name", "Example", "--key", "ID", "--apply"]) == 1
    assert server.writes == baseline


def test_match_groups_do_not_reorder_contact_writes(api, server, monkeypatch):
    other, _ = prepare(api, server, monkeypatch)
    server.person["userDefined"] = [{"key": "id", "value": "A"}]
    other["userDefined"] = [{"key": "ID", "value": "A"}]
    real = api.apply_field_change
    saved_order = []

    def apply(person, *args, **kwargs):
        saved_order.append(person["resourceName"])
        return real(person, *args, **kwargs)

    monkeypatch.setattr(api, "apply_field_change", apply)
    assert (
        cli.main(
            [
                "remove-custom-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--key",
                "ID",
                "--apply",
            ]
        )
        == 0
    )
    assert saved_order == ["people/c123", "people/c456"]

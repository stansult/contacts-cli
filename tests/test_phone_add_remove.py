"""Phone edits use existing batch review and guarded phone-only writes."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup


def test_add_batch_select_one_and_rerun(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, ["2", "y"])
    before = deepcopy(server.person)
    args = [
        "add-phone",
        "--contact",
        "c123",
        "--contact",
        "c456",
        "--add",
        "+44 20 7946 0958 - work",
    ]
    assert cli.main(args) == 0
    assert server.person == before
    assert other["phoneNumbers"][-1] == {"value": "+44 20 7946 0958", "type": "work"}
    assert server.writes == baseline + 1
    assert (
        cli.main(["add-phone", "--contact", "c456", "--add", "+442079460958 - WORK", "--apply"])
        == 0
    )
    assert server.writes == baseline + 1


def test_add_conflict_keep_replace_preserves_format(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "k", "r", "y"])
    old = {"value": "+1 (202) 555-0142", "type": "old", "metadata": {"primary": True}}
    for person in (server.person, other):
        person["phoneNumbers"] = [deepcopy(old)]
    assert cli.main(["add-phone", "--name", "Example", "--add", "12025550142 - new"]) == 0
    assert server.person["phoneNumbers"] == [old]
    assert other["phoneNumbers"] == [dict(old, type="new")]
    assert server.writes == baseline + 1


def test_remove_exact_occurrences_with_extension(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch, ["2", "y"])
    values = [
        {"value": "+12025550142"},
        {"value": "+1 202 555 0142", "type": "work"},
        {"value": "+12025550142 x42"},
    ]
    server.person["phoneNumbers"] = deepcopy(values)
    assert cli.main(["remove-phone", "--contact", "c123", "--remove", "12025550142"]) == 0
    assert server.person["phoneNumbers"] == [values[0], values[2]]
    assert server.writes == baseline + 1


def test_remove_file_patterns_overlap(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch)
    path = tmp_path / "phones.txt"
    path.write_text("\ufeff# Phones\n+1 (202)*\n+12025550142 ext. 42\n")
    assert (
        cli.main(
            [
                "remove-phone",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--remove-file",
                str(path),
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"] == []
    assert other["phoneNumbers"] == [{"value": "202-555-0142"}]
    assert server.writes == baseline + 1


def test_cancel_all_conflicts_before_writes(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "a", "q"])
    for person in (server.person, other):
        person["phoneNumbers"] = [{"value": "+12025550142", "type": "old"}]
    assert cli.main(["add-phone", "--name", "Example", "--add", "+12025550142 - new"]) == 0
    assert server.writes == baseline
    assert other["phoneNumbers"][0]["type"] == "old"


@pytest.mark.parametrize(
    "inputs",
    [
        ["--add", "CALL-ME"],
        ["--add", "+1*"],
        ["--add", ""],
        ["--add", "+12025550142 - a", "--add", "12025550142 - b"],
        ["--add-file", "missing-phone-list.txt"],
        ["--add", "123 - bad\tlabel"],
    ],
)
def test_invalid_add_before_auth(monkeypatch, inputs):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["add-phone", "--contact", "c123", *inputs]) == 1


@pytest.mark.parametrize("value", ["12?", "12[3]", "+12025550142 - work", "abc", "***?", ""])
def test_invalid_remove_before_auth(monkeypatch, value):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["remove-phone", "--contact", "c123", "--remove", value]) == 1


@pytest.mark.parametrize(
    "args",
    [
        ["add-phone", "--contact", "c123"],
        ["remove-phone", "--contact", "c123", "--duplicates", "--remove", "123"],
        ["remove-phone", "--contact", "c123", "--duplicates", "--remove-file", "phones.txt"],
    ],
)
def test_required_and_exclusive_inputs(args):
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2


@pytest.mark.parametrize("command", ["add-phone", "remove-phone"])
def test_help_explains_input_and_target_distinction(command, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([command, "-h"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--phone finds contacts" in out
    assert "--contact-file" in out
    assert f"--{command.split('-')[0]}-file" in out


def test_add_file_bom_comments_repeat_dedup(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    path = tmp_path / "numbers.txt"
    path.write_text(
        "\ufeff# Numbers\n\n+44 20 7946 0958 - Work\n+442079460958 - work\n+442079460958 ext. 01 - Office\n"
    )
    assert (
        cli.main(
            [
                "add-phones",
                "--contact",
                "c123",
                "--add-file",
                str(path),
                "--add",
                "+442079460958 - WORK",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"][-2:] == [
        {"value": "+442079460958", "type": "WORK"},
        {"value": "+442079460958 ext. 01", "type": "Office"},
    ]
    assert server.writes == baseline + 1


@pytest.mark.parametrize("command", ["add-phone", "remove-phone"])
@pytest.mark.parametrize("contents", [b"", b"# empty\n", b"\xff"])
def test_bad_files_before_auth(command, contents, monkeypatch, tmp_path):
    path = tmp_path / "bad.txt"
    path.write_bytes(contents)
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert (
        cli.main([command, "--contact", "c123", "--" + command.split("-")[0] + "-file", str(path)])
        == 1
    )


@pytest.mark.parametrize("replace", [False, True])
def test_apply_conflicts_and_primary_survivor(api, server, monkeypatch, replace):
    _, _, baseline = setup(api, server, monkeypatch)
    original = [
        {"value": "2025550142", "canonicalForm": "+12025550142", "type": "work"},
        {"value": "+1 202 555 0142", "type": "mobile", "metadata": {"primary": True}},
    ]
    server.person["phoneNumbers"] = deepcopy(original)
    assert (
        cli.main(
            [
                "add-phone",
                "--contact",
                "c123",
                "--add",
                "+12025550142 - office",
                "--apply",
                *(["--replace-existing"] if replace else []),
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"] == (
        [dict(original[1], type="office")] if replace else original
    )
    assert server.writes == baseline + replace


def test_add_label_and_extension_does_not_guess_country(api, server, monkeypatch):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [{"value": "+12025550142"}]
    assert (
        cli.main(
            [
                "add-phone",
                "--contact",
                "c123",
                "--add",
                "12025550142 - office",
                "--add",
                "2025550142",
                "--add",
                "+12025550142 x42",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["phoneNumbers"] == [
        {"value": "+12025550142", "type": "office"},
        {"value": "2025550142"},
        {"value": "+12025550142 x42"},
    ]
    assert server.writes == baseline + 1


@pytest.mark.parametrize("answers", [["all", "r", "r", "n", "2", "k"], ["all", "q"], ["q"]])
def test_reselection_resets_and_cancel(api, server, monkeypatch, answers):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["phoneNumbers"] = [{"value": "123", "type": "old"}]
    assert cli.main(["add-phone", "--name", "Example", "--add", "123 - new"]) == 0
    assert server.writes == baseline


@pytest.mark.parametrize(
    "pattern,expected",
    [
        ("*", []),
        ("+1 (202)*", [{"value": "2025550142"}]),
        ("12025550142", [{"value": "12025550142 x42"}, {"value": "2025550142"}]),
        ("+12025550142 ext. 4*", [{"value": "+1 202 555 0142"}, {"value": "2025550142"}]),
        (
            "+44*",
            [{"value": "+1 202 555 0142"}, {"value": "12025550142 x42"}, {"value": "2025550142"}],
        ),
    ],
)
def test_patterns_normalized_and_extensions(api, server, monkeypatch, pattern, expected):
    setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [
        {"value": "+1 202 555 0142"},
        {"value": "12025550142 x42"},
        {"value": "2025550142"},
    ]
    assert cli.main(["remove-phone", "--contact", "c123", "--remove", pattern, "--apply"]) == 0
    assert server.person["phoneNumbers"] == expected


@pytest.mark.parametrize("mode", ["add", "remove"])
def test_new_paths_guard_and_verification(api, server, monkeypatch, mode):
    other, _, baseline = setup(api, server, monkeypatch)
    original = deepcopy(server.person)
    real_write = api.write

    def write(*args, **kwargs):
        result = real_write(*args, **kwargs)
        if result["resourceName"] == "people/c123":
            result["emailAddresses"] = []
        return result

    monkeypatch.setattr(api, "write", write)
    value = "+442079460958" if mode == "add" else "*"
    assert cli.main([f"{mode}-phone", "--name", "Example", f"--{mode}", value, "--apply"]) == 3
    assert server.writes == baseline + 2
    assert server.person["emailAddresses"] == original["emailAddresses"]
    if mode == "add":
        assert other["phoneNumbers"][-1]["value"] == value
    else:
        assert other["phoneNumbers"] == []


@pytest.mark.parametrize(
    "kind,code,continues",
    [
        ("stale", 1, True),
        ("rejection", 1, True),
        ("readback", 3, False),
        ("uncertain", 3, False),
        ("auth", 1, False),
        ("interrupt", 130, False),
    ],
)
def test_add_failure_policy(api, server, monkeypatch, kind, code, continues):
    from contacts_cli.errors import ContactFailure, SyncError, WriteUnverified

    other, _, baseline = setup(api, server, monkeypatch)
    real_apply, real_get, real_write = api.apply_field_change, api.get_contact, api.write
    wrote = False

    def apply(person, body, verify, field):
        if person["resourceName"] == "people/c123":
            if kind == "stale":
                server.person["phoneNumbers"].append({"value": "999"})
            elif kind == "rejection":
                raise ContactFailure("explicit rejection")
            elif kind == "uncertain":
                raise WriteUnverified("unknown outcome")
            elif kind == "auth":
                raise SyncError("authorization failed")
        return real_apply(person, body, verify, field)

    def write(*args, **kwargs):
        nonlocal wrote
        result = real_write(*args, **kwargs)
        wrote = True
        if kind == "interrupt":
            raise KeyboardInterrupt()
        return result

    def get(resource, *args, **kwargs):
        if wrote and resource == "people/c123" and kind == "readback":
            raise SyncError("readback failed")
        return real_get(resource, *args, **kwargs)

    monkeypatch.setattr(api, "apply_field_change", apply)
    monkeypatch.setattr(api, "write", write)
    monkeypatch.setattr(api, "get_contact", get)
    assert cli.main(["add-phone", "--name", "Example", "--add", "+442079460958", "--apply"]) == code
    assert any(p["value"] == "+442079460958" for p in other["phoneNumbers"]) == continues


def test_oversized_selection_before_writes(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch)
    other["phoneNumbers"] = [{"value": str(i)} for i in range(500)]
    assert cli.main(["add-phone", "--name", "Example", "--add", "+442079460958", "--apply"]) == 1
    assert server.writes == baseline


def test_invalid_second_preview_no_writes(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch)
    other["phoneNumbers"] = [{"value": 123}]
    assert cli.main(["add-phone", "--name", "Example", "--add", "+442079460958", "--apply"]) == 1
    assert server.writes == baseline


@pytest.mark.parametrize("mode", ["add", "remove"])
def test_redirected_preview_and_eof(api, server, monkeypatch, mode):
    _, _, baseline = setup(api, server, monkeypatch)
    value = "+442079460958" if mode == "add" else "*"
    assert cli.main([f"{mode}-phone", "--name", "Example", f"--{mode}", value]) == 0
    assert server.writes == baseline


def test_target_file_missing_and_overlap(api, server, monkeypatch, tmp_path):
    _, _, baseline = setup(api, server, monkeypatch)
    path = tmp_path / "contacts.txt"
    path.write_text("c123\nmissing@example.com\nc123\n")
    assert (
        cli.main(
            [
                "add-phone",
                "--contact",
                "c123",
                "--contact-file",
                str(path),
                "--add",
                "123",
                "--apply",
            ]
        )
        == 0
    )
    assert server.writes == baseline + 1


def test_ambiguous_apply_no_automatic_target(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch)
    other["names"] = deepcopy(server.person["names"])
    assert cli.main(["add-phone", "--contact", "Jane Example", "--add", "123", "--apply"]) == 1
    assert server.writes == baseline


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "n", "q", "12", "y"]])
def test_long_additions_view_and_select(api, server, monkeypatch, answers, capsys):
    _, _, baseline = setup(api, server, monkeypatch, answers)
    argv = ["add-phone", "--contact", "c123"]
    for number in range(12):
        argv += ["--add", f"+12025550{number:03d} - work"]
    assert cli.main(argv) == 0
    assert server.person["phoneNumbers"][-1] == {"value": "+12025550011", "type": "work"}
    assert len(server.person["phoneNumbers"]) == 2
    assert server.writes == baseline + 1
    assert "12." in capsys.readouterr().out


@pytest.mark.parametrize("at_conflict", [True, False])
def test_eof_never_saves_additions(api, server, monkeypatch, at_conflict):
    _, _, baseline = setup(api, server, monkeypatch, [])
    server.person["phoneNumbers"] = [{"value": "123", "type": "old"}] if at_conflict else []

    def eof():
        raise EOFError()

    monkeypatch.setattr("builtins.input", eof)
    assert cli.main(["add-phone", "--contact", "c123", "--add", "123 - new"]) == 0
    assert server.writes == baseline


@pytest.mark.parametrize("damage", ["value", "label", "primary", "count", "identity", "readback"])
def test_addition_verifier_damage(api, server, monkeypatch, damage):
    _, _, baseline = setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [{"value": "123", "metadata": {"primary": True}}]
    real_write, real_get = api.write, api.get_contact
    wrote = False

    def corrupt(saved):
        if damage == "value":
            saved["phoneNumbers"][-1]["value"] = "999"
        elif damage == "label":
            saved["phoneNumbers"][-1]["type"] = "other"
        elif damage == "primary":
            saved["phoneNumbers"][0].pop("metadata")
        elif damage in {"count", "readback"}:
            saved["phoneNumbers"] = []
        else:
            saved["metadata"]["sources"][0]["id"] = "wrong"
        return saved

    def write(*a, **kw):
        nonlocal wrote
        saved = real_write(*a, **kw)
        wrote = True
        return saved if damage == "readback" else corrupt(saved)

    def get(*a, **kw):
        saved = real_get(*a, **kw)
        return corrupt(saved) if wrote and damage == "readback" else saved

    monkeypatch.setattr(api, "write", write)
    monkeypatch.setattr(api, "get_contact", get)
    assert cli.main(["add-phone", "--contact", "c123", "--add", "456 - work", "--apply"]) == 3
    assert server.writes == baseline + 1


def test_phone_addition_fixture_contract(server):
    from .test_fixture_contract import fetch

    before = deepcopy(server.person)
    values = before.get("phoneNumbers", []) + [{"value": "+442079460958 ext. 42", "type": "office"}]
    body = {"metadata": {"sources": before["metadata"]["sources"]}, "phoneNumbers": values}
    assert (
        fetch(
            server, "/v1/people/c123:updateContact?updatePersonFields=phoneNumbers", "PATCH", body
        )[0]
        == 200
    )
    assert server.person["phoneNumbers"] == values
    for field in before.keys() - {"phoneNumbers", "metadata"}:
        assert server.person[field] == before[field]
    assert (
        fetch(
            server, "/v1/people/c123:updateContact?updatePersonFields=phoneNumbers", "PATCH", body
        )[0]
        == 400
    )


def test_noop_add_has_no_viewer(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch, [])
    server.person["phoneNumbers"] = [{"value": "123", "type": "work"}]
    assert cli.main(["add-phone", "--contact", "c123", "--add", "123 - WORK"]) == 0
    out = capsys.readouterr().out
    assert "No phone changes needed" in out
    assert "View full" not in out and "Proposed" not in out


def test_remove_star_zero_characters_and_extension_aliases():
    from types import SimpleNamespace

    from contacts_cli.phone_inputs import removal_candidates

    entries = [{"value": "+12025550142"}, {"value": "+12025550142 x0042"}, {"value": "CALL-ME"}]
    for pattern, expected in [
        ("12025550142*", [0, 1]),
        ("12025550142;ext=004*", [1]),
        ("12025550142#0042", [1]),
    ]:
        args = SimpleNamespace(duplicates=False, entries=[(pattern, "", "test")])
        assert removal_candidates(entries, args)[0] == expected

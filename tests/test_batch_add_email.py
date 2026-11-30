"""Batch additions keep per-contact email identity, review, and guarded saving."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup


def test_file_targets_and_input_dedup(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch)
    path = tmp_path / "contacts.txt"
    path.write_text("\ufeff# targets\nc123\nc456\n")
    before = deepcopy(server.person)
    assert (
        cli.main(
            [
                "add-email",
                "--contact",
                "c123",
                "--contact-file",
                str(path),
                "--add",
                "new@example.com - New",
                "--add",
                "NEW@example.com - New",
                "--apply",
            ]
        )
        == 0
    )
    for person in (server.person, other):
        assert person["emailAddresses"][-1] == {"value": "new@example.com", "type": "New"}
        assert len(person["emailAddresses"]) == 2
    assert server.person["phoneNumbers"] == before["phoneNumbers"]
    assert server.writes == baseline + 2


def test_select_individual_additions_and_updates(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["2,3", "y"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com"}]
    assert (
        cli.main(
            [
                "add-email",
                "--name",
                "Example",
                "--add",
                "new@example.com",
                "--add",
                "shared@example.com - Work",
            ]
        )
        == 0
    )
    assert server.person["emailAddresses"] == [{"value": "shared@example.com", "type": "Work"}]
    assert other["emailAddresses"] == [
        {"value": "shared@example.com"},
        {"value": "new@example.com"},
    ]
    assert server.writes == baseline + 2
    assert "Selected email changes: 1 addition; 1 update" in capsys.readouterr().out


@pytest.mark.parametrize("choice", ["a", "s"])
def test_conflict_scope_spans_contacts(api, server, monkeypatch, capsys, choice):
    other, _, baseline = setup(api, server, monkeypatch, ["all", choice, "y"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
    assert (
        cli.main(
            [
                "add-email",
                "--name",
                "Example",
                "--add",
                "shared@example.com - New",
                "--add",
                "new@example.com",
            ]
        )
        == 0
    )
    for person in (server.person, other):
        assert person["emailAddresses"][0]["type"] == ("New" if choice == "a" else "Old")
        assert person["emailAddresses"][-1]["value"] == "new@example.com"
    assert server.writes == baseline + 2
    output = capsys.readouterr()
    assert "across selected contacts" in output.err


def test_url_fetch_once_preserves_existing(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch)
    server.person["emailAddresses"] = [{"value": "web@example.com", "type": "Work"}]
    calls = []

    def fetch(url):
        calls.append(url)
        return {"url": url, "addresses": ["web@example.com"]}

    monkeypatch.setattr(cli, "fetch_addresses", fetch)
    assert (
        cli.main(["add-email", "--name", "Example", "--from-url", "https://example.com", "--apply"])
        == 0
    )
    assert len(calls) == 1
    assert "across 1 contact\n" in capsys.readouterr().out
    assert server.person["emailAddresses"] == [{"value": "web@example.com", "type": "Work"}]
    assert other["emailAddresses"][-1] == {"value": "web@example.com"}
    assert server.writes == baseline + 1


def test_noop_finishes_without_viewer(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, [])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com"]) == 0
    out = capsys.readouterr().out
    assert "No email changes needed across 2 contacts" in out
    assert "View full" not in out and "Proposed" not in out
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

    other, _, baseline = setup(api, server, monkeypatch)
    real_apply, real_get, real_write = api.apply_email_change, api.get_contact, api.write
    started = False
    wrote = False

    def apply(person, body, verify):
        nonlocal started
        started = True
        if person["resourceName"] == "people/c123":
            if kind == "stale":
                server.person["emailAddresses"].append({"value": "late@example.com"})
            elif kind == "rejection":
                raise ContactFailure("explicit rejection")
            elif kind == "uncertain":
                raise WriteUnverified("unknown write outcome")
            elif kind == "auth":
                raise SyncError("authorization failed")
        return real_apply(person, body, verify)

    def write(*args, **kwargs):
        nonlocal wrote
        result = real_write(*args, **kwargs)
        if not wrote:
            wrote = True
            if kind == "content":
                result["emailAddresses"] = []
            if kind == "interrupt":
                raise KeyboardInterrupt()
        return result

    def get(resource, *args, **kwargs):
        if started and wrote and resource == "people/c123" and kind == "readback":
            raise SyncError("readback connection failed")
        return real_get(resource, *args, **kwargs)

    monkeypatch.setattr(api, "apply_email_change", apply)
    monkeypatch.setattr(api, "get_contact", get)
    monkeypatch.setattr(api, "write", write)
    assert (
        cli.main(
            [
                "add-email",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--add",
                "new@example.com",
                "--apply",
            ]
        )
        == code
    )
    assert len(other["emailAddresses"]) == (2 if continues else 1)
    output = capsys.readouterr().out
    assert ("1 not attempted" in output) == (not continues)
    assert "0 not attempted" not in output
    if kind == "stale":
        assert server.person["emailAddresses"][-1]["value"] == "late@example.com"
        assert server.writes == baseline + 1
    if kind == "interrupt":
        assert "1 unverified" in output


@pytest.mark.parametrize(
    "apply,replace,interactive",
    [(False, False, False), (True, False, False), (True, True, False), (False, True, True)],
)
def test_apply_conflicts_and_primary(apply, replace, interactive, api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "y"] if interactive else None)
    values = [
        {"value": "shared@example.com", "type": "Old"},
        {"value": "SHARED@example.com", "type": "Primary", "metadata": {"primary": True}},
    ]
    for person in (server.person, other):
        person["emailAddresses"] = deepcopy(values)
    argv = [
        "add-email",
        "--name",
        "Example",
        "--add",
        "shared@example.com",
        "--add",
        "new@example.com",
    ]
    assert (
        cli.main(
            argv + (["--apply"] if apply else []) + (["--replace-existing"] if replace else [])
        )
        == 0
    )
    for person in (server.person, other):
        if not apply and not interactive:
            assert person["emailAddresses"] == values
        elif replace:
            assert person["emailAddresses"][0]["value"] == "SHARED@example.com"
            assert "type" not in person["emailAddresses"][0]
            assert person["emailAddresses"][0]["metadata"]["primary"]
            assert len(person["emailAddresses"]) == 2
        else:
            assert person["emailAddresses"][:2] == values
            assert len(person["emailAddresses"]) == 3
    assert server.writes == baseline + (2 if apply or interactive else 0)


@pytest.mark.parametrize(
    "answers", [["q"], ["all", "q"], ["all", "r", "q"], ["all", "a", "n", "q"], ["EOF"]]
)
def test_cancel_before_any_writes(answers, api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
    if answers == ["EOF"]:

        def eof():
            raise EOFError

        monkeypatch.setattr("builtins.input", eof)
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - New"]) == 0
    assert server.writes == baseline


def test_per_contact_label_suppression(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch)
    other["organizations"] = [{"name": "Team"}]
    assert (
        cli.main(["add-email", "--name", "Example", "--add", "new@example.com - Team", "--apply"])
        == 0
    )
    assert server.person["emailAddresses"][-1]["type"] == "Team"
    assert "type" not in other["emailAddresses"][-1]
    assert server.writes == baseline + 2


def test_normalized_conflicts_before_any_review(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, [])
    server.person["organizations"] = [{"name": "Team"}]
    # Both labels suppress to empty on Jane, but conflict on Other.
    assert (
        cli.main(
            [
                "add-email",
                "--name",
                "Example",
                "--add",
                "new@example.com - Team",
                "--add",
                "new@example.com",
            ]
        )
        == 1
    )
    assert server.writes == baseline


@pytest.mark.parametrize("failure", ["read", "data"])
def test_preflight_failure_blocks_all(api, server, monkeypatch, failure):
    other, _, baseline = setup(api, server, monkeypatch, [])
    if failure == "data":
        other["emailAddresses"] = [{"value": 123}]
    else:
        real = api.get_contact

        def get(resource, *a, **kw):
            from contacts_cli.errors import SyncError

            if resource == "people/c456":
                raise SyncError("read failed")
            return real(resource, *a, **kw)

        monkeypatch.setattr(api, "get_contact", get)
    assert cli.main(["add-email", "--name", "Example", "--add", "new@example.com", "--apply"]) == 1
    assert server.writes == baseline


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "q", "12", "y"]])
def test_long_list_selection(api, server, monkeypatch, answers):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    argv = ["add-email", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    assert cli.main(argv + ["--add", "new@example.com"]) == 0
    assert len(server.person["emailAddresses"]) == len(other["emailAddresses"]) == 1
    assert server.created["people/c1009"]["emailAddresses"][-1]["value"] == "new@example.com"
    assert server.writes == baseline + 1


def test_small_subset_of_oversized_proposal(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch, ["1", "y"])
    server.person["userDefined"] = [{"key": str(i), "value": "x"} for i in range(490)]
    # Exercise the real size guard, with only enough room for a subset.
    from contacts_cli.core import email_update_body
    from contacts_cli.errors import SyncError

    base = len(server.person["emailAddresses"])
    many = [{"value": f"new{i}@example.com"} for i in range(30)]
    with pytest.raises(SyncError):
        email_update_body(server.person, server.person["emailAddresses"] + many)
    argv = ["add-email", "--name", "Example"]
    for entry in many:
        argv += ["--add", entry["value"]]
    assert cli.main(argv) == 0
    assert len(server.person["emailAddresses"]) == base + 1
    assert len(other["emailAddresses"]) == 1
    assert server.writes == baseline + 1


def test_selection_precedes_conflicts_and_skips_unselected_conflict(
    api, server, monkeypatch, capsys
):
    other, _, baseline = setup(api, server, monkeypatch, [])
    server.person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
    calls = 0

    def answer():
        nonlocal calls
        captured = capsys.readouterr()
        assert "Already exists" not in captured.out
        if calls == 0:
            assert "Choose email changes:" in captured.out
            assert captured.out.index("1. Jane Example") < captured.out.index("2. Other Example")
            assert "Label differs: Old → New" in captured.out
        else:
            assert "Apply 1 email change to 1 contact?" in captured.out
        calls += 1
        return "2" if calls == 1 else "y"

    monkeypatch.setattr("builtins.input", answer)
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - New"]) == 0
    assert server.person["emailAddresses"][0]["type"] == "Old"
    assert other["emailAddresses"][-1]["type"] == "New"
    assert calls == 2 and server.writes == baseline + 1


def test_keep_all_selected_conflicts_needs_no_save_approval(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "s"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - New"]) == 0
    out = capsys.readouterr().out
    assert "No email changes selected; no changes made." in out
    assert "Apply 0" not in out and "Apply 2" not in out
    assert server.writes == baseline


def test_return_to_selection_discards_previous_conflict_decisions(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "a", "n", "2", "k"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - New"]) == 0
    captured = capsys.readouterr()
    assert captured.out.count("Existing email:") == 2
    assert "No email changes selected; no changes made." in captured.out
    assert server.writes == baseline


def test_selected_conflict_then_single_final_confirmation(api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "r", "y"])
    server.person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - New"]) == 0
    out = capsys.readouterr().out
    assert out.index("Proposed email changes") < out.index("Existing email:")
    assert out.index("Existing email:") < out.index("Selected email changes:")
    assert out.count("Apply 2 email changes to 2 contacts?") == 1
    assert "Added 1 email address and updated 1 email entry; verified on 2 contacts." in out
    assert "\n\n\n" not in out
    assert server.person["emailAddresses"][0]["type"] == "New"
    assert other["emailAddresses"][-1]["type"] == "New"
    assert server.writes == baseline + 2


@pytest.mark.parametrize("kind", ["label", "remove-label", "duplicates", "addition", "approved"])
def test_conflict_explanation_once_per_proposal(api, server, monkeypatch, capsys, kind):
    other, _, baseline = setup(api, server, monkeypatch, ["q"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "Old"}]
        if kind == "duplicates":
            person["emailAddresses"].append({"value": "shared@example.com"})
    address = "new@example.com" if kind == "addition" else "shared@example.com"
    value = address if kind == "remove-label" else address + " - New"
    args = ["add-email", "--name", "Example", "--add", value]
    if kind == "approved":
        args.append("--replace-existing")
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "Conflict decision needed" not in out
    pending = kind in {"label", "remove-label", "duplicates"}
    explanation = (
        "You’ll choose whether to replace or keep existing entries for selected conflicts."
    )
    assert out.count(explanation) == int(pending)
    if kind in {"label", "remove-label"}:
        target = "(no label)" if kind == "remove-label" else "New"
        assert out.count(f"Label differs: Old → {target}") == 2
        assert "Change label:" not in out and "Remove label:" not in out
    if kind == "duplicates":
        assert out.count("Duplicate entries: 2") == 2
    assert server.writes == baseline

"""Batch email removal keeps occurrence identity and contact boundaries."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup


def prepare(api, server, monkeypatch, answers=None):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    values = [
        {"value": "shared@example.com", "type": "work", "metadata": {"primary": True}},
        {"value": "SHARED@example.com", "type": "other"},
        {"value": "unique@example.com"},
    ]
    server.person["emailAddresses"] = deepcopy(values)
    other["emailAddresses"] = deepcopy(values)
    return other, baseline


def test_combined_file_dedup(api, server, monkeypatch, tmp_path):
    other, baseline = prepare(api, server, monkeypatch)
    path = tmp_path / "targets.txt"
    path.write_text("\ufeff# targets\nc123\nc456\n")
    assert (
        cli.main(
            [
                "remove-email",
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
        assert [e["value"] for e in person["emailAddresses"]] == [
            "shared@example.com",
            "unique@example.com",
        ]
        assert person["emailAddresses"][0]["type"] == "work"
    assert server.writes == baseline + 2


def test_partial_duplicate_selection(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch, ["2", "y"])
    before = deepcopy(server.person)
    assert cli.main(["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates"]) == 0
    assert server.person == before
    assert len(other["emailAddresses"]) == 2
    assert server.writes == baseline + 1


def test_search_pattern_preview(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch)
    assert cli.main(["remove-email", "--name", "Example", "--remove", "*@example.com"]) == 0
    assert server.writes == baseline
    assert "6 email entries" in capsys.readouterr().out


@pytest.mark.parametrize("answers", [["q"], ["all", "n", "q"]])
def test_cancel_never_writes(api, server, monkeypatch, answers):
    _, baseline = prepare(api, server, monkeypatch, answers)
    assert cli.main(["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates"]) == 0
    assert server.writes == baseline


def test_patterns_overlap_remove_every_entry_once(api, server, monkeypatch, tmp_path):
    other, baseline = prepare(api, server, monkeypatch)
    path = tmp_path / "remove.txt"
    path.write_text("# patterns\n*@example.com - ignored\n")
    original = deepcopy(server.person)
    assert (
        cli.main(
            [
                "remove-email",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--remove-file",
                str(path),
                "--remove",
                "SHARED@example.com",
                "--apply",
            ]
        )
        == 0
    )
    assert server.person["emailAddresses"] == other["emailAddresses"] == []
    assert server.person["phoneNumbers"] == original["phoneNumbers"]
    assert server.writes == baseline + 2


def test_identical_occurrences_and_primary_survivor(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch)
    server.person["emailAddresses"] = [
        {"value": "a@example.com"},
        {"value": "a@example.com"},
        {"value": "A@example.com", "type": "primary", "metadata": {"sourcePrimary": True}},
    ]
    other["emailAddresses"] = [{"value": "a@example.com", "type": "other contact"}]
    assert (
        cli.main(
            ["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == 0
    )
    assert len(server.person["emailAddresses"]) == 1
    assert server.person["emailAddresses"][0]["type"] == "primary"
    assert other["emailAddresses"] == [{"value": "a@example.com", "type": "other contact"}]
    assert server.writes == baseline + 1


def test_primary_can_be_selected_in_explicit_removal(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch, ["1", "y"])
    original_other = deepcopy(other)
    assert (
        cli.main(
            [
                "remove-email",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--remove",
                "shared@example.com",
            ]
        )
        == 0
    )
    assert server.person["emailAddresses"][0]["type"] == "other"
    assert other == original_other
    assert server.writes == baseline + 1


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
    real_apply, real_get, real_write = api.apply_email_change, api.get_contact, api.write
    started = False
    wrote = False

    def apply(person, body, verify):
        nonlocal started
        started = True
        if person["resourceName"] == "people/c123":
            if kind == "stale":
                server.person["emailAddresses"].append({"value": "new@example.com"})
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
            ["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == code
    )
    assert len(other["emailAddresses"]) == (2 if continues else 3)
    output = capsys.readouterr().out
    assert ("1 not attempted" in output) == (not continues)
    assert "0 not attempted" not in output
    assert "\nContacts needing attention:" in output
    if "Completed changes remain saved." in output:
        assert "\nCompleted changes remain saved." in output
    if kind == "stale":
        assert server.person["emailAddresses"][-1]["value"] == "new@example.com"
        assert server.writes == baseline + 1
    if kind == "interrupt":
        assert "1 unverified" in output


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--exact"],
        ["--contact-file", "missing.txt"],
        ["--contact", "c123", "--company", "Example"],
    ],
)
def test_bad_targets_before_auth(monkeypatch, args):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["remove-email", "--duplicates", *args]) == 1


@pytest.mark.parametrize("flag", ["--remove", "--remove-file"])
def test_duplicate_mode_exclusive(monkeypatch, flag):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    with pytest.raises(SystemExit) as error:
        cli.main(["remove-email", "--company", "Example", "--duplicates", flag, "x@example.com"])
    assert error.value.code == 2


def test_all_reads_before_writes(api, server, monkeypatch):
    from contacts_cli.errors import SyncError

    _, baseline = prepare(api, server, monkeypatch)
    real = api.get_contact

    def get(resource, *args, **kwargs):
        if resource == "people/c456":
            raise SyncError("preview unavailable")
        return real(resource, *args, **kwargs)

    monkeypatch.setattr(api, "get_contact", get)
    assert (
        cli.main(
            ["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == 1
    )
    assert server.writes == baseline


def test_no_duplicates_across_contacts(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch)
    for person in (server.person, other):
        person["emailAddresses"] = [
            {"value": "shared@example.com"},
            {"value": "shared+tag@example.com"},
            {"value": "s.hared@example.com"},
        ]
    assert (
        cli.main(
            ["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == 0
    )
    assert server.writes == baseline
    assert "No duplicate email entries found across 2 contacts" in capsys.readouterr().out


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "q", "12", "y"]])
def test_compact_views_preserve_hidden_occurrence(api, server, monkeypatch, answers, capsys):
    other, baseline = prepare(api, server, monkeypatch, answers)
    argv = ["remove-email", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    assert cli.main([*argv, "--duplicates"]) == 0
    assert len(server.created["people/c1009"]["emailAddresses"]) == 2
    assert len(server.person["emailAddresses"]) == len(other["emailAddresses"]) == 3
    assert server.writes == baseline + 1
    assert "12. SHARED@example.com" in capsys.readouterr().out


def test_kept_number_cannot_be_selected(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch, ["3", "q"])
    assert cli.main(["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates"]) == 0
    assert server.writes == baseline
    assert "Use only item numbers from this list." in capsys.readouterr().out


@pytest.mark.parametrize("answers,expected", [(None, 1), (["s"], 0), (["q"], 0)])
def test_ambiguity_not_approved_by_apply(api, server, monkeypatch, answers, expected):
    other, baseline = prepare(api, server, monkeypatch, answers)
    other["names"] = deepcopy(server.person["names"])
    assert (
        cli.main(["remove-email", "--contact", "Jane Example", "--duplicates", "--apply"])
        == expected
    )
    assert server.writes == baseline


def test_not_found_grouped_and_noop(api, server, monkeypatch, capsys):
    _, baseline = prepare(api, server, monkeypatch)
    assert (
        cli.main(
            [
                "remove-email",
                "--contact",
                "missing@example.org",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--remove",
                "*@missing.org",
                "--apply",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Not found by contact: 2 contacts" in output
    assert "No matching email entries:" not in output
    assert "Jane Example" in output and "Other Example" in output
    assert output.count("*@missing.org") == 2
    assert "Informational only" not in output
    assert server.writes == baseline


def test_email_filter_distinct_from_removal(api, server, monkeypatch):
    other, baseline = prepare(api, server, monkeypatch)
    assert (
        cli.main(
            [
                "remove-email",
                "--email",
                "shared@example.com",
                "--remove",
                "unique@example.com",
                "--apply",
            ]
        )
        == 0
    )
    for person in (server.person, other):
        assert len(person["emailAddresses"]) == 2
        assert all(e["value"].lower() == "shared@example.com" for e in person["emailAddresses"])
    assert server.writes == baseline + 2


def test_pattern_never_reexpanded_after_preview(api, server, monkeypatch):
    _, baseline = prepare(api, server, monkeypatch)
    real = api.apply_email_change

    def apply(person, body, verify):
        if person["resourceName"] == "people/c123":
            server.person["emailAddresses"].append({"value": "late@example.com"})
        return real(person, body, verify)

    monkeypatch.setattr(api, "apply_email_change", apply)
    assert (
        cli.main(
            ["remove-email", "--contact", "c123", "--contact", "c456", "--remove", "*", "--apply"]
        )
        == 1
    )
    assert server.person["emailAddresses"][-1]["value"] == "late@example.com"
    assert len(server.person["emailAddresses"]) == 4
    assert server.writes == baseline + 1


@pytest.mark.parametrize("interactive", [True, False])
@pytest.mark.parametrize("apply", [True, False])
def test_no_duplicates_summary_has_no_list_or_prompt(
    api, server, monkeypatch, capsys, interactive, apply
):
    other, baseline = prepare(api, server, monkeypatch, [] if interactive else None)
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com"}]
    argv = ["remove-email", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        server.created[resource] = person
        argv += ["--contact", resource]
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("all-clear result must not prompt"))
    assert cli.main([*argv, "--duplicates", *(["--apply"] if apply else [])]) == 0
    out = capsys.readouterr().out
    assert "No duplicate email entries found across 12 contacts; no changes made." in out
    assert "Proposed removals" not in out
    assert "Removing:" not in out
    assert "View full" not in out and "View pages" not in out
    assert "Jane Example" not in out and "Other Example" not in out
    assert server.writes == baseline


def test_only_removals_numbered_not_kept_or_contacts(api, server, monkeypatch, capsys):
    other, baseline = prepare(api, server, monkeypatch, ["3", "1", "y"])
    server.person["emailAddresses"].append({"value": "shared@example.com"})
    other["emailAddresses"] = [{"value": "unique@example.com"}]
    assert cli.main(["remove-email", "--name", "Example", "--duplicates"]) == 0
    output = capsys.readouterr().out
    assert "1. SHARED@example.com — other" in output
    assert "  - shared@example.com — work (primary) — Jane Example" in output
    assert "  - Other Example (c456)" in output
    assert "Informational only" not in output
    assert "Use only item numbers from this list." in output
    assert len(server.person["emailAddresses"]) == 3
    assert server.writes == baseline + 1


def test_preview_block_timestamp_and_fresh_subset(api, server, monkeypatch, capsys):
    import re

    _, baseline = prepare(api, server, monkeypatch, ["1", "q"])
    assert cli.main(["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"\[\d{2}:\d{2}:\d{2}\] Proposed removals:", out)
    assert "\nKept entries:" in out
    assert re.search(r"\[\d{2}:\d{2}:\d{2}\] Choose email entries:", out)
    assert re.search(r"\[\d{2}:\d{2}:\d{2}\] Selected removals:", out)
    assert server.writes == baseline


def test_preview_spacing_and_completion_block(api, server, monkeypatch, capsys):
    import re

    other, baseline = prepare(api, server, monkeypatch)
    other["emailAddresses"] = [{"value": "unique@example.com"}]
    assert (
        cli.main(
            ["remove-email", "--contact", "c123", "--contact", "c456", "--duplicates", "--apply"]
        )
        == 0
    )
    captured = capsys.readouterr()
    out = captured.out
    assert "\n\nKept entries:" in out
    assert "\n\nNo duplicate email entries:" in out
    assert re.search(
        r"\[\d{2}:\d{2}:\d{2}\] Removed and verified 1 email entry from 1 contact.", out
    )
    assert "Contacts: 1 verified;" not in out
    assert "\nLeft 1 contact unchanged." in out
    assert re.search(r"\[\d{2}:\d{2}:\d{2}\] Active time:", captured.err)
    assert server.writes == baseline + 1

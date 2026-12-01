"""Identifier listing shares batch resolution without mutating contacts."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.duplicate import READ_FIELDS
from tests.test_contact_resolution import setup


@pytest.mark.parametrize("full", [False, True])
def test_ids_file_order_dedup_and_no_scan(full, api, server, monkeypatch, tmp_path, capsys):
    other, _, baseline = setup(api, server, monkeypatch)
    server.person["userDefined"] = [{"key": "Status", "value": "Active"}]
    before = deepcopy((server.person, other))
    path = tmp_path / "contacts.txt"
    path.write_text("\ufeff# Test contacts\nc123\n\nc456\n")
    monkeypatch.setattr(
        "contacts_cli.contact_resolution.read_match_contacts", lambda *a, **kw: pytest.fail("scan")
    )
    server.calls.clear()
    args = ["list-contact", "--contact", "c456", "--contact-file", str(path)]
    assert cli.main(args + (["--all-fields"] if full else [])) == 0
    out = capsys.readouterr().out
    assert out.index("1. Other Example") < out.index("2. Jane Example")
    assert ("Custom field: Status: Active" in out) == full
    reads = [c for c in server.calls if c[1] == "/v1/people:batchGet"]
    assert [c[2]["resourceNames"] for c in reads] == [["people/c456"], ["people/c123"]]
    assert all((c[2]["personFields"] == [READ_FIELDS]) == full for c in reads)
    assert server.writes == baseline and (server.person, other) == before


def test_identifier_overlap_and_unmatched(api, server, monkeypatch, capsys):
    _, _, baseline = setup(api, server, monkeypatch)
    assert (
        cli.main(
            [
                "list-contact",
                "--contact",
                "Jane Example",
                "--contact",
                "jane@example.com",
                "--contact",
                "Missing Example",
            ]
        )
        == 0
    )
    text = capsys.readouterr().out
    assert text.count("1. Jane Example") == 1
    assert "Unmatched inputs" in text and "Overlapping inputs" in text
    assert server.writes == baseline


@pytest.mark.parametrize(
    "args",
    [
        ["--contact", "c123", "--search", "Jane"],
        ["--contact", "c123", "--exact"],
        ["--contact", ""],
        ["--contact-file", "/does/not/exist"],
        [],
    ],
)
def test_invalid_targets_before_auth(args, monkeypatch):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("authorization"))
    assert cli.main(["list-contact", *args]) == 1


@pytest.mark.parametrize(
    "answers,expected",
    [(["2"], "2. Jane Example (c456)"), (["q"], "Cancelled"), (["s"], "No contacts selected")],
)
def test_ambiguous_name_selection_skip_cancel(answers, expected, api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    other["names"] = deepcopy(server.person["names"])
    assert cli.main(["list-contacts", "--contact", "Jane Example"]) == 0
    out = capsys.readouterr().out
    assert expected in out
    assert server.writes == baseline


def test_ambiguous_noninteractive_does_not_choose(api, server, monkeypatch):
    other, _, baseline = setup(api, server, monkeypatch)
    other["names"] = deepcopy(server.person["names"])
    assert cli.main(["list-contact", "--contact", "Jane Example"]) == 1
    assert server.writes == baseline


def test_missing_id_skipped_while_other_is_listed(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch)
    assert cli.main(["list-contact", "--contact", "c999", "--contact", "c123"]) == 0
    out = capsys.readouterr().out
    assert "contact not found" in out and "2. Jane Example" in out


def test_partial_name_remains_search_only(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch)
    assert cli.main(["list-contact", "--contact", "Jane"]) == 0
    assert "No contacts selected" in capsys.readouterr().out
    assert cli.main(["list-contact", "--search", "Jane"]) == 0
    assert "1. Jane Example" in capsys.readouterr().out

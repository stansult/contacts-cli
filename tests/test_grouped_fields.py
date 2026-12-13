"""Explicit inline property groups share the partial Person entry contract."""

import json

import pytest

from contacts_cli import cli
from contacts_cli.field_inputs import load_field_edits


@pytest.mark.parametrize("remove", [False, True])
@pytest.mark.parametrize(
    "group,field,entry",
    [
        (
            ["company", "Example", "title", "Engineer", "department", "Cloud"],
            "organizations",
            {"name": "Example", "title": "Engineer", "department": "Cloud"},
        ),
        (
            ["title", "Advisor", "company", "Example"],
            "organizations",
            {"name": "Example", "title": "Advisor"},
        ),
        (
            ["title", "Advisor", "name", "Example"],
            "organizations",
            {"name": "Example", "title": "Advisor"},
        ),
        (
            ["organization", "Example", "organizations.current", "false", "startDate.year", "2020"],
            "organizations",
            {"name": "Example", "current": False, "startDate": {"year": 2020}},
        ),
        (
            ["organizations.name", "Example", "organizations.title", "Advisor"],
            "organizations",
            {"name": "Example", "title": "Advisor"},
        ),
        (
            [
                "street",
                "123 Main",
                "city",
                "Boston",
                "state",
                "MA",
                "zip",
                "02108",
                "country",
                "US",
            ],
            "addresses",
            {
                "streetAddress": "123 Main",
                "city": "Boston",
                "region": "MA",
                "postalCode": "02108",
                "country": "US",
            },
        ),
        (
            ["email", "a@example.com", "type", "work", "displayName", "Test"],
            "emailAddresses",
            {"value": "a@example.com", "type": "work", "displayName": "Test"},
        ),
        (
            ["phone", "+1 202-555-0123", "type", "mobile"],
            "phoneNumbers",
            {"value": "+1 202-555-0123", "type": "mobile"},
        ),
        (
            ["birthdays.date.year", "1990", "date.month", "5", "date.day", "15"],
            "birthdays",
            {"date": {"year": 1990, "month": 5, "day": 15}},
        ),
        (
            ["events.date", '{"year":2020}', "type", "work"],
            "events",
            {"date": {"year": 2020}, "type": "work"},
        ),
        (
            ["userDefined.key", "Status", "value", "001"],
            "userDefined",
            {"key": "Status", "value": "001"},
        ),
        (["name", "Jane Example"], "names", {"unstructuredName": "Jane Example"}),
        (
            ["website", "https://example.com", "type", "work"],
            "urls",
            {"value": "https://example.com", "type": "work"},
        ),
        (["url", "https://example.com"], "urls", {"value": "https://example.com"}),
        (["note", "null"], "biographies", {"value": "null"}),
        (["notes", "001"], "biographies", {"value": "001"}),
        (["nickname", "Jane"], "nicknames", {"value": "Jane"}),
    ],
)
def test_group_matches_one_file_entry(tmp_path, group, field, entry, remove):
    path = tmp_path / "edit.json"
    path.write_text(json.dumps({field: [entry]}))
    assert load_field_edits(None, fields=[group], remove=remove) == load_field_edits(
        path, remove=remove
    )


@pytest.mark.parametrize("command", ["add-field", "remove-field"])
@pytest.mark.parametrize(
    "group,reason",
    [
        (["company", "Example", "organization", "Other"], "duplicate"),
        (["company", "Example", "organizations.name", "Other"], "duplicate"),
        (["company", "Example", "email", "a@example.com"], "another --field"),
        (["email", "a@example.com", "phoneNumbers.type", "work"], "another --field"),
        (["organizations", '{"name":"Example"}', "title", "Advisor"], "object"),
        (["type", "work"], "list-fields"),
        (["birthdays.date.year", "1990", "month", "2"], "list-fields birthdays"),
        (["events.date", '{"year":2020}', "date.month", "2"], "overlap"),
        (["events.date.month", "2", "date", '{"year":2020}'], "overlap"),
        (["company", "Example", "metadata.primary", "true"], "generated"),
        (["company", "Example", "current", "1"], "true or false"),
    ],
)
def test_invalid_group_stops_before_authorization(command, group, reason, monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    assert cli.main([command, "--contact", "c123", "--field", *group, "--apply"]) == 1
    assert reason in capsys.readouterr().err


def test_missing_final_value(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    with pytest.raises(SystemExit) as exc:
        cli.main(
            ["add-field", "--contact", "c123", "--field", "company", "Example", "title", "--apply"]
        )
    assert exc.value.code == 2
    message = capsys.readouterr().err
    assert "missing value for 'title'" in message
    assert "usage: " in message and "add-field [-h]" in message
    assert "collect-contact" not in message


def test_grouped_edits_and_removal(api, server, monkeypatch):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: api)
    server.person["organizations"] = [{"name": "Unrelated", "title": "Engineer"}]
    args = ["--contact", "c123", "--field", "company", "Example", "title", "Engineer", "--apply"]
    assert cli.main(["add-fields", *args, "--field", "organizations.name", "Second"]) == 0
    assert server.person["organizations"] == [
        {"name": "Unrelated", "title": "Engineer"},
        {"name": "Example", "title": "Engineer"},
        {"name": "Second"},
    ]
    assert cli.main(["remove-fields", *args]) == 0
    assert server.person["organizations"] == [
        {"name": "Unrelated", "title": "Engineer"},
        {"name": "Second"},
    ]
    assert server.writes == 2


def test_offline_alias_reference(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    assert cli.main(["list-fields", "company"]) == 0
    out = capsys.readouterr().out
    assert "company → organizations.name" in out
    assert "--field company 'Example Company' title Advisor" in out
    assert cli.main(["list-fields"]) == 0
    assert "company, organization" in capsys.readouterr().out


def test_clear_requires_canonical_collection(monkeypatch):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["remove-field", "--contact", "c123", "--clear", "company"])
    assert exc.value.code == 2


def test_alias_selectors_cannot_overlap_clear(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    assert (
        cli.main(
            [
                "remove-field",
                "--contact",
                "c123",
                "--field",
                "company",
                "Example",
                "--clear",
                "organizations",
            ]
        )
        == 1
    )
    assert "cannot combine --clear" in capsys.readouterr().err


def test_aliases_are_inline_only(tmp_path):
    from contacts_cli.errors import SyncError

    path = tmp_path / "edit.json"
    path.write_text('{"company":[{"name":"Example"}]}')
    with pytest.raises(SyncError, match="unsupported edit field"):
        load_field_edits(path)


def test_option_like_text_uses_object_form(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    with pytest.raises(SystemExit):
        cli.main(["add-field", "--contact", "c123", "--field", "notes", "--apply"])
    assert "missing value" in capsys.readouterr().err
    assert load_field_edits(None, fields=[["biographies", '{"value":"--apply"}']])[0] == {
        "biographies": [{"value": "--apply"}]
    }

"""Inline edits share the JSON contract; field discovery stays entirely local."""

import json

import pytest

from contacts_cli import cli
from contacts_cli.errors import SyncError
from contacts_cli.field_inputs import load_field_edits


def test_repeated_paths_are_independent_entries():
    assert load_field_edits(
        None,
        fields=[
            ("organizations.name", "Example Company"),
            ("organizations.name", "Another Company"),
        ],
    ) == ({"organizations": [{"name": "Example Company"}, {"name": "Another Company"}]}, [])


@pytest.mark.parametrize("command", ["list-field", "list-fields"])
def test_field_discovery_local(command, monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("Google access"))
    assert cli.main([command, "organizations"]) == 0
    out = capsys.readouterr().out
    assert "organizations.name" in out
    assert "organizations.current" in out
    assert "organizations.startDate.year" in out
    assert "whole entries" in out
    assert "metadata" not in out
    assert "formattedType" not in out


def test_inline_add_reaches_existing_editor(api, server, monkeypatch):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: api)
    assert (
        cli.main(
            [
                "add-field",
                "--contact",
                "c123",
                "--field",
                "organizations.name",
                "Example Company",
                "--apply",
            ]
        )
        == 0
    )
    assert {"name": "Example Company"} in server.person["organizations"]
    assert server.writes == 1


@pytest.mark.parametrize("remove", [False, True])
def test_inline_object_matches_file_validation(tmp_path, remove):
    entry = {
        "name": "Example Company",
        "title": "Advisor",
        "current": False,
        "startDate": {"year": 2020},
    }
    path = tmp_path / "edit.json"
    path.write_text(json.dumps({"organizations": [entry]}))
    assert load_field_edits(
        None, fields=[("organizations", json.dumps(entry))], remove=remove
    ) == load_field_edits(path, remove=remove)


@pytest.mark.parametrize(
    "path,value,expected",
    [
        ("events.date.year", "2020", {"events": [{"date": {"year": 2020}}]}),
        ("organizations.current", "false", {"organizations": [{"current": False}]}),
        (
            "organizations.fullTimeEquivalentMillipercent",
            "50000",
            {"organizations": [{"fullTimeEquivalentMillipercent": 50000}]},
        ),
        ("userDefined.value", "001", {"userDefined": [{"value": "001"}]}),
        ("userDefined.value", "null", {"userDefined": [{"value": "null"}]}),
        ("biographies.value", '{"literal":true}', {"biographies": [{"value": '{"literal":true}'}]}),
        ("events.date", '{"month":2}', {"events": [{"date": {"month": 2}}]}),
    ],
)
def test_schema_types_and_literal_text(path, value, expected):
    assert load_field_edits(None, fields=[(path, value)], remove=True) == (expected, [])


@pytest.mark.parametrize(
    "path,value",
    [
        ("compnay", "Example"),
        ("organizations", "Example"),
        ("organizations", "[]"),
        ("organizations", "{}"),
        ("organizations", "null"),
        ("organizations", '{"name":"One","name":"Two"}'),
        ("organizations", '{"name":NaN}'),
        ("organizations", '{"name":"Example","metadata":{"primary":true}}'),
        ("organizations.name", " "),
        ("organizations..name", "Example"),
        ("organizations.0.name", "Example"),
        ("organizations.name.extra", "Example"),
        ("organizations.missing", "Example"),
        ("organizations.metadata.primary", "true"),
        ("names.displayName", "Generated"),
        ("phoneNumbers.canonicalForm", "+12025550142"),
        ("birthdays.text", "Tuesday"),
        ("organizations.current", "yes"),
        ("organizations.current", "1"),
        ("events.date.year", "true"),
        ("events.date.year", "2020.0"),
        ("events.date.year", "10000"),
        ("events.date", '{"month":2,"day":30}'),
        ("addresses.countryCode", "usa"),
        ("emailAddresses.value", "not-an-email"),
    ],
)
def test_bad_inline_input_before_google(path, value, monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("Google access"))
    assert cli.main(["remove-field", "--contact", "c123", "--field", path, value]) == 1
    assert "Error:" in capsys.readouterr().err


def test_required_properties_and_singletons():
    with pytest.raises(SyncError, match="required field"):
        load_field_edits(None, fields=[("urls.type", "work")])
    assert load_field_edits(None, fields=[("urls.type", "work")], remove=True)[0]
    with pytest.raises(SyncError, match="only one supplied entry"):
        load_field_edits(
            None, fields=[("names.givenName", "Jane"), ("names.familyName", "Example")]
        )
    assert load_field_edits(
        None, fields=[("names", '{"givenName":"Jane","familyName":"Example"}')]
    )[0]


def test_clear_and_input_sources(tmp_path):
    fields = [("organizations.name", "Example")]
    assert load_field_edits(None, fields=fields, remove=True, clear=["urls"])[1] == ["urls"]
    with pytest.raises(SyncError, match="cannot combine --clear"):
        load_field_edits(None, fields=fields, remove=True, clear=["organizations"])
    path = tmp_path / "unused.json"
    with pytest.raises(SyncError, match="--field.*--file"):
        load_field_edits(path, fields=fields)


@pytest.mark.parametrize("command", ["add-field", "remove-field"])
def test_parser_rejects_mixed_or_incomplete_inline_input(command, monkeypatch):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("Google access"))
    for extra in [
        ["--field", "organizations.name"],
        ["--field", "organizations.name", "Example", "--file", "unused.json"],
    ]:
        with pytest.raises(SystemExit) as exc:
            cli.main([command, "--contact", "c123", *extra])
        assert exc.value.code == 2


@pytest.mark.parametrize(
    "field,entry",
    [
        ("names", {"givenName": "Jane", "familyName": "Example"}),
        ("organizations", {"name": "Example", "current": True, "startDate": {"year": 2020}}),
        (
            "addresses",
            {"streetAddress": "123 Example Street", "city": "Example City", "countryCode": "US"},
        ),
        ("urls", {"value": "https://example.com", "type": "work"}),
        ("biographies", {"value": "Plain notes", "contentType": "TEXT_PLAIN"}),
        ("birthdays", {"date": {"month": 2, "day": 3}}),
        ("events", {"date": {"year": 2020}, "type": "anniversary"}),
        ("nicknames", {"value": "Example", "type": "SHORT_NAME"}),
        ("userDefined", {"key": "Status", "value": "Active"}),
        ("emailAddresses", {"value": "jane@example.com", "type": "work"}),
        ("phoneNumbers", {"value": "+1 202-555-0142 ext. 42", "type": "work"}),
    ],
)
@pytest.mark.parametrize("remove", [False, True])
def test_all_supported_fields_equivalent_to_json_file(field, entry, remove, tmp_path):
    path = tmp_path / "fields.json"
    path.write_text(json.dumps({field: [entry]}))
    assert load_field_edits(
        None, fields=[(field, json.dumps(entry))], remove=remove
    ) == load_field_edits(path, remove=remove)


def test_independent_selector_paths_are_or_objects_are_and(api, server, monkeypatch):
    from copy import deepcopy

    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: api)
    entries = [
        {"name": "Example", "title": "Advisor", "department": "Preserve"},
        {"name": "Example", "title": "Engineer"},
        {"name": "Other", "title": "Advisor"},
    ]
    server.person["organizations"] = deepcopy(entries)
    original = deepcopy(server.person)
    args = ["remove-field", "--contact", "c123", "--apply"]
    assert (
        cli.main(
            args + ["--field", "organizations", json.dumps({"name": "Example", "title": "Advisor"})]
        )
        == 0
    )
    assert server.person["organizations"] == entries[1:]
    # Independent selectors now remove Example/Engineer OR Other/Advisor.
    assert (
        cli.main(
            args
            + [
                "--field",
                "organizations.name",
                "Example",
                "--field",
                "organizations.title",
                "Advisor",
            ]
        )
        == 0
    )
    assert not server.person.get("organizations")
    for field in original.keys() - {"organizations", "metadata", "etag"}:
        assert server.person[field] == original[field]
    assert server.writes == 2


def test_partial_dates_clear_and_subset_preserve_unselected(api, server, monkeypatch):
    from .test_contact_resolution import setup

    _, _, baseline = setup(api, server, monkeypatch, ["1", "y"])
    events = [
        {"date": {"year": 2020, "month": 2, "day": 3}, "type": "anniversary"},
        {"date": {"year": 2021, "month": 2, "day": 3}, "type": "other"},
    ]
    server.person["events"] = events.copy()
    server.person["nicknames"] = [{"value": "Keep"}]
    assert (
        cli.main(
            [
                "remove-field",
                "--contact",
                "c123",
                "--field",
                "events.date.year",
                "2020",
                "--clear",
                "nicknames",
            ]
        )
        == 0
    )
    assert server.person["events"] == events[1:]
    assert server.person["nicknames"] == [{"value": "Keep"}]
    assert server.writes == baseline + 1


def test_literal_label_syntax_not_specialized_input():
    with pytest.raises(SyncError, match="email address"):
        load_field_edits(None, fields=[("emailAddresses.value", "jane@example.com - work")])
    assert load_field_edits(None, fields=[("organizations.name", "Example - work")])[0] == {
        "organizations": [{"name": "Example - work"}]
    }


def test_empty_inputs_and_clear_are_explicit():
    with pytest.raises(SyncError, match="Supply --field or --file or --clear"):
        load_field_edits(None, remove=True)
    with pytest.raises(SyncError, match="only supported by remove-field"):
        load_field_edits(None, clear=["urls"])
    with pytest.raises(SyncError, match="supports only"):
        load_field_edits(None, remove=True, clear=["urls.value"])
    assert load_field_edits(None, remove=True, clear=["urls", "urls"]) == ({}, ["urls"])


def test_discovery_examples_and_hidden_properties():
    from contacts_cli.field_inputs import EDIT_FIELDS, FIELD_ALIASES
    from contacts_cli.field_reference import EXAMPLES, property_rows
    from contacts_cli.field_schema import entry_schema, people_schemas

    schemas = people_schemas()
    assert set(EXAMPLES) == set(EDIT_FIELDS)
    for field, group in EXAMPLES.items():
        for remove in (False, True):
            edits, _ = load_field_edits(None, fields=[group], remove=remove)
            assert list(edits) == [field]
            assert len(edits[field]) == 1
        paths = {p for p, _ in property_rows(entry_schema(field, schemas), schemas, field)}
        assert not any(
            ".metadata" in p or p.endswith((".canonicalForm", ".formattedType")) for p in paths
        )
        if field == "names":
            assert "names.displayName" not in paths
        if field == "birthdays":
            assert "birthdays.text" not in paths
        for path in FIELD_ALIASES.values():
            if path.startswith(field + "."):
                assert path in paths
        for name in edits[field][0]:
            assert f"{field}.{name}" in paths


def test_deep_json_rejected_without_recursion_crash(monkeypatch):
    from contacts_cli import field_schema

    def too_deep(*args, **kwargs):
        raise RecursionError

    monkeypatch.setattr(field_schema.json, "loads", too_deep)
    with pytest.raises(SyncError, match="nesting is too deep"):
        field_schema.json_value("{}", "inline object")


def test_narrow_reference_first_page_has_properties(monkeypatch):
    import os
    import sys

    from tests.transcript_capture import Answers, TranscriptStream, screen_text

    stream = TranscriptStream()
    for name in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, name, stream)
    monkeypatch.setattr("builtins.input", Answers(stream, ["p", "q", "q"]))
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **_: os.terminal_size((38, 12))
    )
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("Google access"))
    assert cli.main(["list-fields", "organizations"]) == 0
    first_page = screen_text(stream.getvalue()).split("Page 1 of", 1)[1].split("Enter/n:", 1)[0]
    assert "organizations.costCenter" in first_page


def test_field_reference_order(capsys):
    assert cli.main(["list-fields", "company"]) == 0
    out = capsys.readouterr().out
    markers = [
        "Company (organizations)",
        "Examples:",
        "company → organizations.name",
        "Writable property paths",
        "Add: supply at least one of name, title, department.",
        "Remove:",
    ]
    positions = [out.index(marker) for marker in markers]
    assert positions == sorted(positions)


@pytest.mark.parametrize(
    "width,height,compact",
    [
        (80, 24, False),
        (80, 20, False),
        (80, 19, True),
        (140, 40, False),
        (40, 60, False),
        (40, 14, True),
        (80, 12, True),
    ],
)
def test_catalog_fits_terminal(monkeypatch, width, height, compact):
    import sys

    from contacts_cli.field_inputs import EDIT_FIELDS
    from tests.transcript_capture import Answers, TranscriptStream, screen_text

    stream = TranscriptStream()
    for name in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, name, stream)
    monkeypatch.setenv("COLUMNS", str(width))
    monkeypatch.setenv("LINES", str(height))
    answers = Answers(stream, ["v"] if compact else [])
    monkeypatch.setattr("builtins.input", answers)
    assert cli.main(["list-fields"]) == 0
    answers.assert_finished()
    out = screen_text(stream.getvalue())
    assert "No Google access" not in out and "Editable fields: 11" in out
    assert ("View full list" in out) == compact
    assert all(field in out for field in EDIT_FIELDS)
    assert "list-fields company" in out
    if compact:
        preview = out.split("Choose an option")[0]
        assert "Company (organizations)" in preview and "9 more fields" in preview
        assert len(preview.splitlines()) + 1 <= height
    if not compact:
        assert len(out.splitlines()) <= height
        assert max(map(len, out.splitlines())) <= width
        assert ("Google field" in out) == (width >= 80)


def test_redirected_catalog_never_truncates(monkeypatch, capsys):
    monkeypatch.setenv("LINES", "10")
    monkeypatch.setenv("COLUMNS", "38")
    assert cli.main(["list-fields"]) == 0
    text = capsys.readouterr().out
    assert "Company (organizations)" in text and "Phone (phoneNumbers)" in text
    assert "View full list" not in text and "more fields" not in text

"""Input errors identify the user's input, not the parser's unrelated workflow."""

from unittest.mock import MagicMock

import pytest

from contacts_cli import cli, contact_matches
from contacts_cli.contact_inputs import load_contact_inputs
from contacts_cli.core import parse_from_details
from contacts_cli.errors import SyncError
from contacts_cli.field_inputs import load_field_edits


@pytest.mark.parametrize("command", ["list-contact", "remove-contact"])
@pytest.mark.parametrize("value", ["example.com", "Name <person@example.com>"])
def test_filter_error_before_authorization(command, value, monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("authorization"))
    assert cli.main([command, "--email", value]) == 1
    text = capsys.readouterr().err
    assert "--email" in text and repr(value) in text
    assert "email address" in text and "From header" not in text


@pytest.mark.parametrize("command,option", [("add-email", "--add"), ("remove-email", "--remove")])
@pytest.mark.parametrize("from_file", [False, True])
def test_edit_error_keeps_input_origin(command, option, from_file, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("authorization"))
    path = tmp_path / "addresses.txt"
    path.write_text("# comment\nexample.com\n")
    args = [option + "-file", str(path)] if from_file else [option, "example.com"]
    assert cli.main([command, "--contact", "c123", *args]) == 1
    text = capsys.readouterr().err
    assert (f"{path}:2" if from_file else f"{option} #1") in text
    assert "complete email address" in text and "From header" not in text


def test_controls_have_email_context_but_gmail_retains_header_context():
    from contacts_cli.address_inputs import bare_address

    with pytest.raises(SyncError, match="control character in email address"):
        bare_address("person@exam\x01ple.com")
    with pytest.raises(SyncError, match="From header"):
        parse_from_details(["example.com"])


@pytest.mark.parametrize("loader", [lambda p: load_contact_inputs(file=p), load_field_edits])
@pytest.mark.parametrize(
    "content,expected",
    [
        (None, "file not found"),
        (b"\xff", "must be UTF-8"),
        (b"{\n!", "invalid JSON at line 2"),
        (b'{"names":[],"names":[]}', "duplicate JSON key"),
        (b'{"names":NaN}', "invalid constant NaN"),
    ],
)
def test_json_failures_are_distinct(loader, content, expected, tmp_path):
    path = tmp_path / "input.json"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(SyncError) as error:
        loader(path)
    assert str(path) in str(error.value)
    assert expected in str(error.value)


@pytest.mark.parametrize("loader", [lambda p: load_contact_inputs(file=p), load_field_edits])
def test_unreadable_json_is_not_reported_as_invalid_json(loader, tmp_path):
    with pytest.raises(SyncError, match="could not read file"):
        loader(tmp_path)


@pytest.mark.parametrize(
    "response",
    [
        [],
        {"connections": [None]},
        {"connections": [{}]},
        {"connections": [{"resourceName": "people/c1", "metadata": []}]},
        {"connections": [{"resourceName": "people/c1", "names": "bad"}]},
        {"nextPageToken": ""},
    ],
)
def test_contact_read_errors_are_workflow_neutral(response, monkeypatch):
    monkeypatch.setattr(contact_matches, "execute", lambda request: response)
    with pytest.raises(SyncError) as error:
        contact_matches.read_match_contacts(MagicMock())
    text = str(error.value)
    assert "contact" in text.lower()
    assert "duplicate" not in text and "creation" not in text

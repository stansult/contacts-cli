"""Lookup and field reads explain their distinct purposes without changing data."""

import pytest

from contacts_cli import cli

from .test_batch_filters import arguments
from .test_contact_resolution import setup


@pytest.mark.parametrize(
    "command,field",
    [
        ("add-email", "email addresses"),
        ("remove-email", "email addresses"),
        ("list-email", "email addresses"),
        ("list-phone", "phone numbers"),
        ("remove-phone", "phone numbers"),
        ("format-phone", "phone numbers"),
        ("list-label", "contact labels"),
        ("add-label", "contact labels"),
        ("remove-label", "contact labels"),
        ("add-custom-field", "custom fields"),
        ("remove-custom-field", "custom fields"),
    ],
)
def test_matching_then_field_read(command, field, api, server, monkeypatch, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["q"])
    other["names"] = [{"displayName": "Jane Other"}]
    assert cli.main(arguments(command, ["--search", "Jane"])) == 0
    output = capsys.readouterr()
    text = output.out + output.err
    assert "Finding matching contacts" in text
    assert f"Reading current {field}" in text
    assert "Reading contacts for matching" not in text
    assert server.writes == baseline

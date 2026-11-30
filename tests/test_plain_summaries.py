"""Routine resolution is quiet; email outcomes explain only relevant results."""

import pytest

from contacts_cli.contact_resolution import resolve_contacts

from .test_contact_resolution import setup


@pytest.mark.parametrize("identifiers", [["Jane Example", "Other Example"], ["c123", "c456"]])
def test_clean_batch_needs_no_resolution_summary(api, server, monkeypatch, capsys, identifiers):
    setup(api, server, monkeypatch)
    assert len(resolve_contacts(api, identifiers, show_matches=False)) == 2
    out = capsys.readouterr().out
    assert "Inputs reviewed:" not in out
    assert "Contacts resolved:" not in out
    assert "Selected 2 contacts for review" not in out


@pytest.mark.parametrize(
    "remove,added,updated,removed,expected",
    [
        (False, 1, 0, 0, "Added and verified 1 email address on 1 contact."),
        (False, 0, 1, 0, "Updated and verified 1 email entry on 1 contact."),
        (False, 1, 1, 0, "Added 1 email address and updated 1 email entry; verified on 1 contact."),
        (True, 0, 0, 2, "Removed and verified 2 email entries from 1 contact."),
    ],
)
def test_email_completion(remove, added, updated, removed, expected, monkeypatch, capsys):
    from types import SimpleNamespace

    from contacts_cli import batch_email_edit as edit

    plan = SimpleNamespace(
        person={"resourceName": "people/c123"},
        emails=[],
        added=[None] * added,
        updates=[None] * updated,
        removed=[None] * removed,
    )
    monkeypatch.setattr(edit, "email_update_body", lambda *a: {})
    api = SimpleNamespace(apply_email_change=lambda *a: None)
    assert edit.save_changes(api, {1: plan}, unselected=1, remove=remove) == 0
    out = capsys.readouterr().out
    assert expected in out
    assert "Skipped 1 unselected contact." in out
    assert "0 failed" not in out and "0 updates" not in out

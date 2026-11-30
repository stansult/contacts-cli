"""Conflict review describes actual selected changes without misleading numbering."""

from types import SimpleNamespace

import pytest

from contacts_cli.batch_email_addition import count_text
from contacts_cli.email_conflicts import EmailConflictReview


@pytest.mark.parametrize(
    "added,updated,expected",
    [(1, 0, "1 addition"), (0, 2, "2 updates"), (1, 1, "1 addition; 1 update")],
)
def test_selected_counts_omit_zeros(added, updated, expected):
    assert count_text(added, updated) == expected


def test_single_entry_and_apply_all_explanation(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda: "a")
    review = EmailConflictReview(SimpleNamespace(apply=False), interactive=True, pending=2)
    assert review.resolve("a@example.com", [{"value": "a@example.com", "type": "old"}], "new")
    out = capsys.readouterr()
    assert "Existing email: a@example.com — old" in out.out
    assert "  1." not in out.out
    assert "combine duplicates" not in out.err
    assert "Selected requested changes for 2 conflicting emails" in out.out


@pytest.mark.parametrize("duplicates", [False, True])
def test_all_option_describes_later_duplicate_conflict(monkeypatch, capsys, duplicates):
    replies = iter(["k", "k"])
    monkeypatch.setattr("builtins.input", lambda: next(replies))
    review = EmailConflictReview(
        SimpleNamespace(apply=False),
        interactive=True,
        pending=2,
        pending_duplicates=int(duplicates),
    )
    assert not review.resolve("a@example.com", [{"value": "a@example.com", "type": "old"}], "new")
    first = capsys.readouterr()
    assert ("and combine duplicates" in first.err) == duplicates
    entries = [{"value": "b@example.com", "type": "old"}] * (2 if duplicates else 1)
    assert not review.resolve("b@example.com", entries, "new")
    second = capsys.readouterr()
    assert "  a " not in second.err
    if duplicates:
        assert "  - b@example.com — old" in second.out
        assert "duplicate of #" not in second.out


def test_one_straightforward_batch_change_omits_selected_summary(api, server, monkeypatch, capsys):
    from contacts_cli import cli

    from .test_contact_resolution import setup

    _, _, baseline = setup(api, server, monkeypatch, ["n"])
    server.person["emailAddresses"] = [{"value": "shared@example.com", "type": "test"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - test"]) == 0
    out = capsys.readouterr().out
    assert "Proposed email changes: 1 change" in out
    assert "Selected email changes:" not in out
    assert "Apply 1 email change to 1 contact?" in out
    assert server.writes == baseline


def test_batch_apply_all_has_one_combined_summary(api, server, monkeypatch, capsys):
    from contacts_cli import cli

    from .test_contact_resolution import setup

    other, _, baseline = setup(api, server, monkeypatch, ["all", "a", "q"])
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com", "type": "old"}]
    assert cli.main(["add-email", "--name", "Example", "--add", "shared@example.com - new"]) == 0
    out = capsys.readouterr().out
    assert "Selected requested changes for" not in out
    assert (
        "Selected email changes: 2 updates across 2 contacts; all remaining conflicts accepted."
        in out
    )
    assert out.count("Selected email changes:") == 1
    assert server.writes == baseline

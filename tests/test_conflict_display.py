"""Conflict descriptions isolate differing properties from entry identity/context."""

from contacts_cli.contact_merge import merge_values
from contacts_cli.merge_conflicts import choose_conflict


def conflict(field, old, new):
    details = []
    merge_values({field: [old]}, {field: [new]}, details=details)
    assert len(details) == 1
    return details[0]


def test_email_label_display_omits_case_and_unsupplied_display_name(monkeypatch, capsys):
    item = conflict(
        "emailAddresses",
        {"value": "chris@example.com", "type": "work", "displayName": "chris@example.com"},
        {"value": "Chris@Example.COM", "type": "Event"},
    )
    text = item.describe()
    assert "Email: chris@example.com" in text
    assert "Label differs:" in text
    assert "Saved:    work" in text and "Incoming: Event" in text
    assert "Display name" not in text and "Chris@Example.COM" not in text
    monkeypatch.setattr("builtins.input", lambda: "r")
    assert choose_conflict(item) == "r"
    output = capsys.readouterr().out
    assert "Keep the 'work' label" in output
    assert "Change label from 'work' to 'Event'" in output
    assert "Keep both labels as two email entries" in output


def test_company_multiple_conflicts_only_show_differing_properties():
    item = conflict(
        "organizations",
        {"name": "Example", "title": "Engineer", "department": "Tools", "location": "Irvine"},
        {"name": "EXAMPLE", "title": "Senior Engineer", "department": "Tools", "location": "LA"},
    )
    text = item.describe()
    assert text.count("Company: Example") == 1
    assert "Title differs:" in text and "Location differs:" in text
    assert "Department" not in text and "Tools" not in text and "EXAMPLE" not in text


def test_supplied_display_name_conflict_is_not_hidden():
    item = conflict(
        "emailAddresses",
        {"value": "a@example.com", "displayName": "Old"},
        {"value": "A@example.com", "displayName": "New"},
    )
    assert "Display name differs:" in item.describe()
    assert "Saved:    Old" in item.describe() and "Incoming: New" in item.describe()


def test_multiple_saved_entries_keep_replacement_numbers(monkeypatch, capsys):
    from contacts_cli.merge_conflicts import Conflict

    item = Conflict(
        "emailAddresses",
        [1, 3],
        [{"value": "a@example.com", "type": "work"}, {"value": "A@example.com", "type": "home"}],
        {"value": "a@example.com", "type": "Event"},
        [],
    )
    answers = iter(["r", "2"])
    monkeypatch.setattr("builtins.input", lambda: next(answers))
    assert choose_conflict(item) == ("r", 1)
    text = capsys.readouterr().out
    assert "Saved entry #1:" in text and "Saved entry #2:" in text
    assert "Saved:    work" in text and "Saved:    home" in text
    assert text.count("Email: a@example.com") == 1
    assert "as two email entries" not in text
    assert "add an email entry" in text
    assert "A@example.com" not in text.split("Which saved", 1)[0]
    assert "2. A@example.com — home" in text
    assert "Keep saved labels" in text
    assert "Enter = keep saved labels" in text


def test_singleton_display_explains_removed_unsupplied_properties():
    item = conflict(
        "names",
        {"givenName": "Old", "familyName": "Person"},
        {"unstructuredName": "New Different Person"},
    )
    text = item.describe()
    assert "Full name differs:" in text and "First name differs:" in text
    assert "(not supplied; removed by Replace)" in text
    assert "Replace uses the complete incoming entry." in text
    assert not item.both


def test_nested_date_changes_have_property_names():
    item = conflict(
        "birthdays",
        {"date": {"year": 1990, "month": 1, "day": 2}},
        {"date": {"year": 1991, "month": 1, "day": 2}},
    )
    text = item.describe()
    assert "Date / Year differs:" in text
    assert "Month" not in text and "Day" not in text


def test_multi_property_email_uses_values_choices(monkeypatch, capsys):
    item = conflict(
        "emailAddresses",
        {"value": "a@example.com", "type": "work", "displayName": "Old"},
        {"value": "A@example.com", "type": "home", "displayName": "New"},
    )
    monkeypatch.setattr("builtins.input", lambda: "k")
    assert choose_conflict(item) == "k"
    text = capsys.readouterr().out
    assert "Label differs:" in text and "Display name differs:" in text
    assert "Keep saved values" in text and "Use incoming values" in text
    assert "Keep both as separate email entries" in text


def test_individual_label_choices_and_default_are_explicit(monkeypatch, capsys):
    item = conflict(
        "urls",
        {"value": "https://example.com", "type": "home"},
        {"value": "https://example.com", "type": "new-label"},
    )
    monkeypatch.setattr("builtins.input", lambda: "")
    assert choose_conflict(item) == "k"
    text = capsys.readouterr().out
    assert "\n\n  k   Keep the 'home' label\n" in text
    assert "  r   Change label from 'home' to 'new-label'" in text
    assert "Choose an option (Enter = keep the 'home' label): " in text


def test_replacement_target_lists_saved_entries_and_explains_scope(monkeypatch, capsys):
    from contacts_cli.merge_conflicts import Conflict

    item = Conflict(
        "urls",
        [0, 1],
        [
            {"value": "https://example.com", "type": "home"},
            {"value": "https://example.com", "type": "new-label"},
        ],
        {"value": "https://example.com", "type": "new-label1"},
        [],
    )
    answers = iter(["r", "", "1"])
    monkeypatch.setattr("builtins.input", lambda: next(answers))
    assert choose_conflict(item) == ("r", 0)
    text = capsys.readouterr().out
    assert "Which saved website entry should receive label 'new-label1'?" in text
    assert "1. https://example.com — home" in text
    assert "2. https://example.com — new-label" in text
    assert "Other saved entries stay unchanged." in text
    assert "Enter has no default" in text


def test_target_prompt_rejects_ranges_and_out_of_bounds(monkeypatch, capsys):
    from contacts_cli.merge_conflicts import Conflict

    item = Conflict(
        "organizations",
        [3, 7],
        [
            {"name": "Example", "title": "First"},
            {"name": "Example", "title": "Second"},
        ],
        {"name": "Example", "title": "New"},
        [],
    )
    answers = iter(["r", "1-2", "0", "3", "2"])
    monkeypatch.setattr("builtins.input", lambda: next(answers))
    assert choose_conflict(item) == ("r", 1)
    text = capsys.readouterr().out
    assert "Which saved company entry should be replaced?" in text
    assert "1. Example; Title: First" in text and "2. Example; Title: Second" in text
    assert text.count("Choose one displayed saved entry number, or q to cancel.") == 3

"""Generic edit previews describe actions and group review by contact."""

from copy import deepcopy

from contacts_cli import cli

from .test_contact_resolution import setup
from .test_field_edit import FIXTURE, edit_file


def test_additions_are_explicit_grouped_and_count_entries(
    api, server, monkeypatch, tmp_path, capsys
):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "v", "q"])
    data = {k: v for k, v in FIXTURE.items() if k != "names"}
    for person in (server.person, other):
        for field in data:
            person.pop(field, None)
    args = [
        "add-field",
        "--contact",
        "c123",
        "--contact",
        "c456",
        "--file",
        edit_file(tmp_path, data),
    ]
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Proposed field additions: 20 proposed edits across 2 contacts" in text
    assert "Company: Example Company; Title: Tester" in text
    assert "Review Company" not in text and "may add information" not in text
    assert "Selection: \n\n" not in text
    assert "Selected additions: 20 entries across 2 contacts" in text
    full = text.rsplit("Selected additions: 20 entries across 2 contacts", 1)[1]
    # The compact preview has two groups; v then shows all ten exactly once.
    full = full[full.index("Company additions:", full.index("Company additions:") + 1) :]
    assert full.count("Jane Example (c123)") == 10
    assert full.count("Other Example (c456)") == 10
    assert full.count("Company: Example Company; Title: Tester") == 1
    assert "after edit" not in text
    assert "Add these 20 entries to 2 contacts?" in text
    assert server.writes == baseline


def test_multiple_entries_in_one_field_count_as_entries(api, server, monkeypatch, tmp_path, capsys):
    setup(api, server, monkeypatch, ["all", "q"])
    data = {"urls": [{"value": "https://example.com/one"}, {"value": "https://example.com/two"}]}
    assert cli.main(["add-field", "--contact", "c123", "--file", edit_file(tmp_path, data)]) == 0
    text = capsys.readouterr().out
    assert "Selected additions: 2 entries across 1 contact" in text
    assert "Add these 2 entries to 1 contact?" in text


def test_replacement_shows_old_new_and_omitted_singleton_parts(
    api, server, monkeypatch, tmp_path, capsys
):
    setup(api, server, monkeypatch, ["r", "n"])
    server.person["names"] = [{"givenName": "Jane", "familyName": "Example"}]
    path = edit_file(tmp_path, {"names": [{"givenName": "Janet"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    text = capsys.readouterr().out
    assert "Last name differs:" in text
    assert "(not supplied; removed by Replace)" in text
    selected = text.split("Selected changes:", 1)[1]
    assert "1 update across 1 contact" in selected
    assert "Replace name:" in selected and "First name: Jane; Last name: Example" in selected
    assert "With: First name: Janet" in selected


def test_removal_preview_shows_only_removed_entries(api, server, monkeypatch, tmp_path, capsys):
    _, _, baseline = setup(api, server, monkeypatch, ["2", "q"])
    server.person["urls"] = [
        {"value": "https://example.com/keep"},
        {"value": "https://example.com/remove"},
    ]
    before = deepcopy(server.person)
    assert cli.main(["remove-field", "--contact", "c123", "--clear", "urls"]) == 0
    text = capsys.readouterr().out
    selected = text.split("Selected removals:", 1)[1]
    assert "1 entry across 1 contact" in selected
    assert "https://example.com/remove" in selected
    assert "https://example.com/keep" not in selected
    assert "Remove this entry from 1 contact?" in selected
    assert server.person == before and server.writes == baseline


def test_mixed_addition_and_fill_excludes_unchanged_entries(
    api, server, monkeypatch, tmp_path, capsys
):
    setup(api, server, monkeypatch, ["all", "q"])
    server.person["organizations"] = [{"name": "Example", "department": "QA"}]
    server.person["urls"] = [{"value": "https://example.com/unchanged"}]
    data = {
        "organizations": [{"name": "Example", "title": "Tester"}],
        "urls": [{"value": "https://example.com/new"}],
    }
    assert cli.main(["add-field", "--contact", "c123", "--file", edit_file(tmp_path, data)]) == 0
    text = capsys.readouterr().out
    selected = text.split("Selected changes:", 1)[1]
    assert "1 addition; 1 update across 1 contact" in selected
    assert "Department: QA" in selected and "Title: Tester" in selected
    assert "Add website: https://example.com/new" in selected
    assert "unchanged" not in selected and "after edit" not in selected
    assert "resolve differences" not in text


def test_keep_both_is_an_addition_not_replacement(api, server, monkeypatch, tmp_path, capsys):
    setup(api, server, monkeypatch, ["b", "n"])
    server.person["urls"] = [{"value": "https://example.com", "type": "work"}]
    data = {"urls": [{"value": "https://example.com", "type": "home"}]}
    assert cli.main(["add-field", "--contact", "c123", "--file", edit_file(tmp_path, data)]) == 0
    text = capsys.readouterr().out
    assert text.count("Label differs:") == 1
    assert "Keep both" in text and "resolve differences" not in text
    selected = text.split("Selected additions:", 1)[1]
    assert "1 entry across 1 contact" in selected
    assert "— home" in selected and "— work" not in selected
    assert "Add this entry to 1 contact?" in selected


def test_grouped_pages_keep_contacts_together_and_repeat_oversized_context(monkeypatch, capsys):
    from contacts_cli.list_view import ACTIVE_LISTS, ListViews, list_pages
    from contacts_cli.output import emit_grouped_list

    from .test_compact_lists import terminal

    terminal(monkeypatch, [])
    views = ListViews()
    token = ACTIVE_LISTS.set(views)
    try:
        groups = [
            (f"Contact {n}", [(i + n * 7 + 1, f"Add website: value-{n}-{i}") for i in range(7)])
            for n in range(2)
        ]
        emit_grouped_list("Proposed additions: 14 entries across 2 contacts", groups)
        compact = capsys.readouterr().out
        assert "5 more entries" in compact and "value-0-6" not in compact
        assert "Contact 0\n" in compact and "- Contact 0" not in compact
        pages = list_pages(views.views, 120, 10)
        assert len(pages) == 2
        for n, page in enumerate(pages):
            assert f"Contact {n}" in page
            assert all(any(f"value-{n}-{i}" in line for line in page) for i in range(7))
        pages = list_pages(views.views, 120, 5)
        assert any("Contact 0 (continued)" in p for p in pages)
        assert any("Contact 1 (continued)" in p for p in pages)
        for n in range(2):
            for i in range(7):
                assert sum(f"value-{n}-{i}" in line for page in pages for line in page) == 1
        assert all(len(page) <= 5 for page in pages)
    finally:
        ACTIVE_LISTS.reset(token)


def test_grouped_redirected_output_never_hides_entries(monkeypatch, capsys):
    from contacts_cli.list_view import ACTIVE_LISTS, ListViews
    from contacts_cli.output import emit_grouped_list

    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: False)
    views = ListViews()
    token = ACTIVE_LISTS.set(views)
    try:
        emit_grouped_list("Edits", [("Example", [(i, f"entry-{i:02}") for i in range(1, 15)])])
        text = capsys.readouterr().out
        assert all(f"entry-{i:02}" in text for i in range(1, 15))
        assert "more entries" not in text and not views.views
    finally:
        ACTIVE_LISTS.reset(token)


def test_viewing_selected_pages_does_not_save_or_lose_selection(
    api, server, monkeypatch, tmp_path, capsys
):
    import os

    other, _, baseline = setup(api, server, monkeypatch, ["all", "p", "n", "q", "q"])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((120, 15))
    )
    data = {"urls": [{"value": f"https://example.com/{i}"} for i in range(7)]}
    assert (
        cli.main(
            [
                "add-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--file",
                edit_file(tmp_path, data),
            ]
        )
        == 0
    )
    text = capsys.readouterr().out
    assert "Page 1 of " in text and "Page 2 of " in text
    assert "Add these 14 entries to 2 contacts?" in text
    assert server.writes == baseline and not other.get("urls")


def test_hidden_number_still_selects_only_that_entry(api, server, monkeypatch, tmp_path, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["v", "17", "y"])
    data = {k: v for k, v in FIXTURE.items() if k != "names"}
    for person in (server.person, other):
        for field in data:
            person.pop(field, None)
    before = deepcopy(server.person)
    assert (
        cli.main(
            [
                "add-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--file",
                edit_file(tmp_path, data),
            ]
        )
        == 0
    )
    text = capsys.readouterr().out
    assert "17. Other Example (c456)" in text
    assert f"Nickname: {data['nicknames'][0]['value']}" in text
    assert "Selected additions: 1 entry across 1 contact" in text
    assert server.person == before and other["nicknames"] == data["nicknames"]
    assert not any(other.get(field) for field in data if field != "nicknames")
    assert server.writes == baseline + 1


def test_entry_diff_keeps_duplicate_occurrences_and_note_format():
    from contacts_cli.field_edit_ui import display_entry, entry_edits

    entry = {"value": "https://example.com"}
    edits = entry_edits({"urls": [entry, entry, entry]}, {"urls": [entry]})
    assert len(edits) == 2 and all(e.kind == "removal" for e in edits)
    assert display_entry("biographies", {"value": "Notes", "contentType": "TEXT_PLAIN"}) == "Notes"
    assert "Format:" in display_entry(
        "biographies", {"value": "<p>Notes</p>", "contentType": "TEXT_HTML"}
    )


def conflict_transcript(api, server, monkeypatch, tmp_path, capsys):
    other, _, baseline = setup(api, server, monkeypatch, ["all", "i", "r", "r", "q"])
    for person in (server.person, other):
        person["urls"] = [{"value": "https://example.com/review", "type": "work"}]
    # Echo terminal input explicitly: capsys/input mocks otherwise omit its newline.
    import builtins

    original_input = builtins.input

    def echoed_input():
        answer = original_input()
        print(answer)
        return answer

    monkeypatch.setattr(builtins, "input", echoed_input)
    data = {"urls": [{"value": "https://example.com/review", "type": "home"}]}
    assert (
        cli.main(
            [
                "add-field",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--file",
                edit_file(tmp_path, data),
            ]
        )
        == 0
    )
    assert server.writes == baseline
    return capsys.readouterr().out


def test_field_conflict_block_has_one_timestamp(api, server, monkeypatch, tmp_path, capsys):
    import re

    text = conflict_transcript(api, server, monkeypatch, tmp_path, capsys)
    assert len(re.findall(r"\[\d{2}:\d{2}:\d{2}\] Contact:", text)) == 2
    assert not re.search(r"\[\d{2}:\d{2}:\d{2}\] Website:", text)
    assert text.count("\nWebsite: https://example.com/review") == 4


def test_field_conflict_transitions_have_one_blank_line(api, server, monkeypatch, tmp_path, capsys):
    import re

    text = conflict_transcript(api, server, monkeypatch, tmp_path, capsys)
    assert "label): r\n" in text  # Fixture really echoes the answer.
    assert "\n\n\n" not in text
    assert len(re.findall(r"label\): r\n\n\[\d{2}:\d{2}:\d{2}\]", text)) == 2

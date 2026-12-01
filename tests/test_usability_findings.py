"""Regressions from the offline transcript usability review."""

import pytest

from contacts_cli import cli

from .test_field_edit import edit_file
from .test_shared_field_changes import prepare


@pytest.mark.parametrize("command", ["add-field", "remove-field"])
def test_single_contact_noop_uses_singular(api, server, monkeypatch, tmp_path, capsys, command):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, [], count=1)
    args[0] = command
    args[-1] = edit_file(
        tmp_path,
        {
            "urls": [
                {
                    "value": "https://example.com/same"
                    if command == "add-field"
                    else "https://example.com/absent",
                    "type": "work",
                }
            ]
        },
    )
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "across 1 contact; no changes made." in text
    assert "1 contacts" not in text
    assert server.writes == baseline


def test_keep_both_summary_names_the_addition(api, server, monkeypatch, tmp_path, capsys):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "b", "q"])
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Selected: keep saved entries and add 3 incoming entries." in text
    assert "keep both entries for 3 entries" not in text
    assert server.writes == baseline


def test_continued_page_marker_belongs_to_heading_not_value():
    from contacts_cli.list_view import RepeatedNote, list_pages

    pages = list_pages(
        [
            (
                "Website additions",
                [(n, f"Person {n}") for n in range(10)],
                RepeatedNote("Website: https://example.com — work"),
            )
        ],
        100,
        7,
    )
    assert len(pages) > 1
    for page in pages[1:]:
        assert page[0] == "Website additions (continued)"
        assert "Website: https://example.com — work" in page
        assert not any("work (continued)" in line for line in page)

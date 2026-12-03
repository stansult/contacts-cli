"""Viewer controls reflect actual pages and retain the pending decision choices."""

import os

from contacts_cli import cli
from contacts_cli.output import emit_list
from contacts_cli.selection import select_numbers

from .test_compact_lists import run_list, terminal


def size(monkeypatch, columns=120, lines=40):
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size",
        lambda **k: os.terminal_size((columns, lines)),
    )


def test_one_page_hides_p_and_explains_typed_p(monkeypatch, capsys):
    terminal(monkeypatch, ["p", "v"])
    size(monkeypatch)
    assert run_list(monkeypatch, [(i, f"item-{i}") for i in range(11)]) == 0
    text = capsys.readouterr().out
    assert "View pages" not in text and "Page 1 of 1" not in text
    assert "fits on one page" in text and "item-10" in text


def test_selection_menu_restored_after_repeated_full_views(monkeypatch, capsys):
    terminal(monkeypatch, ["v", "v", "q"])
    size(monkeypatch)

    def run(args):
        emit_list("Choices", [(i, f"item-{i}") for i in range(11)])
        assert select_numbers(range(11), skip_label="Skip this input") is None
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert text.count("item-10") == 1
    assert text.count("View full list") == 1
    assert "already shown" in text
    for hint in (
        "Select all 11 items",
        "Select by number or range",
        "Skip this input",
        "q       Cancel",
    ):
        assert text.count(hint) == 3


def test_confirmation_menu_replaces_selection_menu_after_pages(monkeypatch, capsys):
    from contacts_cli.field_edit_ui import confirm

    terminal(monkeypatch, ["all", "p", "q", "q"])
    size(monkeypatch, lines=10)

    def run(args):
        emit_list("Choices", [(i, f"item-{i}") for i in range(11)])
        assert select_numbers(range(11)) == list(range(11))
        assert confirm("Save these entries?", "Save selected entries", can_reselect=True) == "q"
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert text.count("Save selected entries") == 2
    assert text.count("Return to selection") == 2
    assert text.count("Select all 11 items") == 1
    assert "View pages" in text


def test_wrapping_and_context_determine_pagination(monkeypatch):
    from contacts_cli.list_view import ListViews

    terminal(monkeypatch, [])
    with ListViews() as views:
        views.views = [("Examples", [(i, "x" * 55) for i in range(11)], None)]
        size(monkeypatch)
        assert len(views.pages()) == 1
        size(monkeypatch, columns=30, lines=25)
        assert len(views.pages()) > 1
        size(monkeypatch, lines=17)
        assert len(views.pages()) == 1
        views.page_context = "Contact identity"
        assert len(views.pages()) == 2


def test_resize_while_waiting_accepts_p_without_changing_selection(monkeypatch, capsys):
    from contacts_cli.list_view import ListViews

    terminal(monkeypatch, [])
    size(monkeypatch)
    replies = iter(["p", "q", "all"])

    def answer():
        value = next(replies)
        size(monkeypatch, lines=10)
        return value

    monkeypatch.setattr("builtins.input", answer)
    with ListViews():
        emit_list("Choices", [(i, f"item-{i}") for i in range(11)])
        assert select_numbers(range(11)) == list(range(11))
    text = capsys.readouterr().out
    before, after = text.split("Page 1 of", 1)
    assert "View pages" not in before and "View pages" in after
    assert after.count("Select all 11 items") == 1


def test_multi_part_stderr_menu_restores_without_old_options(monkeypatch, capsys):
    from contacts_cli.list_view import ListViews
    from contacts_cli.output import emit
    from contacts_cli.timing import read_input

    terminal(monkeypatch, ["v", "r", "v", "q"])
    size(monkeypatch)
    with ListViews():
        emit_list("Choices", [(i, f"item-{i}") for i in range(11)])
        emit("  r   Replace\n  k   Keep", file=cli.sys.stderr, primary=False, menu=True)
        emit("  q   Cancel", file=cli.sys.stderr, primary=False, menu=True)
        emit("Choice: ", file=cli.sys.stderr, end="", primary=False)
        assert read_input() == "r"
        emit("Choose a saved entry or q: ", end="", primary=False)
        assert read_input() == "q"
    captured = capsys.readouterr()
    assert captured.err.count("r   Replace") == 2
    assert captured.err.count("q   Cancel") == 2
    assert "r   Replace" not in captured.out


def test_single_contact_selection_restores_cancel_hint(monkeypatch, capsys):
    from contacts_cli.list_view import ListViews
    from contacts_cli.selection import select_one

    terminal(monkeypatch, ["v", "q"])
    size(monkeypatch)
    with ListViews():
        emit_list("Matches", [(i, f"Contact {i}") for i in range(11)])
        assert select_one(range(11)) is None
    text = capsys.readouterr().out
    assert text.count("Choose one contact by number, or q to cancel:") == 2


def test_new_preview_restores_full_view(monkeypatch, capsys):
    from contacts_cli.list_view import ListViews

    terminal(monkeypatch, ["v", "all", "v", "q"])
    size(monkeypatch)
    with ListViews():
        rows = [(i, f"item-{i}") for i in range(11)]
        emit_list("Available", rows)
        assert select_numbers(range(11)) == list(range(11))
        emit_list("Selected", rows)
        assert select_numbers(range(11)) is None
    text = capsys.readouterr().out
    assert text.count("View full list") == 2
    assert text.count("item-10") == 2


def test_full_view_does_not_repeat_heading_leading_spacing(monkeypatch, capsys):
    terminal(monkeypatch, ["p", "v", "q"])
    size(monkeypatch)

    def run(args):
        emit_list("\nProposed additions", [(i, f"item-{i}") for i in range(1, 18)])
        assert select_numbers(range(1, 18), noun="addresses") is None
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["collect-email", "--label", "Example", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "fits on one page" in text
    assert "Selection: \nProposed additions: 17 entries\n" in text
    assert "Selection: \n\nProposed additions" not in text
    assert "17. item-17" in text

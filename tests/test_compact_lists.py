"""Long list viewing never selects items or authorizes changes."""

import pytest

from contacts_cli import cli
from contacts_cli.output import emit_list
from contacts_cli.selection import select_numbers


def terminal(monkeypatch, answers):
    for stream in (cli.sys.stdin, cli.sys.stdout, cli.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda: next(replies))


def run_list(monkeypatch, rows):
    def run(args):
        emit_list("Examples", rows)
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    return cli.main(["list-email", "--contact", "c123"])


def test_long_list_compact_and_exit(monkeypatch, capsys):
    terminal(monkeypatch, [""])
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, 12)]) == 0
    text = capsys.readouterr().out
    assert "11 entries" in text and "item-01" in text and "item-02" in text
    assert "item-03" not in text
    assert "9 more" in text and "View full" in text and "View pages" in text


def test_view_during_selection_preserves_hidden_numbers(monkeypatch, capsys):
    terminal(monkeypatch, ["v", "11"])

    def run(args):
        emit_list("Examples", [(i, f"item-{i:02}") for i in range(1, 12)])
        assert select_numbers(range(1, 12)) == [11]
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "Select all 11" in text
    assert "item-11" in text


@pytest.mark.parametrize("count", [0, 1, 2, 10])
def test_short_lists_complete_without_prompt(count, monkeypatch, capsys):
    terminal(monkeypatch, [])
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, count + 1)]) == 0
    text = capsys.readouterr().out
    assert "View results" not in text
    if count:
        assert f"item-{count:02}" in text


@pytest.mark.parametrize("redirect", ["stdin", "stdout", "stderr"])
def test_redirected_output_complete_no_prompt(redirect, monkeypatch, capsys):
    terminal(monkeypatch, [])
    monkeypatch.setattr(getattr(cli.sys, redirect), "isatty", lambda: False)
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, 15)]) == 0
    text = capsys.readouterr().out
    assert all(f"item-{i:02}" in text for i in range(1, 15))
    assert "View results" not in text and "\x1b" not in text


def test_multiline_compact_then_pages(monkeypatch, capsys):
    import os

    terminal(monkeypatch, ["p", "n", "b", "q", ""])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    rows = [(7, "First\n" + "\n".join(f"     line-{i:02}" for i in range(25)))]
    assert run_list(monkeypatch, rows) == 0
    text = capsys.readouterr().out
    assert "additional details hidden" in text
    assert text.count("Page 1 of") == 2 and "Page 2 of" in text
    assert "line-24" not in text
    assert "7. First" in text


def test_view_invalid_selection_and_all(monkeypatch, capsys):
    terminal(monkeypatch, ["999", "v", "all"])

    def run(args):
        emit_list("Examples", [(i, f"item-{i:02}") for i in range(1, 12)])
        assert select_numbers(range(1, 12)) == list(range(1, 12))
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "Use only item numbers from this list" in text and "item-11" in text


def test_viewing_is_not_write_confirmation(monkeypatch):
    from contacts_cli.selection import review_selection

    terminal(monkeypatch, ["all", "v", "q"])

    def run(args):
        rows = [(i, f"item-{i:02}") for i in range(1, 12)]
        emit_list("Changes", rows)
        assert (
            review_selection(
                rows,
                noun="items",
                heading="Changes",
                unit=("item", "items"),
                question=lambda n: f"Apply {n}?",
                action="Apply",
            )
            is None
        )
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0


def test_return_to_selection_restores_hidden_items(monkeypatch, capsys):
    from contacts_cli.selection import review_selection

    terminal(monkeypatch, ["2", "n", "v", "11", "y"])

    def run(args):
        rows = [(i, f"item-{i:02}") for i in range(1, 12)]
        emit_list("Changes", rows)
        assert review_selection(
            rows,
            noun="items",
            heading="Changes",
            unit=("item", "items"),
            question=lambda n: f"Apply {n}?",
            action="Apply",
        ) == [11]
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    assert "item-11" in capsys.readouterr().out


@pytest.mark.parametrize("failure", [EOFError, KeyboardInterrupt])
def test_view_exit_and_context_cleanup(monkeypatch, failure):
    from contacts_cli.list_view import ACTIVE_LISTS

    terminal(monkeypatch, [])

    def answer():
        raise failure

    monkeypatch.setattr("builtins.input", answer)
    assert run_list(monkeypatch, [(i, str(i)) for i in range(11)]) == 0
    assert ACTIVE_LISTS.get() is None
    terminal(monkeypatch, [])
    assert run_list(monkeypatch, [(1, "short")]) == 0


def test_eof_at_decision_does_not_prompt_again(monkeypatch):
    terminal(monkeypatch, [])
    calls = []

    def answer():
        calls.append(1)
        raise EOFError

    monkeypatch.setattr("builtins.input", answer)

    def run(args):
        emit_list("Changes", [(i, str(i)) for i in range(11)])
        assert select_numbers(range(11)) is None
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    assert len(calls) == 1


def test_viewing_wait_excluded(monkeypatch, capsys):
    from contacts_cli import timing

    terminal(monkeypatch, [])
    now = [0.0]
    replies = iter(["p", "q", ""])

    def answer():
        now[0] += 100
        return next(replies)

    monkeypatch.setattr(timing.time, "monotonic", lambda: now[0])
    monkeypatch.setattr("builtins.input", answer)
    assert run_list(monkeypatch, [(i, str(i)) for i in range(11)]) == 0
    assert "Active time: 0.0s" in capsys.readouterr().err


def test_all_pending_lists_viewable_and_next_decision_replaces_them(monkeypatch, capsys):
    from contacts_cli.timing import read_input

    terminal(monkeypatch, ["v", "next", "v", "done"])

    def run(args):
        emit_list("First", [(i, f"first-{i}") for i in range(11)])
        emit_list("Second", [(i, f"second-{i}") for i in range(11)])
        assert read_input() == "next"
        emit_list("Third", [(i, f"third-{i}") for i in range(11)])
        assert read_input() == "done"
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert text.count("first-10") == text.count("second-10") == text.count("third-10") == 1


def test_long_conflicts_view_preserves_replacement_index(monkeypatch, capsys):
    from contacts_cli.merge_conflicts import Conflict, choose_conflict

    terminal(monkeypatch, ["v", "r", "11"])

    def run(args):
        conflict = Conflict(
            "emailAddresses",
            list(range(11)),
            [{"value": "a@example.com", "type": f"label-{i}"} for i in range(11)],
            {"value": "a@example.com", "type": "new"},
            [],
        )
        assert choose_conflict(conflict) == ("r", 10)
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "9 more items" in text and "label-10" in text


def test_many_possible_matches_use_shared_view(monkeypatch, capsys):
    from contacts_cli.contact_matches import display_matches
    from contacts_cli.timing import read_input

    terminal(monkeypatch, ["v", "q"])

    def run(args):
        matches = [
            (f"people/c{i}", {"names": [{"displayName": f"Person-{i}"}]}, ["name"])
            for i in range(11)
        ]
        display_matches(1, {"names": [{"displayName": "Incoming"}]}, matches)
        assert read_input() == "q"
        return 0

    monkeypatch.setattr(cli, "execute_command", run)
    assert cli.main(["list-email", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "9 more items" in text and "Person-10" in text


def test_long_formatting_preview_view_never_writes(api, server, monkeypatch, capsys):
    from .test_contact_resolution import setup

    _, _, baseline = setup(api, server, monkeypatch, ["v", "all", "q"])
    server.person["phoneNumbers"] = [{"value": f"+120255501{i:02}"} for i in range(11)]
    assert cli.main(["format-phone", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "9 more items" in text and "11. Contact #1" in text
    assert server.writes == baseline


def test_early_and_final_page_navigation_invalid_choice(monkeypatch, capsys):
    import os

    terminal(monkeypatch, ["p", "b", "invalid", "n", "n", "n", ""])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, 12)]) == 0
    text = capsys.readouterr().out
    assert "Page 3 of 3" in text and "item-11" in text and "Choose n, b, or q." in text

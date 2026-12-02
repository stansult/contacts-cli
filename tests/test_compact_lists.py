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
    assert "9 more" in text and "View full" in text and "View pages" not in text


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
    assert text.count("… more details") == 1
    assert "additional details hidden" not in text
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
    assert "Active time: 0s" in capsys.readouterr().err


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
    assert "9 more entries" in text and "label-10" in text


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
    assert "9 more contacts" in text and "Person-10" in text


def test_long_formatting_preview_view_never_writes(api, server, monkeypatch, capsys):
    from .test_contact_resolution import setup

    _, _, baseline = setup(api, server, monkeypatch, ["v", "all", "q"])
    server.person["phoneNumbers"] = [{"value": f"+120255501{i:02}"} for i in range(11)]
    assert cli.main(["format-phone", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    assert "9 more entries" in text and "11. Contact #1" in text
    assert server.writes == baseline


def test_early_and_final_page_navigation_invalid_choice(monkeypatch, capsys):
    import os

    terminal(monkeypatch, ["p", "b", "invalid", "n", "n", "n", "", ""])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, 12)]) == 0
    text = capsys.readouterr().out
    assert "Page 3 of 3" in text and "item-11" in text and "Choose n, q, or press Enter." in text


def test_preview_shows_fields_and_one_menu(monkeypatch, capsys):
    terminal(monkeypatch, [""])
    rows = [(i, f"Person {i}\n     Email: person{i}@example.com") for i in range(1, 12)]
    assert run_list(monkeypatch, rows) == 0
    text = capsys.readouterr().out
    assert "Email: person1@example.com" in text
    assert "Email: person2@example.com" in text
    assert "person3@example.com" not in text
    assert text.count("View full list") == 1
    assert text.count("View pages") == 1
    assert "at the next prompt" not in text
    assert "Choose an option (Enter = close):" in text


def test_pages_keep_entries_together_and_repeat_split_heading(monkeypatch, capsys):
    import os

    terminal(monkeypatch, ["p", "n", "n", "q", ""])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 12))
    )
    rows = [
        (1, "First\n     Email: first@example.com"),
        (2, "Second\n" + "\n".join(f"     Email: second{i}@example.com" for i in range(25))),
    ]
    assert run_list(monkeypatch, rows) == 0
    text = capsys.readouterr().out
    assert "Second (continued)" in text


def test_page_packing_preserves_all_fields_and_bounded_pages():
    from contacts_cli.list_view import list_pages

    rows = [
        (3, "Small\n     Email: a@example.com\n     Email: b@example.com"),
        (9, "Large\n" + "\n".join(f"     Phone: phone-{i:02}" for i in range(23))),
    ]
    pages = list_pages([("Contacts", rows, None)], 80, 7)
    assert all(len(page) <= 7 for page in pages)
    assert any(
        all(value in "\n".join(page) for value in ["3. Small", "a@example.com", "b@example.com"])
        for page in pages
    )
    text = "\n".join("\n".join(page) for page in pages)
    assert "9. Large (continued)" in text
    for i in range(23):
        assert text.count(f"phone-{i:02}") == 1


def test_narrow_pages_preserve_content():
    from contacts_cli.list_view import list_pages

    pages = list_pages([("Title", [(1, "A very long heading\nfield-value")], None)], 5, 1)
    assert all(len(page) == 1 for page in pages)
    assert "field-value" in "".join(line for page in pages for line in page)


def test_single_contact_pages_repeat_identity_without_renumbering():
    from contacts_cli.list_view import list_pages

    rows = [(i, f"email-{i:02}@example.com") for i in range(1, 22)]
    pages = list_pages([("Emails", rows, None)], 80, 7, context="Jane Example (c123)")
    assert pages[0][0] == "Jane Example (c123)"
    assert all(page[0] == "Jane Example (c123) (continued)" for page in pages[1:])
    assert all(len(page) <= 7 for page in pages)
    assert any("21. email-21@example.com" in line for page in pages for line in page)


@pytest.mark.parametrize("count", [3, 13, 103])
def test_dash_details_align_in_full_and_paginated_views(count):
    from contacts_cli.list_view import list_pages, numbered_lines

    rows = [
        (i, f"Person {i}\n- person{i}@example.com — work [duplicate]") for i in range(1, count + 1)
    ]
    full = numbered_lines(rows)
    name_column = full[0].index("Person")
    assert name_column == len(str(count)) + 4
    assert full[1].index("- ") == name_column
    assert full[-1].index("- ") == name_column
    pages = list_pages([("Contacts", rows, None)], 100, 20)
    details = [line for page in pages for line in page if "@example.com" in line]
    assert len(details) == count
    assert all(line.index("- ") == name_column for line in details)
    assert all("— work [duplicate]" in line for line in details)


def test_compact_dash_indentation_uses_preview_numbers(monkeypatch, capsys):
    terminal(monkeypatch, [""])
    rows = [(i, f"Person {i}\n- person{i}@example.com") for i in range(1, 104)]
    assert run_list(monkeypatch, rows) == 0
    text = capsys.readouterr().out
    assert "  1. Person 1\n     - person1@example.com" in text
    assert "  2. Person 2\n     - person2@example.com" in text


def test_invalid_paging_input_reprompts_without_reprinting(monkeypatch, capsys):
    import os

    terminal(monkeypatch, ["p", "m", "n", "q", ""])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 12))
    )
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, 14)]) == 0
    text = capsys.readouterr().out
    assert text.count("Page 1 of") == 1
    assert "Choose n, q, or press Enter.\nEnter/n:" in text
    assert "return: \nPage 2 of" in text
    assert "return: \n\nPage 2 of" not in text


@pytest.mark.parametrize("answers", [["v"], ["p", "q", "v"]])
def test_read_only_full_view_finishes_without_another_prompt(monkeypatch, capsys, answers):
    import os

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    terminal(monkeypatch, answers)
    assert run_list(monkeypatch, [(i, f"item-{i:02}") for i in range(1, 12)]) == 0
    text = capsys.readouterr().out
    assert "item-11" in text
    assert text.count("Choose an option (Enter = close):") == len(answers) - answers.count("q")


@pytest.mark.parametrize("mode", ["plain", "compact", "full", "pages"])
def test_informational_rows_are_dashed_in_every_view(monkeypatch, capsys, mode):
    from contacts_cli.list_view import ListViews

    answers = {"plain": [], "compact": [], "full": [], "pages": ["q"]}[mode]
    terminal(monkeypatch, answers)
    if mode == "plain":
        monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: False)
    with ListViews() as views:
        emit_list("Choices", [(1, "selectable")])
        emit_list(
            "Kept entries", [(n, f"kept-{n:02}\n\tdetail") for n in range(2, 14)], numbered=False
        )
        if mode in {"full", "pages"}:
            views.view(mode == "pages")
    output = capsys.readouterr().out
    assert "  1. selectable" in output
    assert "  - kept-02\n    detail" in output
    assert "2. kept" not in output and "None" not in output
    assert "Informational only" not in output
    if mode in {"plain", "full"}:
        assert "  - kept-13" in output


@pytest.mark.parametrize("terminal_output", [False, True])
def test_summary_rows_preserve_full_view_data(monkeypatch, capsys, terminal_output):
    from contacts_cli.list_view import ListViews

    for stream in (cli.sys.stdin, cli.sys.stdout, cli.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: terminal_output)
    with ListViews() as views:
        emit_list(
            "Inputs",
            [(7, "Full identity\n     Detail: retained")],
            summary_rows=[(7, "Short identity — review needed")],
        )
        out = capsys.readouterr().out
        if terminal_output:
            assert "Short identity" in out and "Detail: retained" not in out
            assert views.views[0][1] == [(7, "Full identity\n     Detail: retained")]
            views.view(False)
            assert "Detail: retained" in capsys.readouterr().out
        else:
            assert "Full identity" in out and "Detail: retained" in out
            assert "Short identity" not in out and not views.views


def test_pager_boundaries_show_only_available_directions(monkeypatch, capsys):
    import os

    from contacts_cli.list_view import ListViews

    terminal(monkeypatch, [])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    steps = iter(
        [
            ("Enter/n: next page; q: return: ", "b"),
            ("Enter/n: next page; q: return: ", "n"),
            ("Enter/n: next page; b: previous page; q: return: ", ""),
            ("b: previous page; Enter/q: return: ", "n"),
            ("b: previous page; Enter/q: return: ", "b"),
            ("Enter/n: next page; b: previous page; q: return: ", "n"),
            ("b: previous page; Enter/q: return: ", ""),
        ]
    )
    captured = []

    def answer():
        prompt, reply = next(steps)
        text = capsys.readouterr().out
        captured.append(text)
        assert text.endswith(prompt)
        return reply

    monkeypatch.setattr("builtins.input", answer)
    with ListViews() as views:
        views.views = [("Examples", [(i, f"item-{i}") for i in range(1, 12)], None)]
        views.view(True)
        assert not views.viewing
    text = "".join(captured)
    assert "Already on the first page." in text
    assert "Already on the last page." in text
    assert text.count("Page 1 of 3") == 1
    assert text.count("Page 2 of 3") == 2
    assert text.count("Page 3 of 3") == 2


@pytest.mark.parametrize("exit_key", ["", "q", "EOF", "interrupt"])
def test_single_page_only_offers_return(monkeypatch, capsys, exit_key):
    from contacts_cli.list_view import ListViews

    terminal(monkeypatch, [])
    replies = iter(["b", "n", "?", exit_key])
    captured = []

    def answer():
        text = capsys.readouterr().out
        captured.append(text)
        assert text.endswith("Enter/q: return: ")
        reply = next(replies)
        if reply == "EOF":
            raise EOFError
        if reply == "interrupt":
            raise KeyboardInterrupt
        return reply

    monkeypatch.setattr("builtins.input", answer)
    with ListViews() as views:
        views.views = [("Examples", [(1, "Only item")], None)]
        if exit_key == "interrupt":
            with pytest.raises(KeyboardInterrupt):
                views.view(True)
        else:
            views.view(True)
        assert not views.viewing
    assert "".join(captured).count("Page 1 of 1") == 1


def test_last_page_return_resumes_selection_without_saving(api, server, monkeypatch, capsys):
    import os

    from .test_contact_resolution import setup

    _, _, baseline = setup(api, server, monkeypatch, ["p", *(["n"] * 10), "", "q"])
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    server.person["phoneNumbers"] = [{"value": f"+120255501{i:02}"} for i in range(11)]
    assert cli.main(["format-phone", "--contact", "c123"]) == 0
    text = capsys.readouterr().out
    # Each three-line phone change occupies one five-line page; entries stay intact.
    assert "Page 11 of 11" in text
    assert "Enter/q: return:" in text
    assert "Cancelled; no changes made." in text
    assert server.writes == baseline


@pytest.mark.parametrize("terminal_height", [4, 10, 24, 40, 60])
def test_pages_use_terminal_height_minus_five(monkeypatch, terminal_height):
    import os

    from contacts_cli.list_view import ListViews, numbered_lines

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size",
        lambda **_: os.terminal_size((100, terminal_height)),
    )
    rows = [(n, f"Contact {n}") for n in range(1, 101)]
    views = ListViews()
    views.views = [("Contacts", rows, None)]
    pages = views.pages()
    available = max(1, terminal_height - 5)
    assert len(pages[0]) == available
    assert all(len(page) <= available for page in pages)
    assert [line for page in pages for line in page] == ["Contacts", *numbered_lines(rows)]


def test_tall_pages_preserve_whole_contact_blocks(monkeypatch):
    import os

    from contacts_cli.list_view import ListViews

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size",
        lambda **_: os.terminal_size((100, 40)),
    )
    views = ListViews()
    views.views = [
        ("Contacts", [(n, f"Contact {n}\n\temail-{n}@example.com") for n in range(1, 31)], None)
    ]
    pages = views.pages()
    assert len(pages) == 2
    assert len(pages[0]) == 35  # heading plus 17 complete contacts
    assert pages[0][-1].strip() == "email-17@example.com"
    assert pages[1][0].strip() == "18. Contact 18"


def test_page_geometry_recomputed_after_resize(monkeypatch):
    import os

    from contacts_cli.list_view import ListViews

    height = 24
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size",
        lambda **_: os.terminal_size((100, height)),
    )
    views = ListViews()
    views.views = [("Contacts", [(n, f"Contact {n}") for n in range(1, 31)], None)]
    assert len(views.pages()) == 2
    height = 40
    assert len(views.pages()) == 1
    height = 10
    assert len(views.pages()) == 7


@pytest.mark.parametrize("terminal_output", [False, True])
def test_prepared_summary_is_not_compacted_again(monkeypatch, capsys, terminal_output):
    from contacts_cli.list_view import ListViews

    for stream in (cli.sys.stdin, cli.sys.stdout, cli.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: terminal_output)
    rows = [(i, f"full-{i}") for i in range(1, 31)]
    summary = [("", "First group"), *rows[:11], ("", "Second group"), *rows[15:26]]
    with ListViews() as views:
        emit_list("Prepared groups", rows, summary_rows=summary, auto_compact=False)
        initial = capsys.readouterr().out
        if terminal_output:
            assert "First group" in initial and "Second group" in initial
            assert "  26. full-26" in initial
            assert "more entries" not in initial
            assert views.views[0][1] == rows
            views.view(False)
            full = capsys.readouterr().out
            assert "  30. full-30" in full
        else:
            assert "  30. full-30" in initial
            assert "First group" not in initial
            assert not views.views

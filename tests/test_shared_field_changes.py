"""Shared field changes retain entry identities and explicit review before writes."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup
from .test_field_edit import edit_file


def prepare(api, server, monkeypatch, tmp_path, answers, count=3, *, varying=False):
    setup(api, server, monkeypatch, answers)
    # setup creates a label through the fake API; exclude that fixture write.
    baseline = server.writes
    server.created.clear()
    people = []
    for i in range(count):
        person = deepcopy(server.person)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        person["names"] = [{"displayName": f"Review Person {i + 1}"}]
        person["urls"] = [
            {"value": f"https://example.com/{i if varying else 'same'}", "type": "work"}
        ]
        server.created[resource] = person
        people.append(person)
    targets = tmp_path / "targets.txt"
    targets.write_text("\n".join(p["resourceName"] for p in people))
    edits = {
        "urls": [
            {"value": f"https://example.com/{i if varying else 'same'}", "type": "home"}
            for i in range(count if varying else 1)
        ]
    }
    args = ["add-field", "--contact-file", str(targets), "--file", edit_file(tmp_path, edits)]
    return args, people, baseline


def test_identical_conflicts_share_details(api, server, monkeypatch, tmp_path, capsys):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, ["q"])
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert text.count("Website: https://example.com/same") == 1
    assert text.count("Saved:    work") == 1
    assert all(f"Review Person {i}" in text for i in range(1, 4))
    assert server.writes == baseline


def test_group_replace_one_decision(api, server, monkeypatch, tmp_path, capsys):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "r", "y"])
    assert cli.main(args) == 0
    assert all(p["urls"][0]["type"] == "home" for p in people)
    assert server.writes == baseline + 3
    assert "all listed entries" in capsys.readouterr().out


@pytest.mark.parametrize(
    "answers,labels,writes",
    [
        (["all", "k"], ["work"] * 3, 0),
        (["all", "b", "y"], ["work,home"] * 3, 3),
        (["all", "1", "k", "r", "y"], ["work", "home", "home"], 2),
        (["all", "1-2", "r", "k", "y"], ["home", "home", "work"], 2),
        (["all", "1", "n", "r", "q"], ["work"] * 3, 0),
        (["all", "q"], ["work"] * 3, 0),
        (["all", "1", "q"], ["work"] * 3, 0),
        (["all", "i", "k", "r", "k", "y"], ["work", "home", "work"], 1),
        (["all", "99", "1", "oops", "k", "r", "y"], ["work", "home", "home"], 2),
        (["all", "r", "n", "all", "k"], ["work"] * 3, 0),
    ],
)
def test_group_decisions(api, server, monkeypatch, tmp_path, answers, labels, writes):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, answers)
    assert cli.main(args) == 0
    assert [",".join(e["type"] for e in p["urls"]) for p in people] == labels
    assert server.writes == baseline + writes


def test_group_apply_still_requires_decision(api, server, monkeypatch, tmp_path, capsys):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["r"])
    assert cli.main([*args, "--apply"]) == 0
    assert server.writes == baseline + 3
    assert all(p["urls"][0]["type"] == "home" for p in people)
    assert "without final confirmation" in capsys.readouterr().out


def test_noninteractive_conflicts_and_group_eof_do_not_write(api, server, monkeypatch, tmp_path):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, None)
    original = deepcopy(people)
    assert cli.main([*args, "--apply"]) != 0
    assert server.writes == baseline and people == original
    for stream in (cli.sys.stdin, cli.sys.stdout, cli.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)

    def eof():
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert cli.main([*args, "--apply"]) == 0
    assert server.writes == baseline and people == original


def test_shared_blocks_preserve_variable_values_and_group_categories():
    from contacts_cli.field_change_groups import conflict_item
    from contacts_cli.merge_conflicts import Conflict
    from contacts_cli.shared_changes import change_groups, group_view

    people = [
        {"resourceName": f"people/c{i}", "names": [{"displayName": f"Person {i}"}]} for i in (1, 2)
    ]

    def item(i, field, saved, incoming):
        return conflict_item(i + 1, i + 1, people[i], Conflict(field, [0], [saved], incoming, []))

    urls = [
        item(
            i,
            "urls",
            {"value": f"https://example.com/{i}", "type": "work"},
            {"value": f"https://example.com/{i}", "type": "home"},
        )
        for i in range(2)
    ]
    title, rows, note = group_view(urls)
    assert "Saved:    work" in note and "Incoming: home" in note
    assert "https://" not in note
    assert all(f"https://example.com/{i}" in rows[i][1] for i in range(2))
    orgs = [
        item(
            i,
            "organizations",
            {"name": "Example", "title": f"Old {i}"},
            {"name": "Example", "title": f"New {i}"},
        )
        for i in range(2)
    ]
    _, rows, note = group_view(orgs)
    assert note == "Company: Example"
    assert all(f"Old {i}" in rows[i][1] and f"New {i}" in rows[i][1] for i in range(2))
    assert len(change_groups([*urls, *orgs])) == 2


def test_shared_pages_repeat_context_and_preserve_tiny_terminal_content():
    from contacts_cli.list_view import RepeatedNote, list_pages

    note = RepeatedNote("Website: https://example.com\nSaved: work\nIncoming: home")
    rows = [(i, f"Person {i}") for i in range(1, 11)]
    views = [("Website differences", rows, note)]
    pages = list_pages(views, 100, 8)
    assert len(pages) > 1
    assert all("Website: https://example.com" in page and "Saved: work" in page for page in pages)
    for height in (1, 2, 4):
        pages = list_pages(views, 20, height)
        text = "\n".join(line for page in pages for line in page)
        assert all(len(page) <= height for page in pages)
        assert "Website differences" in text and "Incoming: home" in text
        assert all(f"Person {i}" in text for i in range(1, 11))


def test_grouped_decision_snapshot_mismatch_requires_review():
    from contacts_cli.field_edit import FieldChange, build_plans

    choices = {7: FieldChange(1, "urls", {"value": "https://example.com", "type": "home"})}
    bodies = {1: {"urls": [{"value": "https://example.com", "type": "work"}]}}
    reviewed = []

    def resolve(number, conflict):
        reviewed.append((number, conflict.saved))
        return "k"

    assert (
        build_plans(
            choices, [7], bodies, remove=False, resolver=resolve, decisions={7: ("outdated", "r")}
        )
        == {}
    )
    assert reviewed == [(1, bodies[1]["urls"])]


@pytest.mark.parametrize("kind", ["multiple", "gap", "ambiguous"])
def test_dependent_or_ambiguous_conflicts_are_not_bulk_reviewed(monkeypatch, kind):
    from contacts_cli.field_change_groups import review_field_groups
    from contacts_cli.field_edit import FieldChange

    bodies = {i: {"organizations": [{"name": "Example", "title": "Old"}]} for i in (1, 2)}
    choices = {
        i: FieldChange(i, "organizations", {"name": "Example", "title": "New"}) for i in (1, 2)
    }
    if kind == "multiple":
        choices.update(
            {
                i + 2: FieldChange(i, "organizations", {"name": "Example", "title": "Other"})
                for i in (1, 2)
            }
        )
    elif kind == "gap":
        for choice in choices.values():
            choice.entry["department"] = "New department"
    else:
        for body in bodies.values():
            body["organizations"].append({"name": "Example", "title": "Another"})
    people = {i: {"resourceName": f"people/c{i}"} for i in (1, 2)}

    def forbidden(*a, **k):
        pytest.fail("Unsafe bulk review")

    monkeypatch.setattr("contacts_cli.shared_changes.review_change_group", forbidden)
    assert review_field_groups(choices, list(choices), people, bodies) == {}


def test_duplicate_removal_group_preserves_occurrences(api, server, monkeypatch, tmp_path, capsys):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["2,4", "y"], count=2)
    for person in people:
        person["urls"] *= 2
    assert cli.main(["remove-field", *args[1:3], "--clear", "urls"]) == 0
    assert all(len(p["urls"]) == 1 for p in people)
    assert server.writes == baseline + 2
    text = capsys.readouterr().out
    assert "4 entries across 2 contacts" in text


def test_grouped_changes_still_reject_stale_contact_and_continue(
    api, server, monkeypatch, tmp_path
):
    from contacts_cli import field_edit

    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "r", "y"])
    apply = field_edit.apply_edit

    def stale(api, original, before, expected):
        if original["resourceName"] == people[0]["resourceName"]:
            people[0]["organizations"] = [{"name": "Changed outside preview"}]
        return apply(api, original, before, expected)

    monkeypatch.setattr(field_edit, "apply_edit", stale)
    assert cli.main(args) == 1
    assert [p["urls"][0]["type"] for p in people] == ["work", "home", "home"]
    assert server.writes == baseline + 2


def test_singleton_group_never_offers_keep_both(api, server, monkeypatch, tmp_path, capsys):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "b", "r", "q"])
    for person in people:
        person["biographies"] = [{"value": "Old note", "contentType": "TEXT_PLAIN"}]
    args[-1] = edit_file(tmp_path, {"biographies": [{"value": "New note"}]})
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Keep both" not in text
    assert all(p["biographies"][0]["value"] == "Old note" for p in people)
    assert server.writes == baseline


def test_all_reuses_group_and_names_label_change(api, server, monkeypatch, tmp_path, capsys):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "r", "q"])
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    before_selected = text.split("Selected changes:", 1)[0]
    assert before_selected.count("Website: https://example.com/same") == 1
    assert "Change label from 'work' to 'home' for all listed entries" in text
    assert "Keep the 'work' label for all listed entries" in text
    assert "Label: work → home" in text
    assert "After replacement: home" not in text
    assert server.writes == baseline
    assert all(p["urls"][0]["type"] == "work" for p in people)


def test_initial_subset_still_shows_affected_group(api, server, monkeypatch, tmp_path, capsys):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, ["1-2", "q"])
    assert cli.main(args) == 0
    review = capsys.readouterr().out.split("Review website differences:", 1)[1]
    assert "Review Person 1" in review and "Review Person 2" in review
    assert "Review Person 3" not in review
    assert server.writes == baseline


def test_reused_compact_group_view_restores_conflict_menu(
    api, server, monkeypatch, tmp_path, capsys
):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "v", "q"], count=12)
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Review website differences:" not in text
    assert "Review Person 12" in text
    assert text.count("Change label from 'work' to 'home' for all listed entries") == 2
    assert text.count("Select all") == 1  # Viewer restores the new decision menu, not selection.
    assert server.writes == baseline


def test_mixed_changes_still_display_group_context(api, server, monkeypatch, tmp_path, capsys):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "q"])
    args[-1] = edit_file(
        tmp_path,
        {
            "urls": [{"value": "https://example.com/same", "type": "home"}],
            "nicknames": [{"value": "New nickname"}],
        },
    )
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Review website differences: 3 entries across 3 contacts" in text
    assert "Nickname additions:" in text
    assert server.writes == baseline


def test_differing_saved_labels_are_not_described_as_one_value(
    api, server, monkeypatch, tmp_path, capsys
):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "r", "q"])
    people[0]["urls"][0]["type"] = "other"
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Use the incoming labels shown above for all listed entries" in text
    assert "Change label from 'work' to 'home' for all listed entries" not in text
    assert "Label: other → home" in text and "Label: work → home" in text
    assert server.writes == baseline


def test_non_label_replacement_keeps_all_changed_details():
    from contacts_cli.field_change_groups import edit_item
    from contacts_cli.field_edit_ui import EntryEdit
    from contacts_cli.shared_changes import SharedChange, decision_labels

    item = edit_item(
        1,
        1,
        {"resourceName": "people/c1"},
        EntryEdit(
            "update",
            "organizations",
            old={"name": "Example", "title": "Old", "department": "QA"},
            new={"name": "Example", "title": "New", "department": "Engineering"},
        ),
    )
    assert "Title: Old" in item.blocks["saved"] and "Department: QA" in item.blocks["saved"]
    assert "Title: New" in item.blocks["replacement"]
    assert "Department: Engineering" in item.blocks["replacement"]
    assert decision_labels([SharedChange(1, 1, "Example", (), "Changes", {})]) == (
        "Keep saved values",
        "Use incoming values",
    )


def test_single_remaining_update_names_label_change():
    from contacts_cli.field_edit_ui import EntryEdit, edit_text

    edit = EntryEdit(
        "update",
        "urls",
        {"value": "https://example.com", "type": "work"},
        {"value": "https://example.com", "type": "home"},
    )
    text = edit_text(edit)
    assert text == "Website: https://example.com\n    Label: work → home"


def test_other_url_addition_does_not_disable_group_review(
    api, server, monkeypatch, tmp_path, capsys
):
    args, _, baseline = prepare(api, server, monkeypatch, tmp_path, ["all", "q"])
    args[-1] = edit_file(
        tmp_path,
        {
            "urls": [
                {"value": "https://example.com/same", "type": "home"},
                {"value": "https://example.com/another", "type": "work"},
            ]
        },
    )
    assert cli.main(args) == 0
    text = capsys.readouterr().out
    assert "Review website differences: 3 entries across 3 contacts" in text
    assert "Change label from 'work' to 'home' for all listed entries" in text
    assert server.writes == baseline


def test_ten_contacts_group_eight_and_choose_two_ambiguous_targets(
    api, server, monkeypatch, tmp_path, capsys
):
    args, people, baseline = prepare(
        api, server, monkeypatch, tmp_path, ["all", "r", "r", "2", "r", "2", "y"], count=10
    )
    for i in (5, 9):
        people[i]["urls"].append({"value": "https://example.com/same", "type": "home"})
    original = deepcopy(people)
    args[-1] = edit_file(
        tmp_path,
        {
            "urls": [
                {"value": "https://example.com/same", "type": "revised"},
                {"value": "https://example.com/another", "type": "new"},
            ]
        },
    )
    assert cli.main(args) == 0
    for i, person in enumerate(people):
        expected = deepcopy(original[i]["urls"])
        expected[1 if i in (5, 9) else 0]["type"] = "revised"
        expected.append({"value": "https://example.com/another", "type": "new"})
        assert person["urls"] == expected
        assert {k: v for k, v in person.items() if k not in {"urls", "etag", "metadata"}} == {
            k: v for k, v in original[i].items() if k not in {"urls", "etag", "metadata"}
        }
    assert server.writes == baseline + 10
    patches = [c for c in server.calls if c[0] == "PATCH"]
    assert len(patches) == 10 and all(c[2]["updatePersonFields"] == ["urls"] for c in patches)
    text = capsys.readouterr().out
    assert "Review website differences: 8 entries across 8 contacts" in text
    assert text.count("Which saved website entry should receive") == 2


@pytest.mark.parametrize("addition_first", [False, True])
def test_independent_addition_and_subset_choices_save_exact_entries(
    api, server, monkeypatch, tmp_path, addition_first
):
    # Selecting one conflict, then keeping the remaining group, must not skip new URL additions.
    args, people, baseline = prepare(
        api, server, monkeypatch, tmp_path, ["all", "2" if addition_first else "1", "r", "k", "y"]
    )
    entries = [
        {"value": "https://example.com/same", "type": "home"},
        {"value": "https://example.com/another", "type": "new"},
    ]
    args[-1] = edit_file(tmp_path, {"urls": entries[::-1] if addition_first else entries})
    assert cli.main(args) == 0
    assert [p["urls"][0]["type"] for p in people] == ["home", "work", "work"]
    assert all(p["urls"][1] == entries[1] for p in people)
    assert server.writes == baseline + 3


@pytest.mark.parametrize("answer", ["q", None])
def test_cancel_ambiguous_target_discards_group_choices_and_additions(
    api, server, monkeypatch, tmp_path, answer
):
    args, people, baseline = prepare(api, server, monkeypatch, tmp_path, [])
    people[2]["urls"].append({"value": "https://example.com/same", "type": "other"})
    original = deepcopy(people)
    answers = iter(["all", "r", "r", answer])

    def respond():
        assert server.writes == baseline
        value = next(answers)
        if value is None:
            raise EOFError
        return value

    monkeypatch.setattr("builtins.input", respond)
    args[-1] = edit_file(
        tmp_path,
        {
            "urls": [
                {"value": "https://example.com/same", "type": "home"},
                {"value": "https://example.com/another"},
            ]
        },
    )
    assert cli.main(args) == 0
    assert people == original and server.writes == baseline


@pytest.mark.parametrize(
    "field,first,second,independent",
    [
        ("urls", {"value": "https://example.com/a"}, {"value": "https://example.com/b"}, True),
        (
            "urls",
            {"value": "https://example.com/a"},
            {"value": "https://example.com/a", "type": "other"},
            False,
        ),
        ("organizations", {"name": "Example"}, {"name": "  EXAMPLE "}, False),
        ("organizations", {"name": "Example"}, {"name": "Different"}, True),
        ("nicknames", {"value": "One"}, {"value": "Two"}, True),
        ("names", {"givenName": "One"}, {"givenName": "Two"}, False),
        ("addresses", {"city": "One"}, {"city": "Two"}, False),
    ],
)
def test_independence_uses_matching_identity_not_field_alone(field, first, second, independent):
    from contacts_cli.field_change_groups import independent_edit
    from contacts_cli.field_edit import FieldChange

    peers = [FieldChange(1, field, first), FieldChange(1, field, second)]
    assert independent_edit(peers[0], peers) is independent
    assert independent_edit(peers[1], peers) is independent


def test_ambiguous_preview_uses_only_actionable_batch_numbers():
    from contacts_cli.field_change_groups import conflict_item
    from contacts_cli.list_view import list_pages
    from contacts_cli.merge_conflicts import Conflict
    from contacts_cli.shared_changes import group_view

    conflict = Conflict(
        "urls",
        [0, 1],
        [
            {"value": "https://example.com/same", "type": "home"},
            {"value": "https://example.com/same", "type": "new-label"},
        ],
        {"value": "https://example.com/same", "type": "new-label1"},
        [],
    )
    items = [conflict_item(n, n, {"resourceName": f"people/c{n}"}, conflict) for n in (11, 19)]
    view = group_view(items)
    text = "\n".join(line for page in list_pages([view], 120, 20) for line in page)
    assert "Saved entry #1" not in text and "Saved entry #2" not in text
    assert "Incoming label: new-label1" in text
    assert "'home' and 'new-label'" in text
    assert "11." in text and "19." in text
    assert "during review.\n\n" in text


def test_shared_page_separator_preserves_first_two_groups():
    from contacts_cli.list_view import RepeatedNote, list_pages

    views = [
        (
            "Website differences: 8 entries across 8 contacts",
            [(n, f"Contact {n}") for n in (1, 3, 5, 7, 9, 13, 15, 17)],
            RepeatedNote(
                "Website: https://example.com/same\nLabel differs:\n  Saved: new\n  Incoming: newer"
            ),
        ),
        (
            "Website additions: 10 entries across 10 contacts",
            [(n, f"Contact {n}") for n in range(2, 21, 2)],
            RepeatedNote("Website: https://example.com/other — new"),
        ),
    ]
    pages = list_pages(views, 120, 20)
    assert len(pages) == 2
    for page, (_, rows, note) in zip(pages, views, strict=True):
        end = page.index(note.splitlines()[-1])
        assert page[end + 1] == ""
        assert all(any(f"{n}. Contact {n}" in line for line in page) for n, _ in rows)


@pytest.mark.parametrize("group_count", [3, 4])
def test_hidden_group_plural_and_full_view_spacing(monkeypatch, capsys, group_count):
    from contacts_cli.list_view import ListViews
    from contacts_cli.shared_changes import SharedChange, show_changes

    from .test_compact_lists import terminal

    terminal(monkeypatch, [])
    items = [
        SharedChange(
            g * 6 + i,
            g * 6 + i,
            f"Contact {g}-{i}",
            (g,),
            f"Group {g}",
            {"detail": f"Shared detail {g}"},
        )
        for g in range(group_count)
        for i in range(1, 7)
    ]
    with ListViews() as views:
        show_changes("Changes", items)
        compact = capsys.readouterr().out
        expected = "1 more change group" if group_count == 3 else "2 more change groups"
        assert expected in compact
        assert "1 more change groups" not in compact
        views.view(False)
        full = capsys.readouterr().out
        assert "Shared detail 0\n\n  1. Contact 0-1" in full
        assert all(f"Contact {g}-{i}" in full for g in range(group_count) for i in range(1, 7))


def test_ambiguous_differing_details_remain_visible_without_saved_numbers():
    from contacts_cli.field_change_groups import conflict_item
    from contacts_cli.merge_conflicts import Conflict
    from contacts_cli.shared_changes import group_view

    items = []
    for number in (11, 19):
        conflict = Conflict(
            "organizations",
            [0, 1],
            [
                {"name": "Example", "title": f"First {number}", "department": "QA"},
                {"name": "Example", "title": f"Second {number}", "location": "Example City"},
            ],
            {"name": "Example", "title": "New title"},
            [],
        )
        items.append(conflict_item(number, number, {"resourceName": f"people/c{number}"}, conflict))
    _, rows, note = group_view(items)
    assert "New title" in note and "during review." in note
    for number, text in rows:
        assert f"First {number}" in text and f"Second {number}" in text
        assert "Department: QA" in text and "Location: Example City" in text
        assert "Saved entry #" not in text


def test_identical_additions_stay_grouped_beside_keep_both_addition(capsys):
    from contacts_cli.field_change_groups import edit_item
    from contacts_cli.field_edit_ui import EntryEdit
    from contacts_cli.shared_changes import change_groups, show_changes

    items = []
    for contact in range(1, 11):
        person = {
            "resourceName": f"people/c{contact}",
            "names": [{"displayName": f"Person {contact}"}],
        }
        items.append(
            edit_item(
                None,
                contact,
                person,
                EntryEdit(
                    "addition", "urls", new={"value": "https://example.com/new", "type": "work"}
                ),
            )
        )
        if contact == 10:
            items.append(
                edit_item(
                    None,
                    contact,
                    person,
                    EntryEdit(
                        "addition",
                        "urls",
                        new={"value": "https://example.com/existing", "type": "home"},
                    ),
                )
            )
    groups = change_groups(items)
    assert [len(group) for group in groups] == [10, 1]
    assert [item.contact for item in groups[0]] == list(range(1, 11))
    assert groups[1][0].contact == 10
    show_changes("Selected additions", items)
    output = capsys.readouterr().out
    assert output.count("Website: https://example.com/new — work") == 1
    assert output.count("Website: https://example.com/existing — home") == 1
    assert "Website additions: 10 entries across 10 contacts" in output
    assert "Website additions: 1 entry across 1 contact" in output


@pytest.mark.parametrize("field,key", [("urls", "value"), ("organizations", "name")])
def test_identical_updates_separate_from_different_updates(field, key):
    from contacts_cli.field_change_groups import edit_item
    from contacts_cli.field_edit_ui import EntryEdit
    from contacts_cli.shared_changes import change_groups, group_view

    items = []
    for contact in range(1, 11):
        person = {"resourceName": f"people/c{contact}"}
        prop = "type" if field == "urls" else "title"
        old = {key: "same", prop: "old" if contact < 10 else "different"}
        new = {key: "same", prop: "new"}
        items.append(edit_item(None, contact, person, EntryEdit("update", field, old, new)))
    groups = change_groups(items)
    assert [len(group) for group in groups] == [9, 1]
    _, rows, note = group_view(groups[0])
    assert "old" in note and "new" in note
    assert all("old" not in row and "new" not in row for _, row in rows)
    assert groups[1][0].contact == 10


def test_small_groups_share_page_and_keep_separator():
    from contacts_cli.list_view import RepeatedNote, list_pages

    views = [
        ("Ten additions", [(n, f"Contact {n}") for n in range(1, 11)], RepeatedNote("URL: same")),
        ("Other addition", [(11, "Contact 10\n\tURL: other")], RepeatedNote("")),
    ]
    pages = list_pages(views, 100, 20)
    assert len(pages) == 1
    assert pages[0][pages[0].index("Other addition") - 1] == ""
    assert "URL: same" in pages[0]
    assert any("URL: other" in line for line in pages[0])


def test_small_group_moves_whole_when_wrapped_content_does_not_fit():
    from contacts_cli.list_view import RepeatedNote, list_pages

    views = [
        ("First", [(n, f"Contact {n}") for n in range(1, 6)], RepeatedNote("Context")),
        ("Second", [(6, "Long contact identity with wrapped content")], RepeatedNote("Details")),
        ("Third", [(7, "Short")], RepeatedNote("Info")),
    ]
    pages = list_pages(views, 22, 11)
    assert len(pages) == 2
    assert "Second" not in pages[0]
    assert "Second" in pages[1] and "Third" in pages[1]
    assert all(len(page) <= 11 for page in pages)


def test_packed_large_group_repeats_context_and_keeps_all_entries():
    from contacts_cli.list_view import RepeatedNote, list_pages

    views = [
        ("Large", [(n, f"item-{n}") for n in range(1, 16)], RepeatedNote("Shared value")),
        ("Small", [(16, "last-item")], RepeatedNote("Other value")),
    ]
    pages = list_pages(views, 100, 10)
    assert all(len(page) <= 10 for page in pages)
    for page in pages:
        if any("item-" in line for line in page):
            assert any(line.startswith("Shared value") for line in page)
    text = "\n".join(line for page in pages for line in page)
    assert all(text.count(f". item-{n}\n") == 1 for n in range(1, 16))
    assert text.count("last-item") == 1


def test_packed_groups_hide_page_option_when_one_page(monkeypatch, capsys):
    import os
    import sys

    from contacts_cli.list_view import ListViews, RepeatedNote

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **_: os.terminal_size((100, 25))
    )
    with ListViews() as views:
        views.enabled = True
        views.views = [
            ("Additions", [(n, f"Contact {n}") for n in range(1, 11)], RepeatedNote("URL: same")),
            ("Other addition", [(11, "Contact 10")], RepeatedNote("URL: other")),
        ]
        assert len(views.pages()) == 1
        views.remember_prompt("Selection: ", sys.stdout, "", False)
        text = capsys.readouterr().out
        assert "View full" in text
        assert "View pages" not in text

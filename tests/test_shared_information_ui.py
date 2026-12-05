"""Flat optional copying edits drafts, with explicit recipients and transactional Back."""

import os
from copy import deepcopy

import pytest

from contacts_cli.candidate_review_ui import review_candidates
from contacts_cli.shared_information import SharedSource
from tests.test_candidate_review import settings
from tests.test_candidate_review_cli import result
from tests.test_scan_picker import terminal
from tests.test_shared_information import source
from tests.transcript_capture import save_capture, screen_text


def review(monkeypatch, answers, data=None, *, model=False, items=None, geometry=None):
    data = source() if data is None else data
    before = deepcopy(data)
    scan = result(items)
    snapshot = deepcopy(scan.candidates)
    stream, replies = terminal(monkeypatch, answers)
    if geometry is not None:
        monkeypatch.setenv("COLUMNS", str(geometry[0]))
        monkeypatch.setenv("LINES", str(geometry[1]))
    saved = []
    review_candidates(
        scan,
        settings(),
        shared_loader=lambda: SharedSource(
            data, "Saved source" if model else "Supplied file", model
        ),
        save_plan=lambda plan, people: saved.append(deepcopy(people)) or 0,
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert data == before and scan.candidates == snapshot
    save_capture(
        os.environ.get("CONTACTS_CLI_SHARED_TRANSCRIPTS"),
        os.environ.get("PYTEST_CURRENT_TEST", "shared").split("::")[-1],
        stream.getvalue(),
        {},
    )
    return text, saved


def test_file_assignment_preview_and_name_change(monkeypatch):
    text, saved = review(monkeypatch, ["1,2", "a", "2", "1,2", "1", "t", "New name", "s"])
    assert saved[0][0]["names"] == [{"unstructuredName": "New name"}]
    assert "organizations" not in saved[0][0]
    assert saved[0][1]["organizations"] == source()["organizations"]
    assert saved[0][1]["addresses"] == source()["addresses"]
    assert "phoneNumbers" not in saved[0][1]
    assert "Recipients:" not in text and "Shared information for" not in text


@pytest.mark.parametrize("include_phones", [False, True])
def test_model_components_and_explicit_phone_selection(monkeypatch, include_phones):
    text, saved = review(
        monkeypatch, ["1,2", "a", "all", "all" if include_phones else "1,3,4", "s"], model=True
    )
    for person in saved[0]:
        assert person["organizations"] == [{"name": "Example Company", "location": "West"}]
        assert ("phoneNumbers" in person) == include_phones
    assert "Manager" not in text and "Sales" not in text
    assert "Company components" not in text and "Model phone numbers" not in text


def test_backtracking_preserves_then_explicitly_resets_edits(monkeypatch):
    text, saved = review(monkeypatch, ["1,2", "a", "1", "1", "c", "b", "c", "y", "s", "k"])
    assert len(saved[0]) == 1
    assert "organizations" not in saved[0][0]
    assert len(saved[0][0]["emailAddresses"]) == 2
    assert text.count("Reset these draft edits") == 2


def test_unresolved_names_do_not_require_copying(monkeypatch):
    text, saved = review(monkeypatch, ["3", "s", "l", "k"])
    assert len(saved) == 1 and "names" not in saved[0][0]
    assert "Information to copy" not in text


@pytest.mark.parametrize(
    "answers",
    [
        ["q"],
        ["1", "q"],
        ["1", "a", "q"],
        ["1,2", "a", {"eof": True}],
        ["1", "a", "", "q"],
    ],
)
def test_cancel_preserves_discovery(answers, monkeypatch):
    text, saved = review(monkeypatch, answers)
    assert not saved and "no contacts saved" in text


@pytest.mark.parametrize("columns,lines", [(38, 12), (90, 24), (140, 65)])
def test_wrapped_fields_and_destination_pages(monkeypatch, columns, lines):
    data = {
        "userDefined": [{"key": f"Field {n}", "value": "Long value " * 7} for n in range(1, 13)]
    }
    items = [
        {"number": n, "email": f"person{n}@company.example", "names": [f"Person {n}"]}
        for n in range(1, 13)
    ]
    page = {"pages": "all"} if lines < 65 else "v"
    text, saved = review(
        monkeypatch,
        ["all", "a", page, "2,12", page, "12", "s"],
        data,
        items=items,
        geometry=(columns, lines),
    )
    import shutil

    assert shutil.get_terminal_size() == (columns, lines)
    if lines < 65:
        first_page = text.split("Page 1 of ", 1)[1].split("Enter/n:", 1)[0]
        assert all(len(line) <= columns for line in first_page.splitlines()[1:])
    else:
        assert "Page 1 of" not in text
    assert saved[0][1]["userDefined"] == [data["userDefined"][-1]]
    assert saved[0][11]["userDefined"] == [data["userDefined"][-1]]
    assert all("userDefined" not in p for i, p in enumerate(saved[0]) if i not in (1, 11))
    assert "Field 12" in text and "person12@company.example" in text


def test_formatted_address_and_multiline_note_are_visible(monkeypatch):
    data = {
        "addresses": [{"formattedValue": "123 Example Street\nExample City", "type": "work"}],
        "biographies": [{"value": "First line\nLast line", "contentType": "TEXT_PLAIN"}],
    }
    text, saved = review(monkeypatch, ["1", "a", "all", "s"], data)
    assert saved[0][0]["addresses"] == data["addresses"]
    assert saved[0][0]["biographies"] == data["biographies"]
    assert "123 Example Street" in text and "Last line" in text


def test_company_entries_remain_separate_without_component_prompt(monkeypatch):
    data = {
        "organizations": [
            {"name": "First Company", "location": "West", "title": "Manager"},
            {"name": "Second Company", "title": "Engineer"},
        ]
    }
    text, saved = review(monkeypatch, ["1", "a", "all", "s"], data, model=True)
    assert saved[0][0]["organizations"] == [
        {"name": "First Company", "location": "West"},
        {"name": "Second Company"},
    ]
    assert "Manager" not in text and "Engineer" not in text


@pytest.mark.parametrize("data", [{}, {"phoneNumbers": [{"value": "+12025550142"}]}])
def test_model_empty_and_phone_only_can_skip_all(monkeypatch, data):
    answers = ["1", "a"] + ([""] if data else []) + ["q"]
    text, saved = review(monkeypatch, answers, data, model=True)
    assert not saved
    assert "Information added to the draft" not in text

"""Shared review keeps field selection distinct from candidate recipient selection."""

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


def test_file_assignment_preview_and_name_change(monkeypatch):
    data = source()
    before = deepcopy(data)
    stream, replies = terminal(
        monkeypatch, ["1,2", "s", "1,2", "2", "3", "none", "n", "1", "t", "New name", "q"]
    )
    review_candidates(
        result(), settings(), shared_loader=lambda: SharedSource(data, "Shared file", False)
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Shared information for 2 proposed contacts" in text
    assert "Recipients: #2 Jane Doe" in text
    assert "Recipients: none" in text
    assert "Name for proposed contact #1: New name" in text
    assert "\n\n\n" not in text
    assert data == before
    save_capture(
        os.environ.get("CONTACTS_CLI_SHARED_TRANSCRIPTS"),
        "file-subsets-name",
        stream.getvalue(),
        {},
    )


def test_model_components_and_explicit_phone_selection(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1,2", "s", "all", "", "", "q"])
    review_candidates(
        result(), settings(), shared_loader=lambda: SharedSource(source(), "Model: Example", True)
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    final = text.split("Shared information for 2 proposed contacts:", 1)[1]
    assert "Example Company" in final and "West" in final
    assert "Manager" not in final and "Sales" not in final
    assert "+1 202" not in final
    assert "Model phone numbers" in text and "Enter = none" in text
    save_capture(
        os.environ.get("CONTACTS_CLI_SHARED_TRANSCRIPTS"), "model-defaults", stream.getvalue(), {}
    )


def test_backtracking_resets_scopes_and_combined_number_is_retained(monkeypatch):
    calls = []
    stream, replies = terminal(
        monkeypatch, ["1,2", "s", "1", "none", "b", "c", "all", "s", "c", "q"]
    )

    def load():
        calls.append(True)
        return SharedSource(source(), "Shared file", False)

    review_candidates(result(), settings(), shared_loader=load)
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert calls == [True]
    assert "Shared choices reset" in text
    final = text.rsplit("Shared information for 1 proposed contact:", 1)[1]
    assert "Recipients: the proposed contact (#1)" in final
    assert "1. Jane Doe" in final and "2. Jane Doe" not in final
    assert "jane@outside.example" in final and "jane@company.example" in final
    save_capture(
        os.environ.get("CONTACTS_CLI_SHARED_TRANSCRIPTS"),
        "backtrack-combine",
        stream.getvalue(),
        {},
    )


def test_unresolved_names_block_loading_model(monkeypatch):
    stream, replies = terminal(monkeypatch, ["3", "s", "q"])
    review_candidates(
        result(), settings(), shared_loader=lambda: pytest.fail("model read before names resolved")
    )
    replies.assert_finished()
    assert "Name for proposed contact #3" in screen_text(stream.getvalue())


@pytest.mark.parametrize(
    "answers", [["q"], ["1", "q"], ["1", "s", "q"], ["1", "s", "1", {"eof": True}]]
)
def test_cancel_preserves_discovery(answers, monkeypatch):
    scan = result()
    before = deepcopy(scan)
    stream, replies = terminal(monkeypatch, answers)
    review_candidates(
        scan, settings(), shared_loader=lambda: SharedSource(source(), "Shared file", False)
    )
    replies.assert_finished()
    assert scan.candidates == before.candidates
    assert "no contacts saved" in screen_text(stream.getvalue())


@pytest.mark.parametrize("columns,lines", [(38, 12), (90, 24), (140, 65)])
def test_wrapped_shared_fields_and_recipient_pages(monkeypatch, columns, lines):
    data = {
        "userDefined": [
            {"key": f"Field {n}", "value": "Long shared value " * 7} for n in range(1, 13)
        ]
    }
    items = [
        {"number": n, "email": f"person{n}@company.example", "names": [f"Person {n}"]}
        for n in range(1, 13)
    ]
    page = {"pages": "all"} if lines < 65 else "p"
    answers = ["all", "s", page, "v", "12", page, "2,12", "v", "q"]
    stream, replies = terminal(monkeypatch, answers)
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    review_candidates(
        result(items), settings(), shared_loader=lambda: SharedSource(data, "Shared file", False)
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Field 12" in text and "#2 Person 2; #12 Person 12" in text
    assert ("Page 1 of" in text) == (lines < 65)
    if lines == 65:
        assert "fits on one page" in text
    save_capture(
        os.environ.get("CONTACTS_CLI_SHARED_TRANSCRIPTS"),
        f"geometry-{columns}-{lines}",
        stream.getvalue(),
        {},
    )


def test_formatted_address_and_multiline_note_are_visible(monkeypatch):
    data = {
        "addresses": [{"formattedValue": "123 Example Street\nExample City", "type": "work"}],
        "biographies": [{"value": "First line\nLast line", "contentType": "TEXT_PLAIN"}],
    }
    stream, replies = terminal(monkeypatch, ["1", "s", "q"])
    review_candidates(
        result(), settings(), shared_loader=lambda: SharedSource(data, "Shared file", False)
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "123 Example Street" in text and "Example City" in text
    assert "First line" in text and "Last line" in text
    assert "Empty entry" not in text


def test_invalid_company_component_subset_reprompts_and_keeps_other_company_separate(monkeypatch):
    data = {
        "organizations": [
            {"name": "First Company", "location": "West", "title": "Manager"},
            {"name": "Second Company", "title": "Engineer"},
        ]
    }
    stream, replies = terminal(monkeypatch, ["1", "s", "all", "2", "1,3", "", "q"])
    review_candidates(result(), settings(), shared_loader=lambda: SharedSource(data, "Model", True))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "provide a company, title, or department" in text
    final = text.split("Shared information for 1 proposed contact:")[1]
    assert "First Company; Title: Manager" in final
    assert "Second Company" in final and "Engineer" not in final and "West" not in final


def test_model_empty_and_phone_only_can_skip_all(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1", "s", "", "q"])
    review_candidates(
        result(),
        settings(),
        shared_loader=lambda: SharedSource(
            {"phoneNumbers": source()["phoneNumbers"]}, "Model", True
        ),
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    final = text.split("Shared information for 1 proposed contact:")[1]
    assert "No shared information selected" in final
    assert "+1 202" not in final

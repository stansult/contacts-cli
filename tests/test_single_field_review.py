"""A single immediately reviewed conflict reuses its proposal, not stale context."""

from copy import deepcopy

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup
from .test_field_edit import edit_file


@pytest.mark.parametrize("ambiguous", [False, True])
@pytest.mark.parametrize("apply", [False, True])
def test_single_conflict_details_once_and_save_only_chosen_entry(
    api, server, monkeypatch, tmp_path, capsys, ambiguous, apply
):
    answers = ["r"] + (["2"] if ambiguous else []) + ([] if apply else ["y"])
    _, _, baseline = setup(api, server, monkeypatch, answers)
    saved = [{"value": "+12025550142 x42", "type": "work"}]
    if ambiguous:
        saved.append({"value": "+1 202-555-0142 ext. 42", "type": "home"})
    server.person["phoneNumbers"] = deepcopy(saved)
    edits = {"phoneNumbers": [{"value": "+12025550142 x42", "type": "reviewed"}]}
    args = ["add-field", "--contact", "c123", "--file", edit_file(tmp_path, edits)]
    assert cli.main(args + (["--apply"] if apply else [])) == 0
    text = capsys.readouterr().out
    assert text.count("Label differs:") == len(saved)
    assert "Contact: Jane Example" not in text
    assert "Jane Example (c123)" in text
    if ambiguous:
        assert "Which saved phone entry" in text
        assert "Choose one saved entry" in text
    saved[-1]["type"] = "reviewed"
    assert server.person["phoneNumbers"] == saved
    assert server.writes == baseline + 1


def test_single_conflict_cancel_keeps_data(api, server, monkeypatch, tmp_path, capsys):
    _, _, baseline = setup(api, server, monkeypatch, ["q"])
    server.person["urls"] = [{"value": "https://example.com", "type": "work"}]
    before = deepcopy(server.person)
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "home"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert capsys.readouterr().out.count("Label differs:") == 1
    assert server.person == before and server.writes == baseline


def test_subset_and_reselection_repeat_needed_context(api, server, monkeypatch, tmp_path, capsys):
    _, _, baseline = setup(api, server, monkeypatch, ["1", "r", "n", "1", "q"])
    server.person["urls"] = [{"value": "https://example.com", "type": "work"}]
    before = deepcopy(server.person)
    path = edit_file(
        tmp_path,
        {
            "urls": [
                {"value": "https://example.com", "type": "home"},
                {"value": "https://example.com/new"},
            ]
        },
    )
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    text = capsys.readouterr().out
    assert text.count("Contact: Jane Example") == 2
    assert text.count("Label differs:") == 4  # Both proposals and both fresh individual reviews.
    assert server.person == before and server.writes == baseline


def test_changed_conflict_snapshot_is_not_reused(api, server, monkeypatch, tmp_path, capsys):
    from contacts_cli import field_edit

    _, _, baseline = setup(api, server, monkeypatch, ["q"])
    server.person["urls"] = [{"value": "https://example.com", "type": "work"}]
    original = field_edit.proposal_groups

    def different_snapshot(*args, **kwargs):
        shown = deepcopy(original(*args, **kwargs))
        shown.saved[0]["type"] = "different"
        return shown

    monkeypatch.setattr(field_edit, "proposal_groups", different_snapshot)
    path = edit_file(tmp_path, {"urls": [{"value": "https://example.com", "type": "home"}]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    text = capsys.readouterr().out
    assert text.count("Label differs:") == 2
    assert "Contact: Jane Example" in text
    assert server.writes == baseline

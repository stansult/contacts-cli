"""Review CLI and transcripts use the strict metadata fixture, never a contact API."""

import os
from copy import deepcopy
from types import SimpleNamespace

import pytest

from contacts_cli import cli
from contacts_cli.candidate_review_ui import review_candidates
from contacts_cli.discovery_store import DiscoveryStore
from tests.test_candidate_review import candidates, settings
from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.test_scan_picker import terminal
from tests.transcript_capture import save_capture, screen_text

discovery_api = fixture_discovery_api


def result(items=None, *, complete=True, gaps=False):
    return SimpleNamespace(
        candidates=items or candidates(), snapshot={"complete": complete, "gaps": gaps}
    )


@pytest.mark.parametrize(
    "case,answers",
    [
        ("combine-name-preview", ["all", "c", "e", "t", "Company team", "q"]),
        ("undo-and-blank", ["all", "c", "e", "t", "Edited", "x", "y", "3", "l", "q"]),
        ("reselect", ["1,2", "c", "b", "4", "q"]),
        ("cancel-name", ["3", "3", "q"]),
        ("invalid-combine", ["1,2", "invalid", "c", "c", "q"]),
        ("return-name", ["3", "3", "", "3", "2", "b", "q"]),
    ],
)
def test_review_transcript(case, answers, monkeypatch):
    source = result()
    before = deepcopy(source)
    stream, replies = terminal(monkeypatch, answers)
    review_candidates(source, settings(), email_label="work")
    replies.assert_finished()
    assert source.candidates == before.candidates
    text = screen_text(stream.getvalue())
    assert "Matching search address/domain criteria" in text
    assert "Other participants in matching messages" in text
    assert "no contacts saved" in text
    if case == "combine-name-preview":
        assert "Company team" in text and "shared@company.example — work" in text
        assert "jane@outside.example — work" in text
    if case == "reselect":
        final = text.rsplit("Proposed contacts:", 1)[1]
        assert "empty@other.example" in final and "jane@" not in final
    save_capture(os.environ.get("CONTACTS_CLI_CANDIDATE_TRANSCRIPTS"), case, stream.getvalue(), {})


def test_cli_review_new_scan_then_resume_has_no_writes_or_saved_review(discovery_api, monkeypatch):
    api, http, _ = discovery_api
    stream, replies = terminal(monkeypatch, ["1,6", "c", "1", "1", "q"])
    assert (
        cli.main(
            [
                "collect-contact",
                "--search",
                http.source.data["query"],
                "--email-label",
                "work",
            ]
        )
        == 0
    )
    replies.assert_finished()
    store = DiscoveryStore()
    scan = store.list_scans()[0]["id"]
    with store.session(scan, http.source.account) as session:
        before = deepcopy(session.candidates())
    previous_calls = len(http.calls)
    stream, replies = terminal(monkeypatch, ["1", "1", "2", "q"])
    assert cli.main(["collect-contact", "--resume", scan]) == 0
    replies.assert_finished()
    assert len(http.calls) == previous_calls + 1
    assert not api.write_started
    with store.session(scan, http.source.account) as session:
        assert session.candidates() == before
    assert " — work" not in screen_text(stream.getvalue())


@pytest.mark.parametrize(
    "args",
    [
        ["--list-scans", "--email-label", "work"],
        ["--delete-scan", "a" * 32, "--email-label", "work"],
        ["--search", "x", "--email-label", " "],
    ],
)
def test_invalid_review_options_are_preflight(args, monkeypatch):
    terminal(monkeypatch, [])
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("invalid options connected"))
    assert cli.main(["collect-contact", *args]) == 1


def test_noninteractive_email_label_is_rejected_before_google(monkeypatch):
    monkeypatch.setattr(cli, "connect", lambda _: pytest.fail("redirected review connected"))
    assert cli.main(["collect-contact", "--search", "x", "--email-label", "work"]) == 1


@pytest.mark.parametrize("partial,gaps", [(True, False), (False, True)])
def test_partial_and_gap_review_stays_explicit(partial, gaps, monkeypatch):
    stream, replies = terminal(monkeypatch, ["4", "q"])
    review_candidates(result(complete=not partial, gaps=gaps), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    if partial:
        assert "Discovery is incomplete" in text
    if gaps:
        assert "Discovery is incomplete" in text
    assert "no contacts saved" in text


@pytest.mark.parametrize(
    "answers", [[{"eof": True}], ["3", "3", {"eof": True}], ["1", "1", "t", {"eof": True}]]
)
def test_eof_at_each_review_stage_closes_without_mutating(answers, monkeypatch):
    source = result()
    before = deepcopy(source.candidates)
    stream, replies = terminal(monkeypatch, answers)
    review_candidates(source, settings())
    replies.assert_finished()
    assert source.candidates == before
    assert "no contacts saved" in screen_text(stream.getvalue())


def test_long_groups_and_names_keep_all_numbers(monkeypatch):
    items = [
        {
            "number": i,
            "email": f"person{i}@{'company' if i % 2 else 'outside'}.example",
            "names": [f"Observed Person {n}" for n in range(25)],
        }
        for i in range(1, 15)
    ]
    stream, replies = terminal(
        monkeypatch, [{"pages": "all"}, "v", "13", "13", {"pages": "all"}, "25", "q"]
    )
    review_candidates(result(items), settings("to:company.example"))
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "  14." in text and "25. Observed Person 24" in text
    assert "Proposed contacts: 1" in text
    assert "Observed Person 24" in text.rsplit("Proposed contacts:", 1)[1]
    save_capture(
        os.environ.get("CONTACTS_CLI_CANDIDATE_TRANSCRIPTS"),
        "pages-and-names",
        stream.getvalue(),
        {},
    )


def test_typed_name_can_be_viewer_letter(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1", "1", "t", "", "t", "bad\x00name", "v", "q"])
    review_candidates(result(), settings())
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Enter = back; q = cancel" in text
    assert "unsupported control character" in text
    assert "  1. v\n" in text


def test_cli_partial_review_keeps_checkpoint(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    original = http.request
    interrupted = []

    def request(uri, *args, **kwargs):
        if "/messages/m2?" in uri and not interrupted:
            interrupted.append(True)
            raise KeyboardInterrupt
        return original(uri, *args, **kwargs)

    http.request = request
    stream, replies = terminal(monkeypatch, ["r", "all", "q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    replies.assert_finished()
    assert interrupted
    assert "Discovery is incomplete" in screen_text(stream.getvalue())
    scan = DiscoveryStore().list_scans()[0]["id"]
    with DiscoveryStore().session(scan, http.source.account) as session:
        assert session.snapshot()["inspected"] == 1
        assert not session.snapshot()["complete"]


def test_cli_review_exclusions_apply_before_selection(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    stream, replies = terminal(monkeypatch, ["q"])
    assert (
        cli.main(
            [
                "collect-contact",
                "--search",
                http.source.data["query"],
                "--exclude-other",
                "--exclude",
                "john@example.com",
            ]
        )
        == 0
    )
    replies.assert_finished()
    text = screen_text(stream.getvalue()).split("Matching search address/domain criteria:", 1)[1]
    assert "Other participants in matching messages" not in text
    assert "owner@example.com" not in text and "alias@example.com" not in text
    assert "john@example.com" not in text
    assert "outside.example" not in text


def test_empty_review_does_not_prompt(monkeypatch):
    stream, replies = terminal(monkeypatch, [])
    review_candidates(
        SimpleNamespace(candidates=[], snapshot={"complete": True, "gaps": False}), settings()
    )
    replies.assert_finished()
    assert "No email addresses to review" in screen_text(stream.getvalue())


def test_ctrl_c_during_cli_review_retains_discovery(discovery_api, monkeypatch):
    _, http, closed = discovery_api
    terminal(monkeypatch, [])

    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 130
    assert closed == [True]
    scan = DiscoveryStore().list_scans()[0]["id"]
    with DiscoveryStore().session(scan, http.source.account) as session:
        assert session.snapshot()["complete"]
        assert len(session.candidates()) == 7


def test_review_option_help_is_explicit(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["collect-contact", "--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "--review" not in help_text and "--email-label LABEL" in help_text
    assert "Create or update contacts from participants in Gmail messages." in help_text
    assert "Continue with separate contacts or combine addresses into one contact" in help_text
    assert "confirm changes before saving" in help_text


def test_bare_resume_picker_can_open_review(discovery_api, monkeypatch):
    _, http, _ = discovery_api
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    stream, replies = terminal(monkeypatch, ["1", "2", "2", "", "q"])
    assert cli.main(["collect-contact", "--resume"]) == 0
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    assert "Proposed contacts: 1" in text
    assert "Observed names: 1 name" not in text
    assert "Team" in text
    assert "Combine selected proposals into one contact" not in text


def test_changed_name_can_return_to_single_observed_name(monkeypatch):
    stream, replies = terminal(monkeypatch, ["1", "1", "t", "Replacement", "1", "1", "q"])
    review_candidates(result(), settings())
    replies.assert_finished()
    final = screen_text(stream.getvalue()).rsplit("Proposed contacts:", 1)[1]
    assert "Jane Doe" in final and "Replacement" not in final


def test_cli_name_review_is_one_timestamped_block(discovery_api, monkeypatch):
    import re

    _, http, _ = discovery_api
    stream, replies = terminal(monkeypatch, ["1", "1", "1", "q"])
    assert cli.main(["collect-contact", "--search", http.source.data["query"]]) == 0
    replies.assert_finished()
    text = screen_text(stream.getvalue())
    name_block = text.split("Edit contact:", 1)[1].split("Choose an option", 1)[0]
    assert not re.search(r"\[\d{2}:\d{2}:\d{2}\]", name_block)

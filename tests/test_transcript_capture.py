"""Independent capture contracts: artifacts must faithfully expose tested interactions."""

import json

import pytest

from scripts.review_transcripts import build_index

from .transcript_capture import Answers, TranscriptStream, save_capture, screen_text


def test_redraw_resolution_preserves_answers_blank_lines_and_alignment():
    raw = "Working spinner\r               \rFinished.\n\n  1. Name\n     Detail\nChoice: y\n"
    assert screen_text(raw) == "Finished.\n\n  1. Name\n     Detail\nChoice: y\n"
    assert screen_text("abcdef\rXY\n") == "XYcdef\n"  # CR does not itself erase the line.


def test_answers_echo_reject_extra_prompts_and_detect_unused_input():
    stream = TranscriptStream()
    answers = Answers(stream, ["r", "q"])
    stream.write("Choice: ")
    assert answers() == "r"
    assert stream.getvalue() == "Choice: r\n"
    with pytest.raises(AssertionError, match="unused"):
        answers.assert_finished()
    assert answers() == "q"
    answers.assert_finished()
    with pytest.raises(AssertionError, match="extra prompt"):
        answers()


def test_pager_navigation_and_eof_are_visible_and_bounded():
    stream = TranscriptStream()
    answers = Answers(stream, [{"pages": "all"}, {"eof": True}])
    assert answers() == "p"
    stream.write("Enter/n: next page; q: return: ")
    assert answers() == "n"
    stream.write("b: previous page; Enter/q: return: ")
    assert answers() == ""
    with pytest.raises(EOFError):
        answers()
    answers.assert_finished()
    assert "<EOF>" in stream.getvalue()
    broken = Answers(stream, [{"pages": "all"}])
    broken()
    stream.write("Selection: ")
    with pytest.raises(AssertionError, match="Expected pager"):
        broken()


def test_capture_retains_raw_and_failed_status_in_index(tmp_path):
    data = {"scenario": "synthetic", "description": "Example", "status": "failed", "writes": 0}
    raw = "\rSpinner\r       \rFailure\n"
    save_capture(tmp_path, "synthetic", raw, data)
    assert (tmp_path / "synthetic.raw.txt").read_bytes() == raw.encode()
    assert (tmp_path / "synthetic.txt").read_text() == "Failure\n"
    assert json.loads((tmp_path / "synthetic.json").read_text()) == data
    build_index(tmp_path, 1, {"commit": "test", "dirty": True, "source_sha256": "test"})
    index = (tmp_path / "INDEX.md").read_text()
    assert "| failed | exception | 0 |" in index
    assert "Pytest exit: 1" in index
    assert json.loads((tmp_path / "manifest.json").read_text())["transcripts"] == 1


def test_capture_disabled_creates_no_artifacts(tmp_path):
    save_capture(None, "test", "text", {})
    assert list(tmp_path.iterdir()) == []

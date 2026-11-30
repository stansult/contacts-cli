"""Import selection shows a short overview; decisions show full relevant details."""

import pytest

from contacts_cli import cli

from .test_contact_merge import incoming, setup


def test_single_match_review_is_shown_once(api, server, monkeypatch, tmp_path, capsys):
    args = setup(api, server, monkeypatch, tmp_path, [incoming(server)], ["s"])
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.count("Nothing new") == 1
    assert out.count("matching email") == 1
    assert "Email:" in out
    assert "  s   Skip this input" in out
    assert server.writes == 0


def test_batch_overview_can_expand_before_selection(api, server, monkeypatch, tmp_path, capsys):
    inputs = [
        incoming(server),
        {
            "names": [{"unstructuredName": "New Person"}],
            "emailAddresses": [{"value": "new@example.com"}],
            "urls": [{"value": "https://example.com/details"}],
        },
    ]
    args = setup(api, server, monkeypatch, tmp_path, inputs, [])
    answers = iter(["v", "q"])
    calls = 0

    def answer():
        nonlocal calls
        out = capsys.readouterr().out
        if calls == 0:
            assert "Nothing new" in out and "New contact" in out
            assert "https://example.com/details" not in out
            assert "matching email" not in out
            assert "2. New Person" in out
        else:
            assert "https://example.com/details" in out
            assert "matching email" in out
        calls += 1
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    assert cli.main(args) == 0
    assert calls == 2 and server.writes == 0


@pytest.mark.parametrize("count", [1, 3])
@pytest.mark.parametrize("has_match", [False, True])
def test_duplicate_check_result_reported_once(
    api, server, monkeypatch, tmp_path, capsys, count, has_match
):
    inputs = [{"emailAddresses": [{"value": f"new-{i}@example.com"}]} for i in range(count)]
    if has_match:
        inputs[0] = incoming(server)
    args = setup(
        api, server, monkeypatch, tmp_path, inputs, ["q" if count > 1 or has_match else "n"]
    )
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.count("No possible duplicates found.") == (0 if has_match else 1)
    assert server.writes == 0

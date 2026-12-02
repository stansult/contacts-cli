"""The canonical Gmail collection command has a silent legacy spelling."""

import sys

import pytest

from contacts_cli import cli


@pytest.mark.parametrize("command", ["collect-email", "sender-sync"])
@pytest.mark.parametrize("prefix", [[], ["--token", "sender-sync"], ["--token=sender-sync"]])
def test_canonical_help_for_both_spellings(command, prefix, capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["contacts-cli"])
    with pytest.raises(SystemExit) as result:
        cli.main([*prefix, command, "--help"])
    assert result.value.code == 0
    text = capsys.readouterr().out
    assert "usage: contacts-cli collect-email" in text
    assert "#collect-email-preview-and-apply" in text
    assert "sender-sync" not in text


def test_global_help_only_advertises_collect_email(capsys):
    with pytest.raises(SystemExit) as result:
        cli.main(["--help"])
    assert result.value.code == 0
    text = capsys.readouterr().out
    assert "collect-email" in text and "sender-sync" not in text


@pytest.mark.parametrize("command", ["collect-email", "sender-sync"])
@pytest.mark.parametrize(
    "source", [["--label", "Example/Delivery"], ["--search", "from:example.com"]]
)
def test_both_spellings_collect_and_rerun_without_duplicate_writes(
    command, source, api, server, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "connect", lambda _: api)
    if source[0] == "--search":
        server.search_results[source[1]] = {"m2", "m4"}
    args = [command, "--contact", "c123", *source, "--apply"]
    assert cli.main(args) == 0
    assert server.writes == 1
    assert cli.main(args) == 0
    assert server.writes == 1
    output = capsys.readouterr()
    assert "No additions needed" in output.out
    assert "deprecated" not in (output.out + output.err).lower()

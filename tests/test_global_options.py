"""Global help placement and options on either side of a command."""

from pathlib import Path

import pytest

from contacts_cli import cli


@pytest.mark.parametrize(
    "command",
    ["authorize", "list-email", "add-email", "remove-email", "collect-email", "duplicate"],
)
def test_global_help_only_at_top(command, capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    top = capsys.readouterr().out
    assert "--token" in top and "--auth-timeout" not in top
    with pytest.raises(SystemExit):
        cli.main([command, "--help"])
    help_text = capsys.readouterr().out
    assert "--token" not in help_text and "--auth-timeout" not in help_text
    assert "contacts-cli --help" in help_text


@pytest.mark.parametrize(
    "command",
    [
        "list-email",
        "list-emails",
        "add-emails",
        "remove-emails",
        "authorize",
        "collect-email",
        "duplicate",
    ],
)
@pytest.mark.parametrize("position", ["before", "after", "both"])
def test_global_option_positions(command, position, monkeypatch):
    captured = []
    monkeypatch.setattr(cli, "execute_command", lambda args: captured.append(args) or 0)
    inputs = [] if command == "authorize" else ["--contact", "people/c123"]
    if command == "add-emails":
        inputs += ["--add", "a@example.com"]
    if command == "remove-emails":
        inputs += ["--remove", "a@example.com"]
    if command == "collect-email":
        inputs += ["--label", "Example"]
    before = ["--token", "before.json", "--auth-timeout", "5"] if position != "after" else []
    after = ["--token", "after.json", "--auth-timeout", "9"] if position != "before" else []
    assert cli.main(before + [command] + inputs + after) == 0
    assert captured[0].token == Path("before.json" if position == "before" else "after.json")
    assert captured[0].auth_timeout == (5 if position == "before" else 9)
    expected = command.removesuffix("s") if command.endswith("emails") else command
    assert captured[0].command == expected


def test_plural_after_equals_global_and_alias_like_token(monkeypatch):
    captured = []
    monkeypatch.setattr(cli, "execute_command", lambda args: captured.append(args) or 0)
    assert (
        cli.main(
            ["--token=add-emails", "--auth-timeout=5", "list-emails", "--contact", "people/c123"]
        )
        == 0
    )
    assert captured[0].token == Path("add-emails")
    assert captured[0].command == "list-email"


@pytest.mark.parametrize("command", ["collect-emails", "collect-contacts"])
@pytest.mark.parametrize("position", ["before", "after", "equals"])
def test_collection_plural_routes_like_singular(command, position, monkeypatch):
    captured = []
    monkeypatch.setattr(cli, "execute_command", lambda args: captured.append(args) or 0)
    inputs = ["--search", "from:example.com"]
    if command == "collect-emails":
        inputs += ["--contact", "people/c123"]
    token = ["--token", command]
    if position == "equals":
        token = [f"--token={command}"]
    argv = [command, *inputs, *token] if position == "after" else [*token, command, *inputs]
    assert cli.main(argv) == 0
    assert captured[0].command == command.removesuffix("s")
    assert captured[0].token == Path(command)
    assert captured[0].search == "from:example.com"


@pytest.mark.parametrize("command", ["collect-emails", "collect-contacts"])
def test_collection_plural_help_matches_singular(command, capsys):
    with pytest.raises(SystemExit) as result:
        cli.main([command, "--help"])
    assert result.value.code == 0
    plural_help = capsys.readouterr().out
    with pytest.raises(SystemExit) as result:
        cli.main([command.removesuffix("s"), "--help"])
    assert result.value.code == 0
    assert plural_help == capsys.readouterr().out


def test_global_help_mentions_plural_forms_without_listing_aliases(capsys):
    with pytest.raises(SystemExit) as result:
        cli.main(["--help"])
    assert result.value.code == 0
    text = capsys.readouterr().out
    assert "Plural command forms are also accepted." in text
    assert "collect-emails" not in text and "collect-contacts" not in text

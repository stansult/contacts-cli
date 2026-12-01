"""Batch removal selects memberships, never deletes account labels."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.label_edit import memberships

from .test_contact_resolution import setup


def prepare(api, server, monkeypatch, answers=None):
    other, label, baseline = setup(api, server, monkeypatch, answers)
    for person in (server.person, other):
        person.setdefault("memberships", []).append(
            {"contactGroupMembership": {"contactGroupResourceName": label}}
        )
    return other, label, baseline


def test_file_and_inline_dedup(api, server, monkeypatch, tmp_path):
    other, label, baseline = prepare(api, server, monkeypatch)
    groups = deepcopy(server.groups)
    path = tmp_path / "contacts.txt"
    path.write_text("\ufeff# targets\nc123\nc456\n")
    assert (
        cli.main(
            [
                "remove-label",
                "--contact",
                "c123",
                "--contact-file",
                str(path),
                "--label",
                "T*",
                "--label",
                "test",
                "--apply",
            ]
        )
        == 0
    )
    assert label not in memberships(server.person) | memberships(other)
    assert server.writes == baseline + 2
    assert server.groups == groups


@pytest.mark.parametrize(
    "answers,removed", [(["2", "y"], True), (["q"], False), (["all", "n", "q"], False)]
)
def test_subset_and_cancel(api, server, monkeypatch, answers, removed):
    other, label, baseline = prepare(api, server, monkeypatch, answers)
    assert (
        cli.main(["remove-label", "--contact", "c123", "--contact", "c456", "--label", "Test"]) == 0
    )
    assert label in memberships(server.person)
    assert (label not in memberships(other)) == removed
    assert server.writes == baseline + int(removed)


def test_search_preview(api, server, monkeypatch, capsys):
    other, label, baseline = prepare(api, server, monkeypatch)
    assert cli.main(["remove-label", "--name", "Example", "--label", "test"]) == 0
    assert server.writes == baseline
    assert label in memberships(other)
    assert "case differs" in capsys.readouterr().out


@pytest.mark.parametrize(
    "failure,code,continues",
    [
        ("contact", 1, True),
        ("content", 3, True),
        ("shared", 1, False),
        ("uncertain", 3, False),
        ("interrupt", 130, False),
    ],
)
def test_saving_failure_policy(api, server, monkeypatch, failure, code, continues, capsys):
    from contacts_cli import bulk_labels
    from contacts_cli.errors import (
        ContactFailure,
        ContactVerificationFailure,
        SyncError,
        WriteUnverified,
    )

    other, label, baseline = prepare(api, server, monkeypatch)
    errors = {
        "contact": ContactFailure("missing contact"),
        "content": ContactVerificationFailure("content differs"),
        "shared": SyncError("shared label missing"),
        "uncertain": WriteUnverified("write unknown"),
        "interrupt": KeyboardInterrupt(),
    }
    real = bulk_labels.edit_membership
    calls = []

    def remove(api, person, group, **kwargs):
        calls.append(person["resourceName"])
        if len(calls) == 1:
            raise errors[failure]
        return real(api, person, group, **kwargs)

    monkeypatch.setattr(bulk_labels, "edit_membership", remove)
    assert (
        cli.main(
            ["remove-label", "--contact", "c123", "--contact", "c456", "--label", "Test", "--apply"]
        )
        == code
    )
    assert (label not in memberships(other)) == continues
    output = capsys.readouterr().out
    assert ("1 not attempted" in output) is (not continues)
    assert "0 not attempted" not in output


def test_partial_contact_success_and_last_group_refusal(api, server, monkeypatch, capsys):
    from .test_label_edit import group

    other, label, baseline = prepare(api, server, monkeypatch)
    extra = group(server, "Second")
    # Explicit fixture contract: removing last membership is refused, while earlier
    # successful removals are durable. The second contact retains its system group.
    server.person["memberships"] = [
        {"contactGroupMembership": {"contactGroupResourceName": g}} for g in (label, extra)
    ]
    assert (
        cli.main(
            [
                "remove-label",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--label",
                "Test",
                "--label",
                "Second",
                "--apply",
            ]
        )
        == 1
    )
    assert memberships(server.person) == {extra}
    assert label not in memberships(other)
    output = capsys.readouterr().out
    assert "Contacts needing attention: 1 failed." in output
    assert "Labels verified on this contact: Test" in output
    assert "Label not removed: Second" in output


def test_catalog_once_and_pattern_not_reexpanded(api, server, monkeypatch):
    from contacts_cli import bulk_labels

    from .test_label_edit import group

    other, label, _ = prepare(api, server, monkeypatch)
    real = bulk_labels.edit_membership
    created = []

    def remove(api, person, resource, **kwargs):
        if not created:
            new = group(server, "TestLater")
            created.append(new)
            for p in (server.person, other):
                p["memberships"].append(
                    {"contactGroupMembership": {"contactGroupResourceName": new}}
                )
        return real(api, person, resource, **kwargs)

    monkeypatch.setattr(bulk_labels, "edit_membership", remove)
    assert (
        cli.main(
            [
                "remove-label",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--label",
                "Test*",
                "--apply",
            ]
        )
        == 0
    )
    assert created[0] in memberships(server.person) & memberships(other)
    assert (
        sum(method == "GET" and path == "/v1/contactGroups" for method, path, _, _ in server.calls)
        == 1
    )


@pytest.mark.parametrize(
    "args",
    [[], ["--exact"], ["--contact-file", "missing.txt"], ["--contact", "c123", "--name", "Jane"]],
)
def test_validation_before_access(monkeypatch, args):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("account access"))
    assert cli.main(["remove-label", "--label", "Test", *args]) == 1


def test_missing_and_noop_contacts(api, server, monkeypatch, capsys):
    other, label, baseline = prepare(api, server, monkeypatch)
    other["memberships"] = []
    assert (
        cli.main(
            [
                "remove-label",
                "--contact",
                "missing@example.com",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--label",
                "Test",
                "--apply",
            ]
        )
        == 0
    )
    assert server.writes == baseline + 1
    assert "Left 1 contact unchanged." in capsys.readouterr().out


def test_already_removed_since_preview(api, server, monkeypatch, capsys):
    from contacts_cli import bulk_labels

    other, label, baseline = prepare(api, server, monkeypatch)
    real = bulk_labels.edit_membership

    def remove(api, person, resource, **kwargs):
        server.person["memberships"] = [
            m
            for m in server.person["memberships"]
            if m["contactGroupMembership"]["contactGroupResourceName"] != label
        ]
        return real(api, person, resource, **kwargs)

    monkeypatch.setattr(bulk_labels, "edit_membership", remove)
    assert (
        cli.main(
            ["remove-label", "--contact", "c123", "--contact", "c456", "--label", "Test", "--apply"]
        )
        == 0
    )
    assert server.writes == baseline + 1
    assert "Already removed since preview: 1." in capsys.readouterr().out


@pytest.mark.parametrize("answers", [["v", "12", "y"], ["p", "q", "12", "y"]])
def test_long_preview_views_and_hidden_selection(api, server, monkeypatch, answers, capsys):
    import os

    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **k: os.terminal_size((80, 10))
    )
    other, label, baseline = prepare(api, server, monkeypatch, answers)
    argv = ["remove-label", "--contact", "c123", "--contact", "c456"]
    for i in range(10):
        person = deepcopy(other)
        resource = f"people/c{1000 + i}"
        person["resourceName"] = resource
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        person["names"] = [{"displayName": f"Example {i}"}]
        server.created[resource] = person
        argv += ["--contact", resource]
    assert cli.main([*argv, "--label", "Test"]) == 0
    assert label not in memberships(server.created["people/c1009"])
    assert label in memberships(server.person) & memberships(other)
    assert server.writes == baseline + 1
    assert "12. Test" in capsys.readouterr().out


@pytest.mark.parametrize("answers,status", [(None, 1), (["s"], 0), (["q"], 0)])
def test_ambiguous_identifier_apply_never_guesses(api, server, monkeypatch, answers, status):
    other, label, baseline = prepare(api, server, monkeypatch, answers)
    other["names"] = deepcopy(server.person["names"])
    assert (
        cli.main(["remove-label", "--contact", "Jane Example", "--label", "Test", "--apply"])
        == status
    )
    assert server.writes == baseline


def test_two_labels_selection_keeps_contact_boundaries(api, server, monkeypatch):
    from .test_label_edit import group

    other, label, baseline = prepare(api, server, monkeypatch)
    extra = group(server, "Second")
    server.person["memberships"].append(
        {"contactGroupMembership": {"contactGroupResourceName": extra}}
    )
    baseline = server.writes
    for stream in (cli.sys.stdin, cli.sys.stdout, cli.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    replies = iter(["1,3", "y"])

    def answer():
        assert server.writes == baseline
        return next(replies)

    monkeypatch.setattr("builtins.input", answer)
    assert (
        cli.main(
            [
                "remove-label",
                "--contact",
                "c123",
                "--contact",
                "c456",
                "--label",
                "Test",
                "--label",
                "Second",
            ]
        )
        == 0
    )
    assert extra in memberships(server.person)
    assert label not in memberships(server.person) | memberships(other)
    assert server.writes == baseline + 2


@pytest.mark.parametrize("kind", ["identity", "content", "read", "interrupted_write"])
def test_removal_writer_real_verification(api, server, monkeypatch, kind):
    from contacts_cli.errors import (
        ContactFailure,
        ContactVerificationFailure,
        SyncError,
        WriteUnverified,
    )
    from contacts_cli.label_edit import LABEL_FIELDS, edit_membership

    _, label, baseline = prepare(api, server, monkeypatch)
    person = api.get_contact("people/c123", LABEL_FIELDS)
    real_read, real_write = api.get_contact, api.write
    reads = 0

    def read(*args, **kwargs):
        nonlocal reads
        reads += 1
        result = real_read(*args, **kwargs)
        if kind == "identity" and reads == 1:
            result["metadata"]["sources"][0]["id"] = "changed"
        if reads == 2:
            if kind == "content":
                result["memberships"] = person["memberships"]
            elif kind == "read":
                raise SyncError("failed readback")
        return result

    monkeypatch.setattr(api, "get_contact", read)
    expected = {
        "identity": ContactFailure,
        "content": ContactVerificationFailure,
        "read": WriteUnverified,
        "interrupted_write": KeyboardInterrupt,
    }[kind]
    if kind == "interrupted_write":

        def write(*args, **kwargs):
            real_write(*args, **kwargs)
            raise KeyboardInterrupt()

        monkeypatch.setattr(api, "write", write)
    with pytest.raises(expected):
        edit_membership(api, person, label, remove=True)
    assert server.writes == baseline + (kind != "identity")


def test_preview_read_failure_prevents_all_writes(api, server, monkeypatch):
    from contacts_cli.errors import SyncError

    prepare(api, server, monkeypatch)
    baseline = server.writes
    real = api.get_contact

    def read(resource, *args, **kwargs):
        if resource == "people/c456":
            raise SyncError("connection failed")
        return real(resource, *args, **kwargs)

    monkeypatch.setattr(api, "get_contact", read)
    assert (
        cli.main(
            ["remove-label", "--contact", "c123", "--contact", "c456", "--label", "Test", "--apply"]
        )
        == 1
    )
    assert server.writes == baseline

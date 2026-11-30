"""Search targeting shares listing semantics without changing mutation approval."""

import pytest

from contacts_cli import cli

from .test_contact_resolution import setup

COMMANDS = [
    "add-email",
    "list-email",
    "list-phone",
    "list-label",
    "format-phone",
    "add-label",
    "remove-label",
    "remove-email",
    "remove-phone",
    "remove-custom-field",
    "add-custom-field",
]


def arguments(command, options):
    return [
        command,
        *options,
        *(["--add", "new@example.com"] if command == "add-email" else []),
        *(["--field", "Status", "Active"] if command == "add-custom-field" else []),
        *(["--key", "Status"] if command == "remove-custom-field" else []),
        *(["--label", "New"] if command in {"add-label", "remove-label"} else []),
        *(["--duplicates"] if command in {"remove-email", "remove-phone"} else []),
    ]


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    "options",
    [
        ["--name", "Jane", "--contact", "c123"],
        ["--company", "Acme", "--contact-file", "missing.txt"],
        ["--exact"],
        ["--name", " "],
        ["--phone", "abc"],
        ["--search", "Jane", "--email", "jane@example.com"],
    ],
)
def test_invalid_pre_auth(command, options, monkeypatch):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("auth"))
    assert cli.main(arguments(command, options)) == 1


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    "options,expected",
    [
        (["--name", "Jane"], ["people/c123"]),
        (["--name", "Jane", "--exact"], []),
        (["--email", "JANE@example.com"], ["people/c123"]),
        (["--phone", "5550142"], ["people/c123", "people/c456"]),
        (["--company", "Acme"], ["people/c123", "people/c456"]),
        (["--company", "Acme", "--exact"], ["people/c123"]),
        (["--name", "Jane", "--company", "wrong"], []),
        (["--search", "c123"], ["people/c123"]),
        (["--filter-label", "Test"], ["people/c123"]),
        (["--filter-label", "Missing"], []),
    ],
)
def test_targets_and_preview_no_writes(command, options, expected, api, server, monkeypatch):
    other, group, baseline = setup(api, server, monkeypatch)
    server.person["organizations"] = [{"name": "Acme"}]
    other["organizations"] = [{"name": "Acme Labs"}]
    server.person["memberships"] = [{"contactGroupMembership": {"contactGroupResourceName": group}}]
    other["memberships"] = []
    reads = []
    real = api.get_contact

    def read(resource, *args):
        reads.append(resource)
        return real(resource, *args)

    monkeypatch.setattr(api, "get_contact", read)
    assert cli.main(arguments(command, options)) == 0
    # An ID search reads once for filtering and again for the command's full preview.
    assert list(dict.fromkeys(reads)) == expected
    assert server.writes == baseline


def test_listing_label_alias(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch)
    assert cli.main(["list-contact", "--filter-label", "Test"]) == 0
    assert "Matching contacts:" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["add-label", "format-phone"])
@pytest.mark.parametrize(
    "apply,answers,changed",
    [
        (False, None, []),
        (False, ["q"], []),
        (False, ["2", "y"], [1]),
        (False, ["all", "y"], [0, 1]),
        (True, None, [0, 1]),
    ],
)
def test_search_mutation_selection(command, apply, answers, changed, api, server, monkeypatch):
    from copy import deepcopy

    from contacts_cli.label_edit import memberships

    other, label, baseline = setup(api, server, monkeypatch, answers)
    server.person["phoneNumbers"] = [{"value": "+12025550142"}]
    other["phoneNumbers"] = [{"value": "+442079460018"}]
    before = deepcopy([server.person, other])
    argv = [command, "--name", "Example"]
    if command == "add-label":
        argv += ["--label", "Test"]
    if apply:
        argv += ["--apply"]
    assert cli.main(argv) == 0
    actual = [server.person, server.created["people/c456"]]
    for i, person in enumerate(actual):
        if command == "add-label":
            assert (label in memberships(person)) == (i in changed)
        else:
            assert (person["phoneNumbers"] != before[i]["phoneNumbers"]) == (i in changed)
    assert server.writes == baseline + len(changed)


def test_filter_label_and_added_label_are_distinct(api, server, monkeypatch):
    from contacts_cli.label_edit import memberships

    from .test_label_edit import group

    other, source, baseline = setup(api, server, monkeypatch)
    target = group(server, "Target")
    baseline = server.writes
    server.person["memberships"] = [
        {"contactGroupMembership": {"contactGroupResourceName": source}}
    ]
    other["memberships"] = []
    assert cli.main(["add-label", "--filter-label", "Test", "--label", "Target", "--apply"]) == 0
    assert source in memberships(server.person) and target in memberships(server.person)
    assert target not in memberships(other)
    assert server.writes == baseline + 1


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("answers,status", [(None, 1), (["q"], 0), (["1"], 0)])
def test_filter_case_choice_never_creates(
    command, answers, status, api, server, monkeypatch, capsys
):
    _, _, baseline = setup(api, server, monkeypatch, answers)
    # Empty membership results ensure choosing spelling cannot trigger a mutation prompt.
    server.person["memberships"] = []
    server.created["people/c456"]["memberships"] = []
    assert cli.main(arguments(command, ["--filter-label", "test"])) == status
    assert server.writes == baseline
    output = capsys.readouterr()
    if status:
        assert "--filter-label" in output.err
    assert "Create new" not in output.out


@pytest.mark.parametrize("command", COMMANDS)
def test_read_failure_stops_before_operation(command, api, server, monkeypatch, capsys):
    from contacts_cli.errors import SyncError

    _, _, baseline = setup(api, server, monkeypatch)

    def fail(*a, **k):
        raise SyncError("Read failed")

    monkeypatch.setattr("contacts_cli.contact_search.read_match_contacts", fail)
    assert cli.main(arguments(command, ["--name", "Jane"])) == 1
    assert server.writes == baseline
    assert "Matching contacts:" not in capsys.readouterr().out


def test_paged_filter_scan_and_id_fast_path(api, server, monkeypatch):
    from copy import deepcopy

    _, label, baseline = setup(api, server, monkeypatch)
    later = deepcopy(server.person)
    later["resourceName"] = "people/c789"
    later["metadata"]["sources"][0]["id"] = "789"
    later["names"] = [{"displayName": "Later Person"}]
    later["memberships"] = [{"contactGroupMembership": {"contactGroupResourceName": label}}]
    server.created["people/c789"] = later
    server.person["memberships"] = []
    server.created["people/c456"]["memberships"] = []
    assert cli.main(["list-email", "--filter-label", "Test", "--name", "Later"]) == 0
    reads = [q for _, p, q, _ in server.calls if p.endswith("/connections")]
    assert len(reads) == 2
    assert all("memberships" in q["personFields"][0] for q in reads)
    server.calls.clear()
    assert cli.main(["list-email", "--search", "c789"]) == 0
    assert not any(p.endswith("/connections") for _, p, _, _ in server.calls)
    assert server.writes == baseline


@pytest.mark.parametrize("command", COMMANDS)
def test_help_filters(command, capsys):
    with pytest.raises(SystemExit):
        cli.main([command, "--help"])
    text = capsys.readouterr().out
    for option in [
        "--search",
        "--name",
        "--email",
        "--phone",
        "--company",
        "--filter-label",
        "--exact",
    ]:
        assert option in text

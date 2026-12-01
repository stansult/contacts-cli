"""Whole-contact deletion: consent, guarded requests, absence and batch outcomes."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.errors import (
    ContactFailure,
    ContactVerificationFailure,
    SyncError,
    WriteUnverified,
)

from .test_contact_resolution import setup
from .test_fixture_contract import fetch


def test_delete_fixture_contract(server):
    original = deepcopy(server.person)
    resource = original["resourceName"]
    other = deepcopy(original)
    other["resourceName"] = "people/c456"
    server.created["people/c456"] = other
    path = (
        "/v1/people:batchGet?resourceNames="
        + resource
        + "&personFields=metadata&sources=READ_SOURCE_TYPE_CONTACT"
    )
    assert fetch(server, "/v1/" + resource + ":deleteContact", "DELETE") == (200, {})
    assert fetch(server, path)[1]["responses"][0]["status"]["code"] == 5
    assert server.person == original and server.created["people/c456"] == other
    assert server.writes == 1
    assert fetch(server, "/v1/" + resource + ":deleteContact", "DELETE")[0] == 404
    assert server.writes == 1
    _, connections = fetch(
        server,
        "/v1/people/me/connections?personFields=metadata,names,organizations,emailAddresses,phoneNumbers&sources=READ_SOURCE_TYPE_CONTACT&pageSize=1000",
    )
    assert [p["resourceName"] for p in connections["connections"]] == ["people/c456"]


def test_delete_fixture_profile_and_rejection(server):
    resource = server.person["resourceName"]
    server.reject_write = True
    assert fetch(server, "/v1/" + resource + ":deleteContact", "DELETE")[0] == 400
    assert not server.deleted and server.writes == 0
    server.reject_write = False
    profile = {
        "resourceName": resource,
        "metadata": {"sources": [{"type": "PROFILE", "id": "p123"}]},
    }
    server.delete_profiles[resource] = profile
    assert fetch(server, "/v1/" + resource + ":deleteContact", "DELETE") == (200, {})
    _, result = fetch(
        server,
        "/v1/people:batchGet?resourceNames="
        + resource
        + "&personFields=metadata&sources=READ_SOURCE_TYPE_CONTACT",
    )
    assert result["responses"][0]["person"] == profile


@pytest.mark.parametrize("alias", ["remove-contact", "remove-contacts"])
def test_apply_file_deduplicates(api, server, monkeypatch, tmp_path, capsys, alias):
    _, _, baseline = setup(api, server, monkeypatch)
    path = tmp_path / "targets.txt"
    path.write_text("# synthetic\nc123\nc456\n")
    assert cli.main([alias, "--contact", "c123", "--contact-file", str(path), "--apply"]) == 0
    assert server.deleted == {"people/c123", "people/c456"}
    assert server.writes == baseline + 2
    out = capsys.readouterr().out
    assert "Removed and verified 2 contacts." in out
    assert "https://contacts.google.com/trash" in out
    calls = [(method, path) for method, path, _, _ in server.calls]
    deletes = [i for i, (method, _) in enumerate(calls) if method == "DELETE"]
    assert len(deletes) == 2
    assert all(
        calls[i - 1][1] == "/v1/people:batchGet" and calls[i + 1][1] == "/v1/people:batchGet"
        for i in deletes
    )


@pytest.mark.parametrize(
    "answers,expected",
    [
        (["1", "y"], {"people/c123"}),
        (["all", "q"], set()),
        (["q"], set()),
        (["all", "n", "2", "y"], {"people/c456"}),
    ],
)
def test_selection(api, server, monkeypatch, answers, expected):
    _, _, baseline = setup(api, server, monkeypatch, answers)
    assert cli.main(["remove-contact", "--contact", "c123", "--contact", "c456"]) == 0
    assert server.deleted == expected and server.writes == baseline + len(expected)


@pytest.mark.parametrize("answers", [None, ["n"], ["q"]])
def test_single_preview_or_decline(api, server, monkeypatch, answers):
    _, _, baseline = setup(api, server, monkeypatch, answers)
    assert cli.main(["remove-contact", "--contact", "c123"]) == 0
    assert not server.deleted and server.writes == baseline


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--exact"],
        ["--contact", "c123", "--name", "Example"],
        ["--contact-file", "/nonexistent/contacts.txt"],
    ],
)
def test_input_errors_before_connection(monkeypatch, args):
    monkeypatch.setattr(
        cli, "connect_with_authorization", lambda *a: pytest.fail("must validate before auth")
    )
    assert cli.main(["remove-contact", *args]) == 1


def test_search_targets(api, server, monkeypatch):
    setup(api, server, monkeypatch)
    assert cli.main(["remove-contact", "--name", "Jane", "--apply"]) == 0
    assert server.deleted == {"people/c123"}


def test_missing_target_is_noop(api, server, monkeypatch):
    setup(api, server, monkeypatch)
    assert cli.main(["remove-contact", "--contact", "c999", "--apply"]) == 0
    assert not server.deleted


@pytest.mark.parametrize("kind", ["etag", "name", "source"])
def test_stale_precheck_no_delete(api, server, kind):
    person = api.get_contact("people/c123")
    if kind == "etag":
        server.person["metadata"]["sources"][0]["etag"] = "new"
    elif kind == "name":
        server.person["names"] = [{"displayName": "Changed"}]
    else:
        server.person["metadata"]["sources"][0]["id"] = "different"
    with pytest.raises(ContactFailure, match="changed since preview"):
        api.remove_contact(person)
    assert not server.deleted and server.writes == 0


def test_already_absent_precheck_sends_no_delete(api, server):
    person = api.get_contact("people/c123")
    server.deleted.add("people/c123")
    assert api.remove_contact(person) is False
    assert server.writes == 0


@pytest.mark.parametrize("profile", [False, True])
def test_removal_verified_absent_contact(api, server, profile):
    person = api.get_contact("people/c123")
    if profile:
        server.delete_profiles["people/c123"] = {
            "resourceName": "people/c123",
            "metadata": {"sources": [{"type": "PROFILE", "id": "p123"}]},
        }
    assert api.remove_contact(person) is True
    assert server.writes == 1


@pytest.mark.parametrize(
    "result,error",
    [
        ({"resourceName": "people/c123"}, WriteUnverified),
        ({"resourceName": "people/c123", "metadata": {"sources": []}}, WriteUnverified),
        (
            {
                "resourceName": "people/c123",
                "metadata": {"sources": [{"type": "CONTACT", "id": "123"}]},
            },
            ContactVerificationFailure,
        ),
    ],
)
def test_verification_is_not_assumed(api, server, result, error):
    person = api.get_contact("people/c123")
    server.delete_profiles["people/c123"] = result
    with pytest.raises(error):
        api.remove_contact(person)
    assert server.writes == 1


@pytest.mark.parametrize(
    "kind,code,continues",
    [
        ("rejection", 1, True),
        ("content", 3, True),
        ("readback", 3, False),
        ("uncertain", 3, False),
        ("auth", 1, False),
        ("interrupt", 130, False),
    ],
)
def test_failure_policy(api, server, monkeypatch, kind, code, continues):
    setup(api, server, monkeypatch)
    real = api.remove_contact
    real_write = api.write

    def write(*a, **kw):
        result = real_write(*a, **kw)
        if kind == "readback":
            server.fail_verification = True
        return result

    monkeypatch.setattr(api, "write", write)

    def remove(person):
        if person["resourceName"] == "people/c123":
            if kind == "rejection":
                server.reject_write_resources.add("people/c123")
            elif kind == "content":
                server.delete_profiles["people/c123"] = deepcopy(server.person)
            elif kind == "uncertain":
                raise WriteUnverified("unknown")
            elif kind == "auth":
                raise SyncError("authorization")
            elif kind == "interrupt":
                api.write_started = True
                raise KeyboardInterrupt
        return real(person)

    monkeypatch.setattr(api, "remove_contact", remove)
    assert cli.main(["remove-contact", "--contact", "c123", "--contact", "c456", "--apply"]) == code
    assert ("people/c456" in server.deleted) == continues
    assert (
        sum(
            method == "DELETE" and path.endswith("c123:deleteContact")
            for method, path, _, _ in server.calls
        )
        <= 1
    )


@pytest.mark.parametrize("status", [500, 403, 404])
def test_actual_delete_errors_no_replay(api, server, monkeypatch, status):
    import json

    import httplib2

    original = server.request
    deletes = []

    def request(uri, method="GET", **kwargs):
        if method == "DELETE":
            deletes.append(uri)
            return httplib2.Response({"status": str(status)}), json.dumps(
                {"error": {"message": "synthetic"}}
            ).encode()
        return original(uri, method, **kwargs)

    monkeypatch.setattr(server, "request", request)
    person = api.get_contact("people/c123")
    error = WriteUnverified if status == 500 else ContactFailure if status == 404 else SyncError
    with pytest.raises(error):
        api.remove_contact(person)
    assert len(deletes) == 1


def test_preview_failure_never_deletes(api, server, monkeypatch):
    setup(api, server, monkeypatch)
    original = api.get_contact

    def get(resource, fields=None):
        if resource == "people/c456":
            raise SyncError("incomplete target read")
        return original(resource, fields)

    monkeypatch.setattr(api, "get_contact", get)
    assert cli.main(["remove-contact", "--contact", "c123", "--contact", "c456", "--apply"]) == 1
    assert not server.deleted


def test_ambiguous_apply_requires_resolution(api, server, monkeypatch):
    other, _, _ = setup(api, server, monkeypatch, ["2"])
    other["names"] = deepcopy(server.person["names"])
    assert cli.main(["remove-contact", "--contact", "Jane Example", "--apply"]) == 0
    assert server.deleted == {"people/c456"}


def test_help_has_recovery_and_no_visible_alias():
    help_text = cli.parser().format_help()
    assert "remove-contact" in help_text and "remove-contacts" not in help_text


def test_preview_alignment_uses_number_width():
    from contacts_cli.contact_removal import removal_row
    from contacts_cli.list_view import numbered_lines

    person = {
        "resourceName": "people/c12",
        "names": [{"displayName": "Example"}],
        "emailAddresses": [{"value": "test@example.com"}],
    }
    row = removal_row(person)
    assert numbered_lines([(1, row)])[1] == "     Email: test@example.com"
    assert numbered_lines([(12, row)])[1] == "      Email: test@example.com"


@pytest.mark.parametrize(
    "batch",
    [
        None,
        {},
        {"responses": [None]},
        {"responses": [{"requestedResourceName": "people/c123", "status": {"code": []}}]},
        {"responses": [{"requestedResourceName": "people/c999", "status": {"code": 5}}]},
        {
            "responses": [
                {
                    "requestedResourceName": "people/c123",
                    "status": {"code": 7},
                    "httpStatusCode": 404,
                }
            ]
        },
    ],
)
def test_incomplete_batch_not_absence(api, monkeypatch, batch):
    monkeypatch.setattr("contacts_cli.api.execute", lambda request: batch)
    with pytest.raises(SyncError):
        api._read_contact("people/c123", "metadata")


@pytest.mark.parametrize("mode", ["preview", "success", "failure", "uncertain"])
def test_clear_recovery_wording_in_preview_and_completion(api, server, monkeypatch, capsys, mode):
    setup(api, server, monkeypatch)
    if mode == "failure":
        server.reject_write_resources.add("people/c123")
    elif mode == "uncertain":

        def uncertain(person):
            raise WriteUnverified("Synthetic unknown deletion outcome")

        monkeypatch.setattr(api, "remove_contact", uncertain)
    code = cli.main(
        ["remove-contact", "--contact", "c123", *([] if mode == "preview" else ["--apply"])]
    )
    assert code == {"preview": 0, "success": 0, "failure": 1, "uncertain": 3}[mode]
    text = capsys.readouterr().out
    recovery = (
        "To restore deleted contacts, open https://contacts.google.com/trash and choose Recover.\n"
        "Contacts remain in Trash for 30 days unless permanently deleted sooner."
    )
    assert "Selected contacts will be moved to Google Contacts Trash." in text
    assert text.count(recovery) == (2 if mode in {"success", "uncertain"} else 1)
    for old in (
        "These whole contacts",
        "Recover in Google",
        "Recovery:",
        "no CLI restore",
        "not through this CLI",
    ):
        assert old not in text
    if mode == "uncertain":
        assert "No contact removals verified." in text
        assert "unverified removals may have succeeded" in text


@pytest.mark.parametrize("choice", ["", "n"])
def test_return_to_selection_labels_candidates(api, server, monkeypatch, capsys, choice):
    setup(api, server, monkeypatch, ["1", choice, "q"])
    # Force a compact preview using enough distinct synthetic contacts.
    args = ["remove-contact", "--contact", "c123", "--contact", "c456"]
    for number in range(500, 510):
        person = deepcopy(server.person)
        person["resourceName"] = f"people/c{number}"
        person["metadata"]["sources"][0]["id"] = str(number)
        server.created[person["resourceName"]] = person
        args.extend(["--contact", f"c{number}"])
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.count("Contacts to move to Trash: 12 contacts") == 2
    assert out.count("Selected contacts to move to Trash: 1 contact") == 1
    assert "Selected contacts to move to Trash: 12 contacts" not in out
    assert not server.deleted

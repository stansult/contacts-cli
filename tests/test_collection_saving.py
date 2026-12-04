"""Collection save flows cross real CLI, SQLite journal, and strict fake HTTP boundaries."""

import json
import os
import re
from copy import deepcopy
from pathlib import Path

import pytest

from contacts_cli import cli
from contacts_cli.discovery_store import DiscoveryStore
from contacts_cli.participants import DiscoverySettings, extract_participants
from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.test_scan_picker import terminal
from tests.transcript_capture import screen_text

discovery_api = fixture_discovery_api


@pytest.fixture
def collection(discovery_api, api, server, monkeypatch):
    discovery, http, _ = discovery_api
    api.gmail = discovery.gmail
    monkeypatch.setattr(cli, "connect", lambda _: api)
    return api, server, http


def saved_scan(http, participants, *, partial=False, gaps=False):
    store = DiscoveryStore()
    settings = DiscoverySettings(
        http.source.account, (http.source.account,), query=http.source.data["query"]
    )
    scan = store.create(settings)
    with store.session(scan, settings.account) as session:
        session.enqueue_page(
            None, {"messages": [{"id": "one"}] + ([{"id": "pending"}] if partial else [])}
        )
        message = {
            "id": "one",
            "payload": {
                "headers": [
                    {"name": "From", "value": http.source.account},
                    {"name": "To", "value": participants},
                ]
            },
        }
        entries, warnings = extract_participants(message, "one", settings)
        session.record_message(
            "one", entries, warnings + (["Synthetic omitted header"] if gaps else [])
        )
    return store, scan


def run(monkeypatch, scan, replies, *options):
    stream, answers = terminal(monkeypatch, replies)
    code = cli.main(["collect-contact", "--resume", scan, *options])
    text = screen_text(stream.getvalue())
    answers.assert_finished()
    if destination := os.environ.get("CONTACTS_CLI_SAVE_TRANSCRIPTS"):
        root = Path(destination)
        root.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^a-zA-Z0-9_.-]", "_", os.environ.get("PYTEST_CURRENT_TEST", "scenario"))
        path = root / (name + ".txt")
        with path.open("a") as output:
            output.write(text + "\n")
    return code, text


def outcomes(store, scan, http):
    with store.session(scan, http.source.account) as session:
        return session.outcomes()


def test_create_subset_journal_readback_and_repeat(collection, monkeypatch):
    api, server, http = collection
    store, scan = saved_scan(
        http, "Alice Example <alice@example.com>, Bob Example <bob@example.com>"
    )
    code, text = run(monkeypatch, scan, ["2", "s", "y"])
    assert code == 0, text
    assert server.writes == 1 and len(server.created) == 1
    person = next(iter(server.created.values()))
    assert person["emailAddresses"] == [{"value": "bob@example.com"}]
    journal = outcomes(store, scan, http)
    assert len(journal) == 1 and journal[0]["status"] == "verified"
    assert journal[0]["target"] == person["resourceName"]
    assert json.loads(journal[0]["operation"])["sources"] == [2]
    assert server.batch_reads >= 1
    code, text = run(monkeypatch, scan, ["2", "s"])
    assert code == 0 and "already contains the requested information; no changes made." in text
    assert server.writes == 1


@pytest.mark.parametrize("final", ["q", {"eof": True}])
def test_cancel_final_has_no_writes_or_journal(collection, monkeypatch, final):
    _, server, http = collection
    store, scan = saved_scan(http, "Alice Example <alice@example.com>")
    code, text = run(monkeypatch, scan, ["all", "s", final])
    assert code == 0, text
    assert server.writes == 0 and outcomes(store, scan, http) == []


def test_return_to_review_discards_save_plan(collection, monkeypatch):
    _, server, http = collection
    store, scan = saved_scan(http, "Alice Example <alice@example.com>")
    code, text = run(monkeypatch, scan, ["all", "s", "n", "q"])
    assert code == 0 and "decisions will be rebuilt" in text
    assert "n   Return to review" in text
    assert "Enter = return to review" in text
    assert "Return to selection" not in text
    assert not server.writes and not outcomes(store, scan, http)


def test_two_addresses_same_target_one_merge_preserves_data(collection, monkeypatch, tmp_path):
    _, server, http = collection
    original = deepcopy(server.person)
    store, scan = saved_scan(http, "Existing@Example.com, archive@example.com")
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"organizations": [{"name": "Shared Company"}]}))
    code, text = run(monkeypatch, scan, ["all", "s", "s", "m", "y"], "--shared-file", str(path))
    assert code == 0, text
    assert server.writes == 1 and not server.created
    assert server.person["organizations"] == [{"name": "Shared Company"}]
    for field in (
        "names",
        "emailAddresses",
        "phoneNumbers",
        "biographies",
        "userDefined",
        "memberships",
    ):
        assert server.person[field] == original[field]
    journal = outcomes(store, scan, http)
    assert len(journal) == 1 and json.loads(journal[0]["operation"])["sources"] == [1, 2]


def test_shared_phone_does_not_match_unrelated_saved_contact(collection, monkeypatch, tmp_path):
    _, server, http = collection
    _, scan = saved_scan(http, "brandnew@example.com")
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"phoneNumbers": [{"value": "+1 202-555-0100"}]}))
    code, text = run(monkeypatch, scan, ["all", "s", "s", "y"], "--shared-file", str(path))
    assert code == 0, text
    assert len(server.created) == 1
    assert "Possible merge" not in text


@pytest.mark.parametrize("partial,gaps", [(True, False), (False, True)])
def test_apply_incomplete_still_confirms(collection, monkeypatch, partial, gaps):
    _, server, http = collection
    store, scan = saved_scan(http, "new@example.com", partial=partial, gaps=gaps)
    code, text = run(monkeypatch, scan, (["r"] if partial else []) + ["all", "s", "q"], "--apply")
    assert code == (1 if gaps else 0), text
    assert "Save these contact changes?" in text
    assert server.writes == 0 and outcomes(store, scan, http) == []


def test_apply_clean_still_selects_but_skips_final(collection, monkeypatch):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    code, text = run(monkeypatch, scan, ["all", "s"], "--apply")
    assert code == 0, text
    assert "Save these contact changes?" not in text and server.writes == 1


def test_noninteractive_apply_new_contacts(collection):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    assert cli.main(["collect-contact", "--resume", scan, "--apply"]) == 0
    assert server.writes == 1


def test_noninteractive_apply_refuses_existing_matches(collection):
    _, server, http = collection
    _, scan = saved_scan(http, "existing@example.com")
    assert cli.main(["collect-contact", "--resume", scan, "--apply", "--email-label", "new"]) == 1
    assert server.writes == 0


def test_conflict_keep_saved_name_and_replace_email_label(collection, monkeypatch):
    _, server, http = collection
    old_names = deepcopy(server.person["names"])
    _, scan = saved_scan(http, "Different Person <existing@example.com>")
    code, text = run(monkeypatch, scan, ["all", "s", "m", "r", "k", "y"], "--email-label", "work")
    assert code == 0, text
    assert server.person["names"] == old_names
    assert "\n\n\n" not in text
    merge_block = text.split("Possible merge:", 1)[1].split("Choose an option", 1)[0]
    assert not re.search(r"^\[\d{2}:\d{2}:\d{2}\]", merge_block, re.M)
    assert server.person["emailAddresses"][0]["type"] == "work"
    assert server.person["emailAddresses"][0]["value"] == "Existing@Example.com"
    assert server.person["emailAddresses"][0]["displayName"] == "Delivery desk"


def test_contact_label_only_and_new_label_creation(collection, monkeypatch):
    _, server, http = collection
    store, scan = saved_scan(http, "existing@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "all", "y"], "--contact-label", "Collected")
    assert code == 0, text
    assert server.writes == 2
    assert len(server.groups) == 1 and not server.created
    assert len(server.person["memberships"]) == 2
    assert [r["status"] for r in outcomes(store, scan, http)] == ["verified", "verified"]


def test_create_rejection_is_recorded_and_other_contacts_continue(collection, monkeypatch):
    api, server, http = collection
    from contacts_cli.errors import ContactFailure

    write = api.write
    calls = []

    def reject_first(request, **kwargs):
        calls.append(request)
        if len(calls) == 1:
            raise ContactFailure("Synthetic rejected contact")
        return write(request, **kwargs)

    monkeypatch.setattr(api, "write", reject_first)
    store, scan = saved_scan(http, "a@example.com, b@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code == 1, text
    assert len(server.created) == 1
    assert sorted(r["status"] for r in outcomes(store, scan, http)) == ["failed", "verified"]


def test_unknown_create_stops_and_resume_requires_reconciliation(collection, monkeypatch):
    api, server, http = collection
    from contacts_cli.errors import WriteUnverified

    write = api.write

    def lose_response(request, **kwargs):
        write(request, **kwargs)
        raise WriteUnverified("Synthetic lost response")

    monkeypatch.setattr(api, "write", lose_response)
    store, scan = saved_scan(http, "a@example.com, b@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code == 3, text
    assert len(server.created) == 1
    assert "Proposal #1 (a@example.com): unverified" in text
    assert "Save failures: 1 unverified; 1 not attempted." in text
    assert "0 created" not in text and "0 updated" not in text
    journal = outcomes(store, scan, http)
    assert journal[0]["status"] == "unverified" and journal[0]["target"] is None
    monkeypatch.setattr(api, "write", write)
    code, text = run(monkeypatch, scan, ["1", "s", "q"])
    assert code == 0 and "needs reconciliation" in text
    assert len(server.created) == 1
    code, text = run(monkeypatch, scan, ["1", "s", "r"])
    assert code == 0 and "already contains the requested information; no changes made." in text
    assert len(server.created) == 1
    assert outcomes(store, scan, http)[0]["status"] == "reconciled"


def test_known_create_target_recorded_before_verification_interrupt(collection, monkeypatch):
    api, server, http = collection
    read = api.get_contact

    def interrupt_new(resource, fields):
        if resource in server.created:
            raise KeyboardInterrupt
        return read(resource, fields)

    monkeypatch.setattr(api, "get_contact", interrupt_new)
    store, scan = saved_scan(http, "a@example.com, b@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code == 130, text
    journal = outcomes(store, scan, http)
    assert len(journal) == 1 and journal[0]["status"] == "unverified"
    assert journal[0]["target"] in server.created and len(server.created) == 1


@pytest.mark.parametrize("failure_point", ["intent", "returned", "verified"])
def test_journal_failure_stops_saving(collection, monkeypatch, failure_point):
    _, server, http = collection
    from contacts_cli.discovery_store import DiscoverySession
    from contacts_cli.errors import SyncError

    record = DiscoverySession.record_outcome
    calls = []

    def fail(session, operation, status, target=None):
        calls.append((status, target))
        if (
            failure_point == "intent"
            and len(calls) == 1
            or failure_point == "returned"
            and len(calls) == 2
            or failure_point == "verified"
            and status == "verified"
        ):
            raise SyncError("Synthetic disk failure")
        return record(session, operation, status, target)

    monkeypatch.setattr(DiscoverySession, "record_outcome", fail)
    store, scan = saved_scan(http, "a@example.com, b@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code != 0, text
    assert len(server.created) == (0 if failure_point == "intent" else 1)
    journal = outcomes(store, scan, http)
    assert not journal or journal[0]["status"] in {"pending", "unverified"}


def test_save_fixture_contract_create_get_and_targeted_patch(collection):
    api, server, _ = collection
    from contacts_cli.contact_create import create_contact
    from contacts_cli.contact_merge import MergePlan, apply_merge
    from contacts_cli.duplicate import READ_FIELDS, copy_body

    seen = []
    create_contact(
        api, {"emailAddresses": [{"value": "fixture@example.com"}]}, on_created=seen.append
    )
    assert len(seen) == 1
    original = api.get_contact(seen[0], READ_FIELDS)
    assert original["emailAddresses"] == [{"value": "fixture@example.com"}]
    expected = copy_body(original, api.people._rootDesc["schemas"])
    expected["organizations"] = [{"name": "Fixture Company"}]
    assert apply_merge(api, MergePlan(original, expected))
    saved = api.get_contact(seen[0], READ_FIELDS)
    assert saved["organizations"] == expected["organizations"]
    assert saved["emailAddresses"] == original["emailAddresses"]
    assert server.writes == 2


def clone_contact(server, resource, email, name="Other Person"):
    person = deepcopy(server.person)
    person["resourceName"] = resource
    person["metadata"]["sources"][0]["id"] = resource.removeprefix("people/c")
    person["names"] = [{"displayName": name}]
    person["emailAddresses"] = [{"value": email}]
    for entries in person.values():
        if isinstance(entries, list):
            for entry in entries:
                entry.pop("metadata", None)
    server.created[resource] = person
    return person


def test_ambiguous_email_requires_explicit_target(collection, monkeypatch, tmp_path):
    _, server, http = collection
    second = clone_contact(server, "people/c789", "existing@example.com")
    original = deepcopy(server.person)
    _, scan = saved_scan(http, "existing@example.com")
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"organizations": [{"name": "Chosen Company"}]}))
    code, text = run(
        monkeypatch, scan, ["all", "s", "s", "m", "2", "m", "y"], "--shared-file", str(path)
    )
    assert code == 0, text
    assert "Merge targets" in text and server.person == original
    assert "Choose a saved contact to review" in text
    assert "\n\n\n" not in text
    assert second["organizations"] == [{"name": "Chosen Company"}]
    assert server.writes == 1


def test_name_only_match_can_create_separately(collection, monkeypatch):
    _, server, http = collection
    server.person["names"] = [
        {"givenName": "Jane", "familyName": "Example", "displayName": "Jane Example"}
    ]
    original = deepcopy(server.person)
    _, scan = saved_scan(http, "Jane Example <different@example.com>")
    code, text = run(monkeypatch, scan, ["all", "s", "c", "y"])
    assert code == 0, text
    assert server.person == original and len(server.created) == 1
    assert "\n\n\n" not in text


def test_grouped_independent_additions_reuse_import_review(collection, monkeypatch, tmp_path):
    _, server, http = collection
    other = clone_contact(server, "people/c789", "other@example.com")
    _, scan = saved_scan(http, "existing@example.com, other@example.com")
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"organizations": [{"name": "Shared Company"}]}))
    code, text = run(monkeypatch, scan, ["all", "s", "s", "m", "y"], "--shared-file", str(path))
    assert code == 0, text
    assert "Available merges without conflicts" in text
    assert server.person["organizations"] == other["organizations"] == [{"name": "Shared Company"}]
    assert server.writes == 2


def test_shared_subset_only_reaches_assigned_contact(collection, monkeypatch, tmp_path):
    _, server, http = collection
    _, scan = saved_scan(http, "a@example.com, b@example.com")
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"organizations": [{"name": "Scoped Company"}]}))
    code, text = run(
        monkeypatch, scan, ["all", "s", "1", "2", "s", "y"], "--shared-file", str(path)
    )
    assert code == 0, text
    by_email = {p["emailAddresses"][0]["value"]: p for p in server.created.values()}
    assert "organizations" not in by_email["a@example.com"]
    assert by_email["b@example.com"]["organizations"] == [{"name": "Scoped Company"}]


def test_contradictory_shared_values_same_target_require_review(collection, monkeypatch, tmp_path):
    _, server, http = collection
    _, scan = saved_scan(http, "existing@example.com, archive@example.com")
    path = tmp_path / "shared.json"
    path.write_text(
        json.dumps(
            {
                "organizations": [
                    {"name": "Company", "title": "First"},
                    {"name": "Company", "title": "Second"},
                ]
            }
        )
    )
    code, text = run(
        monkeypatch,
        scan,
        ["all", "s", "1", "1", "2", "2", "s", "m", "r", "y"],
        "--shared-file",
        str(path),
    )
    assert code == 0, text
    assert "First" in text and "Second" in text
    assert server.person["organizations"] == [{"name": "Company", "title": "Second"}]
    assert server.writes == 1


def test_stale_target_preflight_blocks_writes_and_label_creation(collection, monkeypatch, tmp_path):
    api, server, http = collection
    from contacts_cli import collection_save

    original = collection_save.confirm

    def change_after_consent(*args, **kwargs):
        choice = original(*args, **kwargs)
        server.person["biographies"] = [{"value": "Changed elsewhere"}]
        return choice

    monkeypatch.setattr(collection_save, "confirm", change_after_consent)
    store, scan = saved_scan(http, "existing@example.com")
    code, text = run(
        monkeypatch, scan, ["all", "s", "all", "y"], "--contact-label", "Must not create"
    )
    assert code == 1 and "changed since preview" in text
    assert server.writes == 0 and not server.groups and not outcomes(store, scan, http)


def test_partial_save_then_resume_does_not_duplicate_created_contact(collection, monkeypatch):
    _, server, http = collection
    store, scan = saved_scan(http, "a@example.com", partial=True)
    code, text = run(monkeypatch, scan, ["r", "all", "s", "y"])
    assert code == 0, text
    with store.session(scan, http.source.account) as session:
        message = {
            "id": "pending",
            "payload": {
                "headers": [
                    {"name": "From", "value": http.source.account},
                    {"name": "To", "value": "b@example.com"},
                ]
            },
        }
        observations, warnings = extract_participants(message, "pending", session.settings)
        session.record_message("pending", observations, warnings)
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code == 0, text
    assert len(server.created) == 2 and server.writes == 2
    assert "Already complete: 1 proposed contact." in text
    assert "1 proposed contacts" not in text


def test_grouped_email_conflicts_and_cancel_leave_all_unchanged(collection, monkeypatch):
    _, server, http = collection
    clone_contact(server, "people/c789", "other@example.com")
    server.created["people/c789"]["emailAddresses"][0]["type"] = "old"
    original = deepcopy((server.person, server.created))
    _, scan = saved_scan(http, "existing@example.com, other@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "r", "q"], "--email-label", "new")
    assert code == 0, text
    assert "Available email label changes" in text
    assert server.writes == 0 and (server.person, server.created) == original


def test_pending_intent_without_write_requires_manual_absence_confirmation(collection, monkeypatch):
    _, server, http = collection
    from contacts_cli.collection_outcomes import operation_key

    store, scan = saved_scan(http, "new@example.com")
    key = operation_key("create", [1], {})
    with store.session(scan, http.source.account) as session:
        session.record_outcome(key, "pending")
    code, text = run(monkeypatch, scan, ["all", "s", "n", "y"], "--apply")
    assert code == 0, text
    assert "Save these contact changes?" in text  # Uncertainty prevents apply bypass for this run.
    journal = outcomes(store, scan, http)
    assert sorted(r["status"] for r in journal) == ["failed", "verified"]
    assert server.writes == 1


def test_lost_label_response_reconciles_by_exact_name_digest(collection, monkeypatch):
    api, server, http = collection
    from contacts_cli.errors import WriteUnverified

    write = api.write

    def lose_label(request, **kwargs):
        result = write(request, **kwargs)
        if kwargs.get("operation") == "label creation":
            raise WriteUnverified("Lost label response")
        return result

    monkeypatch.setattr(api, "write", lose_label)
    store, scan = saved_scan(http, "new@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"], "--contact-label", "Collected")
    assert code == 3, text
    assert len(server.groups) == 1 and not server.created
    assert "Contact label 'Collected': unverified" in text
    assert "Inspect this saved result" in text
    assert "Inspect this contact" not in text
    monkeypatch.setattr(api, "write", write)
    code, text = run(monkeypatch, scan, ["all", "s", "r", "y"], "--contact-label", "Collected")
    assert code == 0, text
    assert len(server.groups) == 1 and len(server.created) == 1
    assert "Existing contact label: Collected" in text
    assert sorted(r["status"] for r in outcomes(store, scan, http)) == ["reconciled", "verified"]


def test_verification_mismatch_is_not_success_and_other_contacts_continue(collection, monkeypatch):
    _, server, http = collection
    server.drop_copy_field = "names"
    store, scan = saved_scan(http, "Alice Example <a@example.com>, b@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code == 3, text
    assert len(server.created) == 2
    assert sorted(r["status"] for r in outcomes(store, scan, http)) == ["unverified", "verified"]
    assert "1 contact created" in text


def test_changed_name_after_verified_save_keeps_known_target(collection, monkeypatch):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    code, text = run(monkeypatch, scan, ["all", "s", "y"])
    assert code == 0, text
    target = next(iter(server.created.values()))
    target["emailAddresses"] = [{"value": "changed@example.com"}]
    code, text = run(monkeypatch, scan, ["all", "s", "m", "y"])
    assert code == 0, text
    assert len(server.created) == 1
    assert {e["value"] for e in target["emailAddresses"]} == {
        "changed@example.com",
        "new@example.com",
    }


def test_noninteractive_shared_file_applies_defaults(collection, tmp_path):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    path = tmp_path / "shared.json"
    path.write_text(json.dumps({"organizations": [{"name": "Shared Company"}]}))
    assert (
        cli.main(["collect-contact", "--resume", scan, "--apply", "--shared-file", str(path)]) == 0
    )
    assert next(iter(server.created.values()))["organizations"] == [{"name": "Shared Company"}]


def test_saved_scan_fixture_has_explicit_complete_partial_and_gap_states(collection):
    _, _, http = collection
    for partial, gaps in [(False, False), (True, False), (False, True)]:
        store, scan = saved_scan(
            http, "one@example.com, two@example.com", partial=partial, gaps=gaps
        )
        with store.session(scan, http.source.account) as session:
            row = session.snapshot()
            assert row["complete"] == (not partial)
            assert row["clean"] == (not partial and not gaps)
            assert row["gaps"] == int(gaps)
            assert [c["email"] for c in session.candidates()] == [
                "one@example.com",
                "two@example.com",
            ]


@pytest.mark.parametrize("columns,lines", [(38, 12), (90, 24), (140, 65)])
def test_long_save_preview_full_view_cancels_without_writes(
    collection, monkeypatch, columns, lines
):
    _, server, http = collection
    store, scan = saved_scan(
        http, ", ".join(f"Person {i:02} <person{i}@example.com>" for i in range(12))
    )
    stream, answers = terminal(monkeypatch, ["all", "s", "v", "q"])
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(lines))
    assert cli.main(["collect-contact", "--resume", scan]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert all(f"person{i}@example.com" in text for i in range(12))
    assert "   1. Person 00\n      Email: person0@example.com" in text
    assert server.writes == 0 and not outcomes(store, scan, http)
    from tests.transcript_capture import save_capture

    save_capture(
        os.environ.get("CONTACTS_CLI_SAVE_TRANSCRIPTS"),
        f"long-save-{columns}-{lines}",
        stream.getvalue(),
        {"geometry": [columns, lines], "answers": answers.used, "writes": server.writes, "exit": 0},
    )


def test_unresolved_names_block_noninteractive_apply(collection):
    _, server, http = collection
    _, scan = saved_scan(http, "First Name <a@example.com>, Other Name <a@example.com>")
    assert cli.main(["collect-contact", "--resume", scan, "--apply"]) == 1
    assert server.writes == 0


def test_noninteractive_repeat_is_noop(collection):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    args = ["collect-contact", "--resume", scan, "--apply"]
    assert cli.main(args) == 0
    assert cli.main(args) == 0
    assert server.writes == 1


def test_missing_journal_target_does_not_recreate(collection, monkeypatch):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    assert run(monkeypatch, scan, ["all", "s", "y"])[0] == 0
    server.created.clear()
    code, text = run(monkeypatch, scan, ["all", "s"])
    assert code == 1 and server.writes == 1
    assert not server.created


def test_label_size_preflight_prevents_any_mutation(collection, monkeypatch, tmp_path):
    _, server, http = collection
    _, scan = saved_scan(http, "new@example.com")
    path = tmp_path / "large.json"
    path.write_text(
        json.dumps({"userDefined": [{"key": str(i), "value": "value"} for i in range(499)]})
    )
    code, text = run(
        monkeypatch,
        scan,
        ["all", "s", "s"],
        "--shared-file",
        str(path),
        "--contact-label",
        "Too much",
    )
    assert code == 1 and "size guard" in text
    assert server.writes == 0 and not server.groups


def test_scan_deletion_explains_save_evidence_and_cancel_preserves_it(collection, monkeypatch):
    _, server, http = collection
    store, scan = saved_scan(http, "new@example.com")
    assert run(monkeypatch, scan, ["all", "s", "y"])[0] == 0
    prior = outcomes(store, scan, http)
    stream, answers = terminal(monkeypatch, ["q"])
    assert cli.main(["collect-contact", "--delete-scan", scan]) == 0
    answers.assert_finished()
    text = screen_text(stream.getvalue())
    assert "save/recovery evidence" in text
    assert "Google data is not affected" in text
    assert outcomes(store, scan, http) == prior and server.writes == 1


@pytest.mark.parametrize("count", [1, 2])
def test_all_complete_has_one_summary(collection, monkeypatch, count):
    _, server, http = collection
    addresses = "existing@example.com"
    if count == 2:
        clone_contact(server, "people/c789", "other@example.com")
        addresses += ", other@example.com"
    _, scan = saved_scan(http, addresses)
    code, text = run(monkeypatch, scan, ["all", "s"])
    assert code == 0 and server.writes == 0
    expected = (
        "The proposed contact already contains"
        if count == 1
        else "All 2 proposed contacts already contain"
    )
    assert expected + " the requested information; no changes made." in text
    assert text.count("no changes made.") == 1
    assert "Already complete:" not in text
    assert "No contact changes needed" not in text


@pytest.mark.parametrize("choices", [["all", "s", "q"], ["all", "s", "b", "q"]])
def test_continue_name_review_and_final_cancel_never_write(collection, monkeypatch, choices):
    _, server, http = collection
    store, scan = saved_scan(
        http, "First Person <new@example.com>, Second Person <new@example.com>"
    )
    code, text = run(monkeypatch, scan, choices)
    assert code == 0 and server.writes == 0 and outcomes(store, scan, http) == []
    assert "Name for proposed contact #1" in text
    assert "Resolve names for proposed contacts before continuing." not in text
    assert ("Save these contact changes?" in text) == ("b" in choices)


@pytest.mark.parametrize("model_mode", ["interactive", "shortcut", "replace-file"])
def test_company_only_with_model_saves_without_changing_source(
    collection, monkeypatch, tmp_path, model_mode
):
    _, server, http = collection
    server.person["organizations"] = [
        {"name": "Example Company", "location": "West office", "title": "Manager"}
    ]
    server.person["phoneNumbers"] = [{"value": "+12025550199"}]
    before = deepcopy(server.person)
    store, scan = saved_scan(
        http, "Alice Example <alice@example.com>, Bob Example <bob@example.com>"
    )
    choices = ["all", "c", "all", "1", "o", "Example Company"]
    options = []
    if model_mode == "shortcut":
        options = ["--shared-from", "c123"]
        choices += ["s"]
    else:
        if model_mode == "replace-file":
            path = tmp_path / "shared.json"
            path.write_text(json.dumps({"organizations": [{"name": "Old Company"}]}))
            options = ["--shared-file", str(path)]
        choices += ["m", "c123"]
    choices += ["all", "", "", "s", "y"]
    code, text = run(monkeypatch, scan, choices, *options)
    assert code == 0, text
    assert server.person == before
    assert server.writes == 1 and len(server.created) == 1
    person = next(iter(server.created.values()))
    assert not person.get("names")
    assert person["organizations"] == [{"name": "Example Company", "location": "West office"}]
    assert not person.get("phoneNumbers")
    assert {e["value"] for e in person["emailAddresses"]} == {
        "alice@example.com",
        "bob@example.com",
    }
    assert outcomes(store, scan, http)[0]["status"] == "verified"
    if model_mode == "replace-file":
        assert "replaces the previous shared source" in text


def test_company_only_cancel_confirmation_does_not_write(collection, monkeypatch):
    _, server, http = collection
    store, scan = saved_scan(http, "Alice Example <alice@example.com>")
    code, text = run(monkeypatch, scan, ["all", "1", "o", "Company", "s", "q"])
    assert code == 0, text
    assert server.writes == 0 and not outcomes(store, scan, http)
    assert "Company" in text

"""Generic custom-field JSON follows pair identity and per-occurrence removal."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.duplicate import copy_body
from contacts_cli.errors import ContactFailure, SyncError
from contacts_cli.field_edit import apply_edit, verify_edit
from tests.test_contact_resolution import setup
from tests.test_field_edit import edit_file
from tests.test_fixture_contract import fetch

PAIR = {"key": "Status", "value": "Active"}
VARIANT = {"key": "status", "value": "active"}


def test_custom_mixed_fixture_contract(server):
    before = deepcopy(server.person)
    body = {
        "metadata": {"sources": [{"etag": "wrong"}]},
        "userDefined": [PAIR, PAIR, VARIANT],
        "urls": [{"value": "https://example.com"}],
    }
    path = "/v1/people/c123:updateContact?updatePersonFields=userDefined,urls"
    assert fetch(server, path, "PATCH", body)[0] == 400
    assert server.person == before
    body["metadata"]["sources"][0]["etag"] = before["metadata"]["sources"][0]["etag"]
    assert fetch(server, path, "PATCH", body)[0] == 200
    assert server.person["userDefined"] == [PAIR, PAIR, VARIANT]
    assert server.person["emailAddresses"] == before["emailAddresses"]
    body["metadata"]["sources"][0]["etag"] = server.person["metadata"]["sources"][0]["etag"]
    body["userDefined"] = []
    assert fetch(server, path, "PATCH", body)[0] == 200
    assert server.person["userDefined"] == []


def test_add_pairs_created_and_mixed_mask_rerun(api, server, monkeypatch, tmp_path):
    other, _, baseline = setup(api, server, monkeypatch)
    old = {"key": "Created", "value": "Existing user value"}
    new = {"key": "Created", "value": "Another user value"}
    for person in (server.person, other):
        person["userDefined"] = [deepcopy(PAIR), deepcopy(PAIR), old]
    edits = {
        "userDefined": [PAIR, VARIANT, {"key": "Status", "value": "Inactive"}, new, new],
        "urls": [{"value": "https://example.com/new"}],
    }
    path = edit_file(tmp_path, edits)
    args = ["add-field", "--contact", "c123", "--contact", "c456", "--file", path, "--apply"]
    assert cli.main(args) == 0
    for person in (server.person, other):
        assert person["userDefined"] == [PAIR, PAIR, old, VARIANT, edits["userDefined"][2], new]
    patches = [c for c in server.calls if c[0] == "PATCH"]
    assert len(patches) == 2
    assert all(
        set(c[2]["updatePersonFields"][0].split(",")) == {"urls", "userDefined"} for c in patches
    )
    assert cli.main(args) == 0
    assert server.writes == baseline + 2


@pytest.mark.parametrize(
    "selector,indices",
    [
        ({"key": "STATUS"}, [0, 1, 2]),
        ({"value": "ACTIVE"}, [0, 1, 3]),
        ({"key": "Status", "value": "Active"}, [0, 1]),
        ({"key": "Stat*"}, []),
    ],
)
def test_removal_selectors(api, server, monkeypatch, tmp_path, selector, indices):
    setup(api, server, monkeypatch)
    values = [
        PAIR,
        VARIANT,
        {"key": "Status", "value": "Inactive"},
        {"key": "Other", "value": "Active"},
    ]
    server.person["userDefined"] = deepcopy(values)
    path = edit_file(tmp_path, {"userDefined": [selector, selector]})
    assert cli.main(["remove-field", "--contact", "c123", "--file", path, "--apply"]) == 0
    assert server.person["userDefined"] == [v for i, v in enumerate(values) if i not in indices]


def test_remove_one_duplicate_and_case_context(api, server, monkeypatch, tmp_path, capsys):
    setup(api, server, monkeypatch, ["2", "y"])
    server.person["userDefined"] = [deepcopy(PAIR), deepcopy(PAIR), deepcopy(VARIANT)]
    path = edit_file(tmp_path, {"userDefined": [PAIR]})
    assert cli.main(["remove-field", "--contact", "c123", "--file", path]) == 0
    assert server.person["userDefined"] == [PAIR, VARIANT]
    out = capsys.readouterr().out
    assert "case differs" in out
    assert "Proposed field removals: 3 proposed edits" in out


def test_partial_clear_preserves_other_fields(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch, ["1", "y"])
    server.person["userDefined"] = [PAIR, VARIANT]
    before = deepcopy(server.person)
    assert cli.main(["remove-field", "--contact", "c123", "--clear", "userDefined"]) == 0
    assert server.person["userDefined"] == [VARIANT]
    for field in before.keys() - {"userDefined", "metadata", "etag"}:
        assert server.person[field] == before[field]
    assert "case differs" not in capsys.readouterr().out


@pytest.mark.parametrize("answers", [["q"], ["all", "q"], ["all", "n", "q"]])
def test_custom_add_cancel(api, server, monkeypatch, tmp_path, answers):
    other, _, baseline = setup(api, server, monkeypatch, answers)
    before = deepcopy((server.person, other))
    path = edit_file(tmp_path, {"userDefined": [PAIR]})
    assert cli.main(["add-field", "--contact", "c123", "--contact", "c456", "--file", path]) == 0
    assert (server.person, other) == before
    assert server.writes == baseline


def test_case_similar_add_context_not_selectable(api, server, monkeypatch, tmp_path, capsys):
    setup(api, server, monkeypatch, ["n"])
    server.person["userDefined"] = [VARIANT]
    path = edit_file(tmp_path, {"userDefined": [PAIR]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    out = capsys.readouterr().out
    assert "Similar saved custom fields (case differs; kept)" in out
    assert "  - status" in out
    assert "2. status" not in out
    assert server.person["userDefined"] == [VARIANT]


@pytest.mark.parametrize(
    "entry",
    [
        {},
        {"key": "Status"},
        {"value": "Active"},
        {"key": "", "value": "a"},
        {"key": "a", "value": " "},
        {"key": 1, "value": "a"},
        {"key": "a", "value": "b", "type": "work"},
        {"key": "a", "value": "b", "metadata": {"primary": True}},
    ],
)
def test_invalid_custom_add_before_auth(monkeypatch, tmp_path, entry):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    path = edit_file(tmp_path, {"userDefined": [entry]})
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 1


@pytest.mark.parametrize(
    "entry", [{}, {"key": " "}, {"value": None}, {"key": "x", "metadata": {"primary": True}}]
)
def test_invalid_custom_remove_before_auth(monkeypatch, tmp_path, entry):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    path = edit_file(tmp_path, {"userDefined": [entry]})
    assert cli.main(["remove-field", "--contact", "c123", "--file", path]) == 1


def test_clear_and_selectors_same_field_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorized"))
    path = edit_file(tmp_path, {"userDefined": [{"key": "Status"}]})
    assert (
        cli.main(["remove-field", "--contact", "c123", "--file", path, "--clear", "userDefined"])
        == 1
    )


@pytest.mark.parametrize("corruption", ["missing", "extra", "case", "unrelated"])
def test_custom_verification_rejects_corruption(api, server, corruption):
    original = deepcopy(server.person)
    schemas = api.people._rootDesc["schemas"]
    before = copy_body(original, schemas)
    expected = deepcopy(before)
    expected["userDefined"] = [PAIR, PAIR]
    saved = deepcopy(original)
    saved["userDefined"] = deepcopy(expected["userDefined"])
    if corruption == "missing":
        saved["userDefined"].pop()
    elif corruption == "extra":
        saved["userDefined"].append(VARIANT)
    elif corruption == "case":
        saved["userDefined"][0] = VARIANT
    else:
        saved["emailAddresses"] = []
    with pytest.raises(SyncError):
        verify_edit(original, before, expected, saved, schemas)


def test_custom_stale_preview_refuses_write(api, server):
    original = api.get_contact("people/c123")
    schemas = api.people._rootDesc["schemas"]
    before = copy_body(original, schemas)
    expected = {**before, "userDefined": [PAIR]}
    server.person["userDefined"] = [VARIANT]
    with pytest.raises(ContactFailure, match="changed since preview"):
        apply_edit(api, original, before, expected)
    assert server.writes == 0


def test_mixed_conflict_cancel_discards_custom_addition(api, server, monkeypatch, tmp_path):
    setup(api, server, monkeypatch, ["all", "r", "q"])
    server.person["urls"] = [{"value": "https://example.com", "type": "old"}]
    before = deepcopy(server.person)
    path = edit_file(
        tmp_path, {"userDefined": [PAIR], "urls": [{"value": "https://example.com", "type": "new"}]}
    )
    assert cli.main(["add-field", "--contact", "c123", "--file", path]) == 0
    assert server.person == before


def test_overlapping_selectors_exact_match_takes_precedence(
    api, server, monkeypatch, tmp_path, capsys
):
    setup(api, server, monkeypatch, ["n"])
    server.person["userDefined"] = [PAIR]
    path = edit_file(tmp_path, {"userDefined": [{"key": "STATUS"}, PAIR]})
    assert cli.main(["remove-field", "--contact", "c123", "--file", path]) == 0
    out = capsys.readouterr().out
    assert "Proposed field removals: 1 proposed edit" in out
    assert "case differs" not in out


def test_import_created_rule_is_unchanged():
    from contacts_cli.merge_conflicts import merge_values

    old = {"userDefined": [{"key": "Created", "value": "Old"}]}
    details = []
    after, _, _ = merge_values(
        old, {"userDefined": [{"key": "Created", "value": "New"}]}, details=details
    )
    assert after == old
    assert len(details) == 1


def test_generic_custom_pair_rules_match_specialized_helpers():
    from contacts_cli.custom_fields import addition_changes, removal_matches
    from contacts_cli.field_edit import selector_matches
    from contacts_cli.field_values import merge_values

    saved = [PAIR, PAIR, VARIANT]
    incoming = [PAIR, {"key": "Status", "value": "Inactive"}]
    additions, _ = addition_changes(saved, [(e["key"], e["value"]) for e in incoming])
    after, _, _ = merge_values({"userDefined": saved}, {"userDefined": incoming})
    assert after["userDefined"] == saved + additions
    exact, similar = removal_matches(saved, "Status", "Active")
    assert [e for e in saved if selector_matches("userDefined", PAIR, e)] == exact + similar

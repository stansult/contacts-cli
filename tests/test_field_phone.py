"""Generic phone JSON preserves formatting, extensions, and stored occurrences."""

from copy import deepcopy

import pytest

from contacts_cli.field_values import merge_values

PHONE = {"value": "(202) 555-0142 ext. 42", "canonicalForm": "+12025550142", "type": "work"}


def test_phone_alias_noop_preserves_duplicates():
    before = {"phoneNumbers": [deepcopy(PHONE), deepcopy(PHONE)]}
    details = []
    after, changes, _ = merge_values(
        before, {"phoneNumbers": [{"value": "12025550142 x42"}]}, details=details
    )
    assert after == before and not changes and not details


def test_phone_replace_preserves_format_canonical_and_primary():
    saved = {**PHONE, "metadata": {"sourcePrimary": True}}
    after, _, _ = merge_values(
        {"phoneNumbers": [saved]},
        {"phoneNumbers": [{"value": "+12025550142 x42", "type": "home"}]},
        resolver=lambda c: "r",
    )
    assert after["phoneNumbers"] == [{**saved, "type": "home"}]


@pytest.mark.parametrize("value", ["+12025550142", "+12025550142 ext. 43", "5550142 ext. 42"])
def test_distinct_extension_or_countryless_number_adds(value):
    before = {"phoneNumbers": [deepcopy(PHONE)]}
    after, _, _ = merge_values(before, {"phoneNumbers": [{"value": value}]})
    assert after["phoneNumbers"] == [PHONE, {"value": value}]


def test_ambiguous_phone_replace_one_occurrence():
    before = {"phoneNumbers": [deepcopy(PHONE), {**PHONE, "type": "home"}]}
    details = []
    after, _, _ = merge_values(
        before,
        {"phoneNumbers": [{"value": "+12025550142 x42", "type": "new"}]},
        resolver=lambda c: ("r", 1),
        details=details,
    )
    assert len(details[0].saved) == 2
    assert after["phoneNumbers"] == [PHONE, {**PHONE, "type": "new"}]


@pytest.mark.parametrize("action", ["k", "b"])
def test_keep_and_both(action):
    incoming = {"value": "+12025550142 x42", "type": "home"}
    after, _, _ = merge_values(
        {"phoneNumbers": [PHONE, PHONE]}, {"phoneNumbers": [incoming]}, resolver=lambda c: action
    )
    assert after["phoneNumbers"] == [PHONE, PHONE] + ([incoming] if action == "b" else [])


def test_fill_missing_label_preserves_format():
    saved = {k: v for k, v in PHONE.items() if k != "type"}
    after, _, _ = merge_values(
        {"phoneNumbers": [saved]}, {"phoneNumbers": [{"value": "+12025550142 x42", "type": "home"}]}
    )
    assert after["phoneNumbers"] == [{**saved, "type": "home"}]


def test_ambiguous_canonical_alias_fails_closed():
    from contacts_cli.errors import SyncError

    saved = [PHONE, {**PHONE, "canonicalForm": "+442025550142"}]
    with pytest.raises(SyncError, match="different saved canonical"):
        merge_values({"phoneNumbers": saved}, {"phoneNumbers": [{"value": PHONE["value"]}]})


@pytest.mark.parametrize(
    "selector,expected",
    [
        ({"value": "+12025550142 x42"}, True),
        ({"value": "+12025550142"}, False),
        ({"value": "2025550142 x42"}, True),
        ({"value": "5550142 x42"}, False),
        ({"value": "+12025550142 x43"}, False),
        ({"type": "WORK"}, False),
        ({"value": "+12025550142 x42", "type": "home"}, False),
    ],
)
def test_phone_selectors(selector, expected):
    from contacts_cli.field_edit import selector_matches

    assert selector_matches("phoneNumbers", selector, PHONE) is expected


@pytest.mark.parametrize(
    "remove,entry",
    [
        (False, {"type": "work"}),
        (False, {"value": "bad"}),
        (False, {"value": "+12025550142", "canonicalForm": "+12025550142"}),
        (False, {"value": "+12025550142", "metadata": {"primary": True}}),
        (True, {"value": "+1202555*"}),
        (True, {"value": ""}),
        (True, {"type": ""}),
    ],
)
def test_invalid_input_before_auth(remove, entry, monkeypatch, tmp_path):
    from contacts_cli import cli
    from tests.test_field_edit import edit_file

    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: pytest.fail("authorized"))
    path = edit_file(tmp_path, {"phoneNumbers": [entry]})
    assert (
        cli.main(["remove-field" if remove else "add-field", "--contact", "c123", "--file", path])
        == 1
    )


def test_mixed_phone_update_alias_dedup_and_rerun(api, server, monkeypatch, tmp_path):
    from contacts_cli import cli
    from tests.test_contact_resolution import setup
    from tests.test_field_edit import edit_file

    setup(api, server, monkeypatch)
    server.person["phoneNumbers"] = [deepcopy(PHONE)]
    emails = deepcopy(server.person["emailAddresses"])
    path = edit_file(
        tmp_path,
        {
            "phoneNumbers": [
                {"value": "+12025550142 x42"},
                {"value": "+12025550142 x43"},
                {"value": "12025550142 ext. 43"},
            ],
            "userDefined": [{"key": "Status", "value": "Active"}],
        },
    )
    args = ["add-field", "--contact", "c123", "--file", path, "--apply"]
    before = server.writes
    assert cli.main(args) == 0
    assert server.writes == before + 1
    assert server.person["phoneNumbers"][0]["value"] == PHONE["value"]
    assert len(server.person["phoneNumbers"]) == 2
    assert server.person["emailAddresses"] == emails
    # The fixture echoes writable fields; Google regenerates this output-only alias.
    patches = [c for c in server.calls if c[0] == "PATCH"]
    assert "phoneNumbers" in patches[-1][2]["updatePersonFields"][0]
    assert "canonicalForm" not in server.person["phoneNumbers"][0]
    server.person["phoneNumbers"][0]["canonicalForm"] = PHONE["canonicalForm"]
    assert cli.main(args) == 0 and server.writes == before + 1


@pytest.mark.parametrize("clear", [False, True])
def test_partial_remove_stored_occurrences(api, server, monkeypatch, tmp_path, clear):
    from contacts_cli import cli
    from tests.test_contact_resolution import setup
    from tests.test_field_edit import edit_file

    setup(api, server, monkeypatch, ["2", "y"])
    server.person["phoneNumbers"] = [
        deepcopy(PHONE),
        deepcopy(PHONE),
        {"value": "+12025550142 x43"},
    ]
    args = ["remove-field", "--contact", "c123"]
    args += (
        ["--clear", "phoneNumbers"]
        if clear
        else [
            "--file",
            edit_file(
                tmp_path, {"phoneNumbers": [{"value": "+12025550142 x42"}, {"type": "work"}]}
            ),
        ]
    )
    assert cli.main(args) == 0
    assert len(server.person["phoneNumbers"]) == 2
    assert server.person["phoneNumbers"][0]["value"] == PHONE["value"]
    assert server.person["phoneNumbers"][1]["value"] == "+12025550142 x43"


@pytest.mark.parametrize("fault", ["extension", "label", "duplicate", "unrelated", "primary"])
def test_verification_rejects_phone_corruption(api, server, fault):
    from contacts_cli.errors import SyncError
    from contacts_cli.field_edit import edit_body, verify_edit

    original = deepcopy(server.person)
    original["phoneNumbers"] = [{**PHONE, "metadata": {"sourcePrimary": True}}]
    schemas = api.people._rootDesc["schemas"]
    before = edit_body(original, schemas)
    expected = deepcopy(before)
    expected["phoneNumbers"][0]["type"] = "home"
    saved = deepcopy(original)
    saved["phoneNumbers"][0]["type"] = "home"
    if fault == "extension":
        saved["phoneNumbers"][0]["value"] = "(202) 555-0142 ext. 43"
    elif fault == "label":
        saved["phoneNumbers"][0]["type"] = "wrong"
    elif fault == "duplicate":
        saved["phoneNumbers"].append(deepcopy(saved["phoneNumbers"][0]))
    elif fault == "unrelated":
        saved["emailAddresses"] = []
    else:
        saved["phoneNumbers"][0]["metadata"] = {}
    with pytest.raises(SyncError):
        verify_edit(original, before, expected, saved, schemas)


def test_group_independence_uses_canonical_aliases_and_extensions():
    from contacts_cli.field_change_groups import independent_edit
    from contacts_cli.field_edit import FieldChange

    a = FieldChange(1, "phoneNumbers", {"value": PHONE["value"], "type": "home"})
    b = FieldChange(1, "phoneNumbers", {"value": "+12025550142 x42", "type": "other"})
    c = FieldChange(1, "phoneNumbers", {"value": "+12025550142 x43", "type": "home"})
    body = {"phoneNumbers": [PHONE]}
    assert not independent_edit(a, [a, b], body)
    assert independent_edit(a, [a, c], body)

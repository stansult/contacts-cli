import pytest

from contacts_cli.errors import SyncError
from contacts_cli.participants import DiscoverySettings, extract_participants, sending_identity
from contacts_cli.sender_criteria import extract_search_criteria

from .participant_fixture import load_discovery_fixture


def settings(**kwargs):
    data = load_discovery_fixture()
    return DiscoverySettings(
        account=data["account"],
        own_addresses=tuple(data["own_addresses"]),
        query=kwargs.pop("query", data["query"]),
        **kwargs,
    )


def message(*headers):
    return {"id": "m1", "payload": {"headers": [{"name": k, "value": v} for k, v in headers]}}


def test_independent_header_extraction_and_names():
    result, warnings = extract_participants(
        message(
            ("From", "Owner <owner@example.com>"),
            ("To", '"Doe, Jane" <Jane@example.com>, Jane@example.com'),
            ("Cc", "Other Name <jane@example.com>, ALIAS@example.com"),
        ),
        "m1",
        settings(),
    )
    assert warnings == []
    assert result == [
        {"email": "Jane@example.com", "names": ["Doe, Jane", "Other Name"], "headers": ["To", "Cc"]}
    ]


@pytest.mark.parametrize(
    "value",
    [
        "bad",
        "good@example.com, broken",
        "a@example.com\nBcc: b@example.com",
        "\x1b[31mx@example.com",
    ],
)
def test_bad_field_is_not_partially_salvaged(value):
    result, warnings = extract_participants(
        message(("From", "owner@example.com"), ("To", value), ("Cc", "safe@example.com")),
        "m1",
        settings(),
    )
    assert [x["email"] for x in result] == ["safe@example.com"]
    assert len(warnings) == 1 and warnings[0].startswith("To:")


def test_repeated_field_skips_whole_field():
    result, warnings = extract_participants(
        message(("From", "a@example.com"), ("To", "b@example.com"), ("To", "c@example.com")),
        "m1",
        settings(),
    )
    assert len(result) == 1 and warnings[0].startswith("To:")


def test_missing_from_is_a_gap_but_missing_cc_and_empty_group_are_not():
    result, warnings = extract_participants(
        message(("To", "undisclosed-recipients:;")), "m1", settings()
    )
    assert result == [] and len(warnings) == 1 and warnings[0].startswith("From:")


def test_names_encoded_folded_blank_and_email_equivalent():
    result, warnings = extract_participants(
        message(
            ("From", "=?utf-8?b?Sm9zw6k=?= <jose@example.com>"),
            (
                "To",
                'Jane\r\n Doe <jane@example.com>, "JANE@EXAMPLE.COM" <jane@example.com>, noname@example.com',
            ),
        ),
        "m1",
        settings(),
    )
    assert warnings == []
    assert [x["names"] for x in result] == [["José"], ["Jane Doe"], []]


def test_identity_preserves_dots_and_tags_and_filters_per_address():
    result, warnings = extract_participants(
        message(
            ("From", "blocked@example.com"),
            ("Cc", "a.b@example.com, ab@example.com, ab+tag@example.com, junk@noise.example"),
        ),
        "m1",
        settings(exclusions=("blocked@example.com", "*@noise.example")),
    )
    assert [x["email"] for x in result] == [
        "a.b@example.com",
        "ab@example.com",
        "ab+tag@example.com",
    ]
    assert warnings == []


def test_positive_cc_criteria_match_any_header_but_do_not_change_existing_extractor():
    query = "cc:example.com OR subject:delivery -from:outside.example"
    assert not extract_search_criteria(query)
    config = settings(query=query, exclude_other=True)
    result, _ = extract_participants(
        message(("From", "a@sub.example.com"), ("Cc", "other@outside.example")), "m1", config
    )
    assert [x["email"] for x in result] == ["a@sub.example.com"]


@pytest.mark.parametrize(
    "query",
    [
        "subject:hello",
        "from:example.com cc:Jane",
        "from:(example.com",
        "-from:example.com",
        "cc:(example.com NOT other.example)",
    ],
)
def test_ambiguous_exclusion_criteria_fail(query):
    with pytest.raises(SyncError, match="exclude-other"):
        settings(query=query, exclude_other=True)


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"id": "other", "payload": {"headers": []}},
        {"id": "m1"},
        {"id": "m1", "payload": {"headers": [None]}},
    ],
)
def test_incomplete_wire_metadata_stays_pending(response):
    with pytest.raises(SyncError):
        extract_participants(response, "m1", settings())


def test_effective_settings_roundtrip_and_identity_validation():
    config = settings(exclusions=("*@Noise.example", "*@noise.example"))
    assert config.exclusions == ("*@noise.example",)
    assert DiscoverySettings.from_dict(config.to_dict()) == config
    with pytest.raises(SyncError):
        DiscoverySettings(
            account="different@example.com", own_addresses=("owner@example.com",), query="hi"
        )


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"sendAs": []},
        {"sendAs": [{"sendAsEmail": "a@example.com"}]},
        {
            "sendAs": [
                {"sendAsEmail": "a@example.com", "isPrimary": True},
                {"sendAsEmail": "b@example.com", "isPrimary": True},
            ]
        },
    ],
)
def test_sending_identity_requires_one_primary(response):
    with pytest.raises(SyncError):
        sending_identity(response)


def test_strict_participant_criteria_accept_uppercase_operators():
    config = settings(query="from:example.com OR CC:outside.example", exclude_other=True)
    assert config.accepts("x@outside.example")
    assert not config.accepts("x@unrelated.example")

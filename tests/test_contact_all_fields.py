"""Full contact inspection is opt-in, read-only, and preserves stored occurrences."""

from copy import deepcopy

import pytest

from contacts_cli import cli
from contacts_cli.duplicate import READ_FIELDS
from contacts_cli.errors import SyncError
from tests.test_contact_resolution import setup


def details(person, label):
    person.update(
        {
            "urls": [{"value": "https://example.com/profile", "type": "work"}],
            "userDefined": [{"key": "Status", "value": "Active"}] * 2,
            "biographies": [{"value": "First line\nSecond line", "contentType": "TEXT_PLAIN"}],
            "birthdays": [{"date": {"month": 2, "day": 3}}],
            "events": [{"date": {"year": 2020, "month": 4, "day": 5}, "type": "anniversary"}],
            "addresses": [{"city": "Example City", "countryCode": "US"}],
            "organizations": [{"name": "Example Co", "title": "Tester"}],
            "nicknames": [{"value": "Example nickname"}],
            "relations": [{"person": "Another Example", "type": "friend"}],
            "memberships": [{"contactGroupMembership": {"contactGroupResourceName": label}}],
            "photos": [{"url": "https://example.com/private-photo", "default": False}],
        }
    )
    person["phoneNumbers"][0]["canonicalForm"] = "+12025550142"


def test_full_listing_preserves_details_and_reads_only_matches(api, server, monkeypatch, capsys):
    _, label, baseline = setup(api, server, monkeypatch)
    details(server.person, label)
    before = deepcopy(server.person)
    assert cli.main(["list-contact", "--search", "Jane", "--all-fields"]) == 0
    captured = capsys.readouterr()
    out = captured.out
    assert "Read details for 1 contact." in captured.out + captured.err
    for text in [
        "Website: https://example.com/profile — work",
        "Birthday: February 3",
        "Example City",
        "Nickname: Example nickname",
        "Label: Test",
        "Notes: First line",
        "Second line",
        "Another Example",
        "Photo: saved",
        "Title: Tester",
    ]:
        assert text in out
    assert out.count("Custom field: Status: Active") == 2
    for hidden in [
        "canonicalForm",
        "Canonical form",
        "private-photo",
        "sourcePrimary",
        "Etag:",
        "Plain text",
    ]:
        assert hidden not in out
    gets = [
        c for c in server.calls if c[0] == "GET" and c[2].get("resourceNames") == ["people/c123"]
    ]
    assert any(c[2].get("personFields") == [READ_FIELDS] for c in gets)
    assert not any(c[2].get("resourceNames") == ["people/c456"] for c in server.calls)
    assert server.writes == baseline and server.person == before


def test_compact_listing_does_not_fetch_full_details(api, server, monkeypatch, capsys):
    _, label, baseline = setup(api, server, monkeypatch)
    details(server.person, label)
    server.calls.clear()
    assert cli.main(["list-contact", "--search", "Jane"]) == 0
    text = capsys.readouterr().out
    assert "Email:" in text and "Phone:" in text
    assert "Custom field:" not in text and "Website:" not in text
    assert not any(c[2].get("personFields") == [READ_FIELDS] for c in server.calls)
    assert not any("/contactGroups" in c[1] for c in server.calls)
    assert server.writes == baseline


def test_no_matches_avoids_detail_and_label_reads(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch)
    server.calls.clear()
    assert cli.main(["list-contact", "--search", "Doesnotexist", "--all-fields"]) == 0
    assert "Matching contacts: 0 contacts" in capsys.readouterr().out
    assert not any("/contactGroups" in c[1] for c in server.calls)
    assert not any(c[2].get("personFields") == [READ_FIELDS] for c in server.calls)


@pytest.mark.parametrize("failure", ["contact", "labels"])
def test_read_error_is_not_empty_success(api, server, monkeypatch, capsys, failure):
    _, label, baseline = setup(api, server, monkeypatch)
    details(server.person, label)

    def fail(*a, **kw):
        raise SyncError("Synthetic read failure")

    target = "read_resolved_contact" if failure == "contact" else "contact_groups"
    monkeypatch.setattr("contacts_cli.contact_listing." + target, fail)
    assert cli.main(["list-contact", "--search", "Jane", "--all-fields"]) == 1
    out = capsys.readouterr().out
    assert "incomplete" in out.lower()
    assert "Matching contacts: 0" not in out
    assert server.writes == baseline


def test_id_full_listing_no_scan(api, server, monkeypatch, capsys):
    _, label, baseline = setup(api, server, monkeypatch)
    details(server.person, label)
    monkeypatch.setattr(
        "contacts_cli.contact_search.read_match_contacts", lambda *a, **k: pytest.fail("scan")
    )
    assert cli.main(["list-contacts", "--search", "c123", "--all-fields"]) == 0
    assert "Custom field:" in capsys.readouterr().out
    assert server.writes == baseline


def test_later_failure_keeps_earlier_results(api, server, monkeypatch, capsys):
    from contacts_cli import contact_listing

    other, label, baseline = setup(api, server, monkeypatch)
    details(server.person, label)
    details(other, label)
    original = contact_listing.read_resolved_contact

    def read(api, resource, fields):
        if resource == "people/c456":
            raise SyncError("Second contact failed")
        return original(api, resource, fields)

    monkeypatch.setattr(contact_listing, "read_resolved_contact", read)
    assert cli.main(["list-contact", "--email", "Jane@example.com", "--all-fields"]) == 0
    capsys.readouterr()
    other["emailAddresses"] = deepcopy(server.person["emailAddresses"])
    assert cli.main(["list-contact", "--email", "Jane@example.com", "--all-fields"]) == 1
    out = capsys.readouterr().out
    assert "Contacts read (incomplete): 1 contact" in out
    assert "Custom field: Status: Active" in out
    assert "Listed 1 of 2" in out
    assert server.writes == baseline


def test_labels_read_once_and_empty_fields_omitted(api, server, monkeypatch, capsys):
    other, label, baseline = setup(api, server, monkeypatch)
    for person in (server.person, other):
        person["emailAddresses"] = [{"value": "shared@example.com"}]
        person["memberships"] = [{"contactGroupMembership": {"contactGroupResourceName": label}}]
    server.calls.clear()
    assert cli.main(["list-contact", "--email", "shared@example.com", "--all-fields"]) == 0
    out = capsys.readouterr().out
    assert out.count("Label: Test") == 2
    assert "Website:" not in out and "Empty entry" not in out
    assert len([c for c in server.calls if c[0] == "GET" and c[1] == "/v1/contactGroups"]) == 1
    assert server.writes == baseline


def test_full_read_fixture_projection_preserves_occurrences(server):
    from urllib.parse import urlencode

    from tests.test_fixture_contract import fetch

    pair = {"key": "Duplicate", "value": "Same"}
    server.person["userDefined"] = [pair, pair]
    server.person["urls"] = [{"value": "https://example.com"}]
    query = {
        "resourceNames": "people/c123",
        "personFields": READ_FIELDS,
        "sources": "READ_SOURCE_TYPE_CONTACT",
    }
    status, result = fetch(server, "/v1/people:batchGet?" + urlencode(query))
    assert status == 200
    person = result["responses"][0]["person"]
    assert person["userDefined"] == [pair, pair]
    assert person["urls"] == server.person["urls"]
    query["personFields"] = "names"
    _, result = fetch(server, "/v1/people:batchGet?" + urlencode(query))
    assert "userDefined" not in result["responses"][0]["person"]


@pytest.mark.parametrize(
    "field,entry",
    [
        ("calendarUrls", {"url": "https://example.com/calendar", "type": "work"}),
        ("clientData", {"key": "Client", "value": "Value"}),
        ("externalIds", {"value": "External value", "type": "account"}),
        ("fileAses", {"value": "Filed as example"}),
        ("genders", {"value": "unspecified"}),
        ("imClients", {"username": "example", "protocol": "other"}),
        ("interests", {"value": "Reading"}),
        ("locales", {"value": "en-US"}),
        ("locations", {"value": "Example location"}),
        ("miscKeywords", {"value": "Example keyword", "type": "other"}),
        ("occupations", {"value": "Tester"}),
        ("sipAddresses", {"value": "sip:example@example.com"}),
        ("skills", {"value": "Testing"}),
    ],
)
def test_additional_supported_fields_render(field, entry, api, server):
    from contacts_cli.contact_listing import full_contact_row

    before = deepcopy(server.person)
    before[field] = [entry]
    output = full_contact_row(before, api.people._rootDesc["schemas"], [])
    assert next(iter(entry.values())) in output


def test_missing_contact_is_incomplete(api, server, monkeypatch, capsys):
    setup(api, server, monkeypatch)
    monkeypatch.setattr("contacts_cli.contact_listing.read_resolved_contact", lambda *a: None)
    assert cli.main(["list-contact", "--search", "Jane", "--all-fields"]) == 1
    assert "Listed 0 of 1 matching contact; listing incomplete." in capsys.readouterr().out


def test_freeform_address_is_not_hidden_as_generated_metadata(api, server):
    from contacts_cli.contact_listing import full_contact_row

    person = deepcopy(server.person)
    person["addresses"] = [{"formattedValue": "Building A\nExample City", "type": "work"}]
    before = deepcopy(person)
    text = full_contact_row(person, api.people._rootDesc["schemas"], [])
    assert "Address: Building A" in text
    assert "Example City" in text and "work" in text
    assert "Empty entry" not in text
    assert person == before


@pytest.mark.parametrize("reverse", [False, True])
def test_name_components_order_and_redundant_full_name(api, reverse):
    from contacts_cli.contact_listing import full_contact_row

    pairs = [
        ("familyName", "Example"),
        ("unstructuredName", "Jane Middle Example"),
        ("middleName", "Middle"),
        ("givenName", "Jane"),
        ("honorificSuffix", "Jr."),
    ]
    person = {"resourceName": "people/c123", "names": [dict(reversed(pairs) if reverse else pairs)]}
    before = deepcopy(person)
    text = full_contact_row(person, api.people._rootDesc["schemas"], [])
    assert (
        "Name: First name: Jane; Middle name: Middle; Last name: Example; Honorific suffix: Jr."
        in text
    )
    assert "Full name:" not in text
    assert person == before


def test_distinct_full_name_is_kept(api):
    from contacts_cli.contact_listing import full_contact_row

    person = {
        "resourceName": "people/c123",
        "names": [
            {"unstructuredName": "Jane Example"},
            {"unstructuredName": "Different Saved Name"},
        ],
    }
    text = full_contact_row(person, api.people._rootDesc["schemas"], [])
    assert "Full name: Different Saved Name" in text
    assert "Full name: Jane Example" not in text

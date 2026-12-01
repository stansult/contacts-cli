"""Long contact views keep field entries and their context together."""

import json
from copy import deepcopy

import pytest
from googleapiclient.discovery_cache import get_static_doc

from contacts_cli.contact_listing import full_contact_row
from contacts_cli.list_view import list_pages

SCHEMAS = json.loads(get_static_doc("people", "v1"))["schemas"]


def person(**fields):
    return {
        "resourceName": "people/c123",
        "names": [{"unstructuredName": "Example Person"}],
        **fields,
    }


def test_no_heading_only_page_for_large_contact():
    row = full_contact_row(
        person(emailAddresses=[{"value": f"email{i}@example.com"} for i in range(12)]), SCHEMAS, []
    )
    pages = list_pages([("Contacts: 1 contact", [(1, row)], None)], 100, 7)
    assert len(pages[0]) > 2
    assert "email0@example.com" in "\n".join(pages[0])
    assert not any(page == ["Contacts: 1 contact"] for page in pages)


def test_address_block_moves_whole_to_next_page():
    row = full_contact_row(
        person(
            emailAddresses=[{"value": f"email{i}@example.com"} for i in range(3)],
            addresses=[
                {"formattedValue": "Street marker\nCity marker\nCountry marker", "type": "home"}
            ],
            urls=[{"value": "https://example.com"}],
        ),
        SCHEMAS,
        [],
    )
    pages = list_pages([("Contacts", [(1, row)], None)], 100, 7)
    matching = [page for page in pages if "Street marker" in "\n".join(page)]
    assert len(matching) == 1
    assert "Country marker" in "\n".join(matching[0])
    assert all(len(page) <= 7 for page in pages)


@pytest.mark.parametrize("width,height", [(100, 7), (35, 6), (20, 3), (5, 1)])
def test_oversized_notes_preserve_every_line_with_context_when_space_allows(width, height):
    row = full_contact_row(
        person(
            biographies=[
                {"value": "\n".join(f"line{i:02}" for i in range(18)), "contentType": "TEXT_PLAIN"}
            ]
        ),
        SCHEMAS,
        [],
    )
    pages = list_pages([("Contacts", [(1, row)], None)], width, height)
    text = "".join(line for page in pages for line in page)
    assert all(len(page) <= height for page in pages)
    for i in range(18):
        assert text.count(f"line{i:02}") == 1
    if width == 100:
        assert all(any("Example Person" in line for line in page) for page in pages)
        assert all(any("Notes (continued)" in line for line in page) for page in pages[1:])


def test_formatted_address_hides_only_redundant_components():
    p = person(
        addresses=[
            {
                "formattedValue": "123 Example St\nExample City, CA 90210\nUS",
                "streetAddress": "123 Example St",
                "city": "Example City",
                "region": "CA",
                "postalCode": "90210",
                "country": "US",
                "extendedAddress": "Building B",
                "type": "home",
            }
        ]
    )
    before = deepcopy(p)
    text = full_contact_row(p, SCHEMAS, [])
    for value in ["123 Example St", "Example City", "90210"]:
        assert text.count(value) == 1
    assert "Building B" in text and "home" in text
    assert p == before


def test_distinct_address_components_not_lost():
    text = full_contact_row(
        person(
            addresses=[
                {"formattedValue": "Mailing address", "streetAddress": "123 Other St", "city": "LA"}
            ]
        ),
        SCHEMAS,
        [],
    )
    assert "Mailing address" in text and "123 Other St" in text and "LA" in text


def test_clear_field_labels():
    text = full_contact_row(
        person(
            genders=[{"value": "male"}],
            imClients=[{"username": "example", "protocol": "skype"}],
            relations=[{"person": "Another Example", "type": "friend"}],
        ),
        SCHEMAS,
        [],
    )
    assert "Gender:" in text and "IM account:" in text and "Relationship:" in text


@pytest.mark.parametrize(
    "field,entry,expected",
    [
        (
            "imClients",
            {"username": "example", "protocol": "skype", "type": "other"},
            "IM account: example — skype — other",
        ),
        ("imClients", {"username": "example"}, "IM account: example"),
        ("imClients", {"protocol": "skype", "type": "work"}, "IM account: skype — work"),
        (
            "relations",
            {"person": "Another Example", "type": "child"},
            "Relationship: Another Example — child",
        ),
        ("relations", {"person": "Another Example"}, "Relationship: Another Example"),
        ("relations", {"type": "friend"}, "Relationship: friend"),
    ],
)
def test_account_and_relationship_readable_order(field, entry, expected):
    p = person(**{field: [entry]})
    before = deepcopy(p)
    text = full_contact_row(p, SCHEMAS, [])
    assert text.splitlines()[-1] == "\t" + expected
    assert p == before

"""Name/company identity parity without weakening explicit filters or duplicates."""

import pytest

from contacts_cli.contact_matches import identity_keys
from contacts_cli.contact_resolution import contact_filters, identifier_kind, matches

COMPANY = {"organizations": [{"name": " Grubhub "}]}


@pytest.mark.parametrize(
    "names",
    [[], [{}], [{"displayName": "  "}], [{"givenName": "\t"}], [{"displayName": "GRUBHUB"}]],
)
def test_company_identity_lookup_search_and_duplicates(names):
    person = {**COMPANY, "names": names}
    kind, value = identifier_kind(" grubhub ")
    assert matches(person, kind, value)
    assert contact_filters(search="grub").matches(person)
    assert not contact_filters(search="grub", exact=True).matches(person)
    assert contact_filters(search="GRUBHUB", exact=True).matches(person)
    assert ("company", "grubhub") in identity_keys(person)
    assert contact_filters(company="grub").matches(person)
    assert contact_filters(name="grub").matches(person) == bool(
        names and names[0].get("displayName", "").strip().casefold() == "grubhub"
    )


@pytest.mark.parametrize(
    "names",
    [
        [{"givenName": "Jane", "familyName": "Doe"}],
        [{"displayName": "Grubhub"}, {"displayName": "Jane Doe"}],
        [{"unstructuredName": " ", "givenName": "Jane", "familyName": "Doe"}],
    ],
)
def test_personal_name_blocks_company_fallback(names):
    person = {**COMPANY, "names": names}
    # A real saved name equal to the query can still match; company must not supply it.
    identity_match = any(n.get("displayName") == "Grubhub" for n in names)
    assert contact_filters(search="grubhub").matches(person) == identity_match
    assert contact_filters(company="grubhub").matches(person)
    assert ("company", "grubhub") not in identity_keys(person)
    assert ("name", "jane doe") in identity_keys(person)


@pytest.mark.parametrize("names", [[], [{}], [{"displayName": " "}], [{"unstructuredName": "\t"}]])
def test_display_placeholder_is_never_a_match(names):
    person = {"names": names}
    assert not contact_filters(search="Unnamed contact").matches(person)
    assert not contact_filters(name="Unnamed contact").matches(person)
    assert not identity_keys(person)


def test_multiple_companies_and_one_word_name_safety():
    person = {
        "names": [{"displayName": "Acme"}],
        "organizations": [{"name": "Acme"}, {"name": "Other Corp"}, {"name": " "}],
    }
    assert contact_filters(search="other").matches(person)
    assert not contact_filters(name="other").matches(person)
    assert ("company", "other corp") in identity_keys(person)
    josh = {"names": [{"givenName": "Josh"}], **COMPANY}
    assert contact_filters(search="Josh", exact=True).matches(josh)
    assert not contact_filters(search="Grubhub").matches(josh)
    assert not identity_keys(josh)


def test_company_file_ambiguity_requires_selection(api, server, monkeypatch, tmp_path):
    from contacts_cli import cli
    from contacts_cli.label_edit import memberships

    from .test_contact_resolution import setup

    other, label, baseline = setup(api, server, monkeypatch, ["2", "y"])
    for person in (server.person, other):
        person["names"] = []
        person["organizations"] = [{"name": "Grubhub"}]
    file = tmp_path / "contacts.txt"
    file.write_text("grubhub\n")
    assert cli.main(["add-label", "--contact-file", str(file), "--label", "Test"]) == 0
    assert label not in memberships(server.person)
    assert label in memberships(other)
    assert server.writes == baseline + 1


@pytest.mark.parametrize(
    "option,query,expected",
    [
        ("--search", "grub", True),
        ("--search", "grubhub", True),
        ("--name", "grub", False),
        ("--company", "grub", True),
    ],
)
def test_listing_company_identity_filters(
    api, server, monkeypatch, capsys, option, query, expected
):
    from contacts_cli import cli

    from .test_contact_resolution import setup

    _, _, baseline = setup(api, server, monkeypatch)
    server.person["names"] = []
    server.person["organizations"] = [{"name": "Grubhub"}]
    assert cli.main(["list-contact", option, query]) == 0
    assert ("(c123)" in capsys.readouterr().out) == expected
    assert server.writes == baseline

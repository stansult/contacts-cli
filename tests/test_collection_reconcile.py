"""Collection identity must exclude assigned shared information."""

from contacts_cli.collection_reconcile import find_matches, identity_person


def test_shared_identity_cannot_select_a_target():
    candidate = {"emailAddresses": [{"value": "new@example.com"}]}
    saved = [
        {
            "resourceName": "people/c1",
            "organizations": [{"name": "Shared"}],
            "phoneNumbers": [{"value": "+12025550142"}],
        }
    ]
    full = {
        **candidate,
        "organizations": saved[0]["organizations"],
        "phoneNumbers": saved[0]["phoneNumbers"],
    }
    assert identity_person(full) == candidate
    assert find_matches(candidate, saved) == []


def test_email_target_takes_precedence_over_unrelated_name_match():
    candidate = {
        "names": [{"unstructuredName": "Jane Example"}],
        "emailAddresses": [{"value": "JANE@example.com"}],
    }
    saved = [
        {"resourceName": "people/email", "emailAddresses": [{"value": "jane@example.com"}]},
        {"resourceName": "people/name", "names": [{"displayName": "Jane Example"}]},
    ]
    assert [r for r, _, _ in find_matches(candidate, saved)] == ["people/email"]


def test_name_only_is_possible_match_but_single_name_is_not():
    saved = [{"resourceName": "people/c1", "names": [{"displayName": "Jane Example"}]}]
    assert find_matches({"names": [{"unstructuredName": "Jane Example"}]}, saved)
    assert not find_matches({"names": [{"unstructuredName": "Jane"}]}, saved)

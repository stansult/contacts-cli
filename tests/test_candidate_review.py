"""Candidate review is provisional, lossless, and independent of contact writes."""

from copy import deepcopy

import pytest

from contacts_cli.candidate_review import CandidatePlan, candidate_groups
from contacts_cli.errors import SyncError
from contacts_cli.participants import DiscoverySettings


def candidates():
    return [
        {"number": 1, "email": "jane@outside.example", "names": ["Jane Doe"], "headers": ["To"]},
        {
            "number": 2,
            "email": "jane@company.example",
            "names": [" Jane   Doe ", "JANE DOE"],
            "headers": ["Cc"],
        },
        {"number": 3, "email": "shared@company.example", "names": ["Sales", "Support"]},
        {"number": 4, "email": "empty@other.example", "names": ["empty@other.example"]},
    ]


def settings(query="from:company.example OR cc:jane@outside.example"):
    return DiscoverySettings("owner@example.com", ("owner@example.com",), query=query)


def test_groups_match_criteria_not_header_or_name():
    groups = candidate_groups(candidates(), settings())
    assert [[x["number"] for x in group] for _, group in groups] == [[1, 2, 3], [4]]
    assert "Other participants" in groups[1][0]


@pytest.mark.parametrize(
    "query", ["newer_than:1y", "from:Jane", "from:(company.example", "-from:company.example"]
)
def test_unusable_grouping_falls_back_without_rejecting_discovery(query):
    assert len(candidate_groups(candidates(), settings(query))) == 1


def test_label_grouping_does_not_guess_domain():
    config = DiscoverySettings(
        "owner@example.com", ("owner@example.com",), label_id="label", label_name="company.example"
    )
    assert len(candidate_groups(candidates(), config)) == 1


def test_combining_is_explicit_lossless_and_undoable():
    source = candidates()
    before = deepcopy(source)
    plan = CandidatePlan(source, [1, 2, 3, 4])
    assert len(plan.proposals) == 4  # Same name does not combine automatically.
    assert plan.proposals[2].name == "Jane Doe"
    assert plan.proposals[4].name is None and plan.proposals[4].resolved
    plan.combine([1, 2])
    assert plan.proposals[1].sources == (1, 2)
    assert plan.proposals[1].name == "Jane Doe"
    plan.combine([1, 3])
    assert not plan.proposals[1].resolved
    plan.choose_name(1, "Company team")
    people = plan.people()
    assert len(people[0]["emailAddresses"]) == 3
    assert people[0]["names"] == [{"unstructuredName": "Company team"}]
    plan.undo()
    assert plan.proposals[1].sources == (1, 2)
    assert plan.proposals[1].name == "Jane Doe"
    assert 3 in plan.proposals
    plan.undo()
    assert list(plan.proposals) == [1, 2, 3, 4]
    assert source == before


def test_selection_rejects_unknown_and_combine_is_atomic():
    with pytest.raises(ValueError):
        CandidatePlan(candidates(), [99])
    plan = CandidatePlan(candidates(), [1, 2])
    for numbers in ([1], [1, 1], [1, 99]):
        before = deepcopy(plan.proposals)
        with pytest.raises(ValueError):
            plan.combine(numbers)
        assert plan.proposals == before
    assert not plan.undo()


def test_names_are_explicit_and_labels_only_when_supplied():
    plan = CandidatePlan(candidates(), [3, 4], email_label="work")
    with pytest.raises(ValueError):
        plan.people()
    plan.choose_name(3, None)
    assert all("names" not in person for person in plan.people())
    assert all(person["emailAddresses"][0]["type"] == "work" for person in plan.people())
    assert "type" not in CandidatePlan(candidates(), [1]).people()[0]["emailAddresses"][0]
    with pytest.raises(SyncError):
        plan.choose_name(3, "bad\x00name")
    with pytest.raises(SyncError):
        CandidatePlan(candidates(), [1], email_label=" ")


def test_grouping_retains_all_candidates_and_original_numbers():
    items = candidates()
    items[1]["email"] = "JANE@SUB.COMPANY.EXAMPLE"
    groups = candidate_groups(items, settings("from:company.example -to:outside.example"))
    assert [[x["number"] for x in group] for _, group in groups] == [[2, 3], [1, 4]]
    assert sorted(x["number"] for _, group in groups for x in group) == [1, 2, 3, 4]


def test_explicit_names_survive_equal_name_combinations_and_outputs_are_detached():
    plan = CandidatePlan(candidates(), [1, 2])
    plan.choose_name(1, "Chosen Name")
    plan.choose_name(2, "chosen name")
    plan.combine([1, 2])
    assert plan.proposals[1].resolved
    assert plan.proposals[1].name == "Chosen Name"
    person = plan.people()[0]
    person["emailAddresses"].clear()
    assert len(plan.people()[0]["emailAddresses"]) == 2
    plan.undo()
    assert plan.proposals[1].name == "Chosen Name"
    assert plan.proposals[2].name == "chosen name"

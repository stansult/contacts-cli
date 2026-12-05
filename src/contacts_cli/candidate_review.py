"""Pure, session-local candidate review; no checkpoint changes or Google operations."""

from copy import deepcopy
from dataclasses import dataclass, replace

from .contact_inputs import inline_name, text_value
from .core import address_key
from .sender_criteria import extract_search_criteria


def candidate_groups(candidates, settings):
    """Classify addresses, not messages or organization membership; never filter here."""
    try:
        criteria = extract_search_criteria(settings.query, fields=("from", "to", "cc"), strict=True)
    except ValueError:
        criteria = None
    if not criteria:
        return [("Discovered candidates", list(candidates))]
    return [
        (heading, group)
        for matching, heading in (
            (True, "Matching search address/domain criteria"),
            (False, "Other participants in matching messages"),
        )
        if (group := [item for item in candidates if criteria.matches(item["email"]) == matching])
    ]


def name_alternatives(items):
    alternatives = {}
    for item in items:
        for name in item["names"]:
            value = " ".join(name.split())
            if value and address_key(value) != address_key(item["email"]):
                alternatives.setdefault(value.casefold(), value)
    return tuple(alternatives.values())


@dataclass(frozen=True)
class Proposal:
    sources: tuple[int, ...]
    alternatives: tuple[str, ...]
    name: str | None
    resolved: bool
    company: str | None = None
    information: dict | None = None


class CandidatePlan:
    """Explicit combinations retain their source numbers; undo restores pre-combine state."""

    def __init__(self, candidates, selected, *, email_label=None):
        if email_label is not None:
            text_value(email_label, "--email-label")
        self.email_label = email_label
        self.candidates = {item["number"]: deepcopy(item) for item in candidates}
        if (
            not selected
            or len(set(selected)) != len(selected)
            or not set(selected) <= self.candidates.keys()
        ):
            raise ValueError("Select one or more displayed candidates.")
        self.proposals = {}
        self.history = []
        for number in sorted(selected):
            names = name_alternatives([self.candidates[number]])
            self.proposals[number] = Proposal(
                (number,), names, names[0] if len(names) == 1 else None, len(names) <= 1
            )

    def combine(self, numbers):
        if (
            len(set(numbers)) < 2
            or len(set(numbers)) != len(numbers)
            or not set(numbers) <= self.proposals.keys()
        ):
            raise ValueError("Choose at least two different proposed contacts from this list.")
        chosen = [self.proposals[n] for n in numbers]
        sources = tuple(sorted(n for proposal in chosen for n in proposal.sources))
        names = dict.fromkeys(name_alternatives([self.candidates[n] for n in sources]))
        for proposal in chosen:
            if (
                proposal.resolved
                and proposal.name
                and proposal.name.casefold() not in {n.casefold() for n in names}
            ):
                names[proposal.name] = None
        same = (
            all(p.resolved for p in chosen)
            and len(
                {
                    (
                        p.name.casefold() if p.name else None,
                        p.company.casefold() if p.company else None,
                    )
                    for p in chosen
                }
            )
            == 1
        )
        alternatives = tuple(names)
        company_review = any(p.company for p in chosen) and not same
        name = (
            chosen[0].name
            if same
            else alternatives[0]
            if len(alternatives) == 1 and not company_review
            else None
        )
        self.history.append(self.proposals.copy())
        remaining = {n: p for n, p in self.proposals.items() if n not in numbers}
        remaining[sources[0]] = Proposal(
            sources,
            alternatives,
            name,
            same or (len(alternatives) <= 1 and not company_review),
            chosen[0].company if same else None,
        )
        self.proposals = dict(sorted(remaining.items()))

    def undo(self):
        if not self.history:
            return False
        self.proposals = self.history.pop()
        return True

    def choose_name(self, number, name):
        if name is not None:
            inline_name(name=name)
            name = name.strip()
        self.proposals[number] = replace(
            self.proposals[number], name=name, resolved=True, company=None, information=None
        )

    def choose_company(self, number, company):
        text_value(company, "Company name")
        self.proposals[number] = replace(
            self.proposals[number],
            name=None,
            company=company.strip(),
            resolved=True,
            information=None,
        )

    def choose_company_information(self, number, company, data):
        from .shared_information import validate_shared

        checked = validate_shared(data)
        self.choose_company(number, company)
        self.proposals[number] = replace(self.proposals[number], information=checked)

    def people(self):
        """Return editable Person-shaped previews, never saved targets or approved writes."""
        if any(not p.resolved for p in self.proposals.values()):
            raise ValueError("Resolve the remaining name choices before previewing contacts.")
        people = []
        for proposal in self.proposals.values():
            person = {
                "emailAddresses": [
                    {
                        "value": self.candidates[n]["email"],
                        **({"type": self.email_label} if self.email_label is not None else {}),
                    }
                    for n in proposal.sources
                ]
            }
            if proposal.name is not None:
                person["names"] = inline_name(name=proposal.name)
            if proposal.company is not None:
                person["organizations"] = [{"name": proposal.company}]
            if proposal.information is not None:
                person.update(deepcopy(proposal.information))
            people.append(person)
        return people

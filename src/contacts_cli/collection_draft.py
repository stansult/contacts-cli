"""One detached collection draft; copied fields are ordinary contact content."""

from copy import deepcopy
from dataclasses import replace

from .candidate_review import CandidatePlan
from .contact_inputs import inline_name, text_value
from .merge_conflicts import merge_values
from .shared_information import validate_shared


class CollectionDraft(CandidatePlan):
    def choose_name(self, number, name):
        if name is not None:
            inline_name(name=name)
            name = name.strip()
        self.proposals[number] = replace(self.proposals[number], name=name, resolved=True)

    def set_company(self, number, company, *, company_only=False):
        proposal = self.proposals[number]
        data = deepcopy(proposal.information or {})
        if company is None:
            data.pop("organizations", None)
        else:
            text_value(company, "Company name")
            data["organizations"] = [{"name": company.strip()}]
        self.proposals[number] = replace(
            proposal,
            company=None,
            information=data or None,
            name=None if company_only else proposal.name,
            resolved=True if company_only else proposal.resolved,
        )

    def copy_information(self, numbers, data, resolver=None):
        """Stage a whole bundle across recipients before changing any draft."""
        checked = validate_shared(data)
        updated = {}
        for number in numbers:
            proposal = self.proposals[number]
            expected, _, _ = merge_values(proposal.information or {}, checked, resolver=resolver)
            updated[number] = replace(proposal, information=expected or None)
        self.proposals.update(updated)

    def remove_information(self, number, entries):
        data = deepcopy(self.proposals[number].information or {})
        for entry in entries:
            data[entry.field].remove(entry.value)
            if not data[entry.field]:
                del data[entry.field]
        self.proposals[number] = replace(self.proposals[number], information=data or None)

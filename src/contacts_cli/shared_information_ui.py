"""Human-readable shared fields used by the flat collection copier."""

from .contact_create import FIELD_NAMES
from .contact_listing import display_address
from .field_edit_ui import display_entry


def entry_text(entry):
    value = (
        display_address(entry.value)
        if entry.field == "addresses"
        else display_entry(entry.field, entry.value)
    )
    return f"{FIELD_NAMES[entry.field]}: {value}".replace("\n", "\n\t  ")

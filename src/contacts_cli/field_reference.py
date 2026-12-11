"""Local field reference generated from editable fields and validation definitions."""

import json
import shlex

from .contact_create import FIELD_NAMES
from .contact_inputs import IDENTITY_PROPERTIES, REQUIRED_PROPERTIES, SINGLETONS
from .errors import SyncError
from .field_inputs import EDIT_FIELDS
from .field_schema import entry_schema, people_schemas, resolved, writable_properties
from .output import emit, emit_list

EXAMPLES = {
    "names": ("unstructuredName", "Jane Example"),
    "organizations": ("name", "Example Company"),
    "addresses": ("city", "Example City"),
    "urls": ("value", "https://example.com"),
    "biographies": ("value", "Met at a conference."),
    "birthdays": ("date", {"month": 2, "day": 3}),
    "events": ("date", {"year": 2020, "month": 4, "day": 5}),
    "nicknames": ("value", "Example"),
    "userDefined": ("", {"key": "Status", "value": "Active"}),
    "emailAddresses": ("value", "jane@example.com"),
    "phoneNumbers": ("value", "+1 202-555-0142 ext. 42"),
}


def property_rows(schema, schemas, prefix):
    for name, prop in writable_properties(schema, schemas).items():
        path = prefix + "." + name
        detail = resolved(prop, schemas)
        kind = {
            "string": "text",
            "integer": "integer",
            "boolean": "true or false",
            "object": "JSON object",
        }[detail["type"]]
        description = prop.get("description", detail.get("description", ""))
        description = " ".join(description.split(". ", 1)[0].rstrip(".").split())
        if "enum" in detail:
            description = "Allowed values: " + ", ".join(detail["enum"])
        yield path, f"{path} — {kind}" + (f"\n    {description}" if description else "")
        if detail["type"] == "object":
            yield from property_rows(prop, schemas, path)


def addition_requirements(field):
    if field in REQUIRED_PROPERTIES:
        return "Required: " + ", ".join(REQUIRED_PROPERTIES[field]) + "."
    if field in IDENTITY_PROPERTIES:
        return "At least one of: " + ", ".join(IDENTITY_PROPERTIES[field]) + "."
    return "At least one address component besides type."


def show_fields(field=None):
    if field is not None and field not in EDIT_FIELDS:
        raise SyncError(
            f"Unknown editable field {field!r}; use list-fields to see supported fields."
        )
    if field is None:
        emit_list(
            "Supported editable fields",
            [(i, f"{name} — {FIELD_NAMES[name]}") for i, name in enumerate(EDIT_FIELDS, 1)],
            unit=("field", "fields"),
            numbered=False,
            note="Field definitions, not saved contact data. No Google access.\n"
            "Use list-fields FIELD for properties, requirements and examples.",
        )
        return 0

    schemas = people_schemas()
    emit(f"{field} — {FIELD_NAMES[field]}")
    emit("Add: " + addition_requirements(field), primary=False)
    if field in SINGLETONS:
        emit(
            "Only one supplied entry is allowed for additions; existing differences require review.",
            primary=False,
        )
    emit(
        "Remove: partial selectors match whole entries, not individual properties.\n"
        "Properties in one object use AND; separate --field inputs use OR.\n"
        "Each --field creates a separate entry or selector; use one JSON object to combine properties.",
        primary=False,
    )
    matching = {
        "organizations": "Company names use normalized matching; other properties match exactly.",
        "emailAddresses": "Email values match ignoring case; other properties match exactly.",
        "phoneNumbers": "Phone values match normalized numbers and extensions; other properties match exactly.",
        "userDefined": "Custom keys and values match ignoring case.",
        "names": "Full names can match Google's parsed name components; other properties match exactly.",
    }
    emit(
        matching.get(field, "Supplied properties match exactly.") + " No wildcards.", primary=False
    )
    if field in {"birthdays", "events", "organizations"}:
        emit(
            "Dates: valid full date, month/day, year, or year/month for additions;\n"
            "partial components for removal. Years 0–9999, months 0–12, days 0–31;\n"
            "zero means unspecified; month/day combinations must be valid.",
            primary=False,
        )
    if field == "addresses":
        emit("countryCode requires two uppercase letters, for example US.", primary=False)
    if field == "organizations":
        emit(
            "Organization labels (type) may be normalized by Google; omit type unless needed.",
            primary=False,
        )
    suffix, value = EXAMPLES[field]
    path = field + ("." + suffix if suffix else "")
    text = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
    example = shlex.join(["--field", path, text])
    emit(
        f"\nExamples:\n"
        f"  ./contacts-cli add-field --contact 'Jane Example' {example}\n"
        f"  ./contacts-cli remove-field --contact 'Jane Example' {example}\n"
        f"  ./contacts-cli remove-field --contact 'Jane Example' --clear {field}\n",
        primary=False,
    )
    emit(
        "Text values stay literal; integers and booleans use JSON syntax.\n"
        "Object values require a nonempty JSON object. Empty values never clear a field.\n",
        primary=False,
    )
    emit_list(
        "Writable property paths",
        list(
            enumerate(
                (row for _, row in property_rows(entry_schema(field, schemas), schemas, field)), 1
            )
        ),
        unit=("path", "paths"),
        numbered=False,
        primary=False,
    )
    return 0

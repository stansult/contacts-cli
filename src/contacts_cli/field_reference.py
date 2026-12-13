"""Local field reference generated from editable fields and validation definitions."""

import shlex
import shutil
import textwrap

from .contact_create import FIELD_NAMES
from .contact_inputs import IDENTITY_PROPERTIES, REQUIRED_PROPERTIES, SINGLETONS
from .errors import SyncError
from .field_inputs import EDIT_FIELDS, FIELD_ALIASES
from .field_schema import entry_schema, people_schemas, resolved, writable_properties
from .list_view import ACTIVE_LISTS, numbered_lines
from .output import emit, emit_list

EXAMPLES = {
    "organizations": ["company", "Example Company", "title", "Advisor"],
    "addresses": ["street", "123 Main St", "city", "Boston", "state", "MA", "zip", "02108"],
    "emailAddresses": ["email", "jane@example.com", "type", "work"],
    "phoneNumbers": ["phone", "+1 202-555-0142", "type", "mobile"],
    "birthdays": ["birthdays.date.month", "2", "date.day", "3"],
    "events": ["events.date.year", "2020", "type", "anniversary"],
    "userDefined": ["userDefined.key", "Status", "value", "Active"],
    "names": ["names.givenName", "Jane", "familyName", "Example"],
    "urls": ["website", "https://example.com", "type", "work"],
    "biographies": ["notes", "Met at a conference."],
    "nicknames": ["nickname", "Jane"],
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
        return "supply " + " and ".join(REQUIRED_PROPERTIES[field]) + "."
    if field in IDENTITY_PROPERTIES:
        return "supply at least one of " + ", ".join(IDENTITY_PROPERTIES[field]) + "."
    return "supply at least one address component besides type."


def field_aliases(field):
    return {name: path for name, path in FIELD_ALIASES.items() if path.startswith(field + ".")}


def show_catalog():
    size = shutil.get_terminal_size(fallback=(80, 24))
    width = max(20, size.columns)
    fields = [(FIELD_NAMES[field], field, ", ".join(field_aliases(field))) for field in EDIT_FIELDS]
    labels = ("Field", "Google field", "Aliases")
    widths = [max(map(len, column)) for column in zip(labels, *fields, strict=True)]

    def table_row(row):
        return (
            "  "
            + "  ".join(
                value.ljust(length) for value, length in zip(row, widths, strict=True)
            ).rstrip()
        )

    stacked = []
    for label, field, aliases in fields:
        lines = textwrap.wrap(f"{label} ({field})", width - 4, subsequent_indent="    ")
        if aliases:
            lines += textwrap.wrap(
                "Aliases: " + aliases, width, initial_indent="    ", subsequent_indent="    "
            )
        stacked.append((None, "\n".join(lines)))
    heading = f"Editable fields: {len(fields)}"
    example = "./contacts-cli list-fields company"
    hint = "For details, try " + example
    if len(hint) > width:
        hint = "Try: " + example if width >= len(example) + 5 else example
    if sum(widths) + 2 * len(widths) <= width:
        lines = [
            table_row(labels),
            table_row(["─" * length for length in widths]),
            *map(table_row, fields),
        ]
    else:
        lines = numbered_lines(stacked)
    views = ACTIVE_LISTS.get()
    # Reserve the date, title, two separators, active time and shell prompt.
    hint_height = (len(hint) + width - 1) // width
    if views and views.enabled and len(lines) + hint_height + 6 > size.lines:
        emit(heading)
        # Keep the menu visible even on short terminals. The full list stays available.
        # The date, title, remaining count, separator and viewer take nine lines.
        available = size.lines - hint_height - 9
        preview = stacked[:2]
        if len(numbered_lines(preview)) > available:
            preview = [(None, f"{label} ({name})") for label, name, _ in fields[:2]][
                : max(0, available)
            ]
        views.render(heading, stacked, None, summary_rows=preview, auto_compact=False)
        if preview:
            emit(f"  … {len(fields) - len(preview)} more fields", primary=False)
    else:
        emit(heading + "\n")
        emit("\n".join(lines), primary=False)
    emit("\n" + hint, primary=False)
    return 0


def show_fields(field=None):
    if field in FIELD_ALIASES:
        field = FIELD_ALIASES[field].split(".")[0]
    if field is not None and field not in EDIT_FIELDS:
        raise SyncError(
            f"Unknown editable field {field!r}; use list-fields to see supported fields."
        )
    if field is None:
        return show_catalog()

    schemas = people_schemas()
    emit(f"{FIELD_NAMES[field]} ({field})")
    example = shlex.join(["--field", *EXAMPLES[field]])
    emit(
        f"\nExamples:\n"
        f"  ./contacts-cli add-field --contact 'Jane Example' {example}\n"
        f"  ./contacts-cli remove-field --contact 'Jane Example' {example}\n"
        f"  ./contacts-cli remove-field --contact 'Jane Example' --clear {field}\n",
        primary=False,
    )
    aliases = field_aliases(field)
    if aliases:
        emit("Aliases:", primary=False)
        for name, path in aliases.items():
            emit(f"  {name} → {path}", primary=False)
        emit("", primary=False)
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
    emit("", primary=False)
    emit("Add: " + addition_requirements(field), primary=False)
    if field in SINGLETONS:
        emit(
            "Only one supplied entry is allowed for additions; existing differences require review.",
            primary=False,
        )
    emit(
        "Remove: selectors match whole entries.\n"
        "All properties in one --field must match. Separate groups match independently.",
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
    emit(
        "Text values stay literal; integers and booleans use JSON syntax.\n"
        "Object values require a nonempty JSON object. Empty values never clear a field.",
        primary=False,
    )
    return 0

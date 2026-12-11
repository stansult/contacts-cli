"""Offline paths and types from the same bundled People schema used by JSON edits."""

import json

from googleapiclient.discovery_cache import get_static_doc

from .contact_inputs import invalid, property_error, unique_keys
from .errors import SyncError


def people_schemas():
    return json.loads(get_static_doc("people", "v1"))["schemas"]


def resolved(schema, schemas):
    return schemas[schema["$ref"]] if "$ref" in schema else schema


def entry_schema(field, schemas):
    return schemas["Person"]["properties"][field]["items"]


def writable_properties(schema, schemas):
    return {
        name: prop
        for name, prop in resolved(schema, schemas).get("properties", {}).items()
        if property_error(schema.get("$ref"), name, prop) is None
    }


def path_schema(field, parts, schemas, location):
    schema = entry_schema(field, schemas)
    for name in parts:
        prop = resolved(schema, schemas).get("properties", {}).get(name)
        if issue := property_error(schema.get("$ref"), name, prop):
            invalid(location, f"{issue}; use list-fields {field} for supported paths")
        schema = prop
    return schema


def json_value(text, location):
    try:
        return json.loads(
            text,
            object_pairs_hook=unique_keys,
            parse_constant=lambda value: invalid("JSON", f"invalid constant {value}"),
        )
    except json.JSONDecodeError as exc:
        invalid(location, f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}")
    except (ValueError, SyncError) as exc:
        invalid(location, f"invalid JSON: {exc}")
    except RecursionError:
        invalid(location, "JSON nesting is too deep")


def inline_value(text, schema, schemas, location):
    kind = resolved(schema, schemas).get("type")
    if kind == "string":
        return text  # In particular, retain literal null, numeric text and JSON-looking notes.
    value = json_value(text, location)
    if kind == "object" and (not isinstance(value, dict) or not value):
        invalid(location, "expected one nonempty JSON object, not an array or null")
    if kind == "integer" and type(value) is not int:
        invalid(location, "expected an integer, for example 2020")
    if kind == "boolean" and type(value) is not bool:
        invalid(location, "expected true or false")
    return value

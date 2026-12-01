"""Isolated, opt-in generic-field write probe; never called by normal CLI commands."""

import argparse
import json
import signal
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from contacts_cli.auth import connect, default_token_path
from contacts_cli.core import contact_source
from contacts_cli.deadline import read_budget
from contacts_cli.duplicate import READ_FIELDS

FIELDS = (
    "names",
    "organizations",
    "addresses",
    "urls",
    "biographies",
    "birthdays",
    "events",
    "nicknames",
)


def fixture(marker):
    return {
        "names": [{"givenName": "CLI Field Probe", "familyName": marker}],
        "emailAddresses": [{"value": "cli-field-probe@example.com", "type": "other"}],
        "organizations": [{"name": "Example Company", "title": "Tester"}],
        "addresses": [{"city": "Example City", "countryCode": "US", "type": "work"}],
        "urls": [{"value": "https://example.com/field-probe", "type": "work"}],
        "biographies": [{"value": "Synthetic field probe", "contentType": "TEXT_PLAIN"}],
        "birthdays": [{"date": {"month": 2, "day": 3}}],
        "events": [{"date": {"year": 2020, "month": 4, "day": 5}, "type": "anniversary"}],
        "nicknames": [{"value": "Field probe"}],
    }


def run_probe(api, perform, marker, *, custom_fields=False, email_fields=False, phone_fields=False):
    """Use only the resource returned by creation; cleanup even after a known-ID failure."""
    fields = (*FIELDS, "userDefined") if custom_fields else FIELDS
    if email_fields:
        fields = (*fields, "emailAddresses")
    if phone_fields:
        fields = (*fields, "phoneNumbers")
    sentinel_field = "phoneNumbers" if email_fields else "emailAddresses"
    sentinel_value = "+12025550142" if email_fields else "cli-field-probe@example.com"
    if phone_fields:
        sentinel_field, sentinel_value = "externalIds", "synthetic-field-probe"
    people = api.people.people()
    resource = None

    def read(stage):
        result = perform(
            stage,
            people.getBatchGet(
                resourceNames=[resource],
                personFields=READ_FIELDS,
                sources=["READ_SOURCE_TYPE_CONTACT"],
            ),
        )
        return result["responses"][0]["person"]

    try:
        initial = fixture(marker)
        if phone_fields:
            initial["externalIds"] = [{"value": sentinel_value, "type": "account"}]
        elif email_fields:
            initial["phoneNumbers"] = [{"value": sentinel_value, "type": "work"}]
        created = perform("create", people.createContact(body=initial, personFields=READ_FIELDS))
        resource = created["resourceName"]
        print(f"Synthetic contact: {resource}", flush=True)
        saved = read("read-created")
        replacement = fixture(marker)
        replacement.pop("emailAddresses")
        if email_fields:
            replacement["emailAddresses"] = [
                {"value": "Mixed.Case@example.com", "type": "work"},
                {"value": "Mixed.Case@example.com", "type": "work"},
                {
                    "value": "other@example.com",
                    "type": "custom label",
                    "displayName": "Synthetic display name",
                },
            ]
        if phone_fields:
            replacement["phoneNumbers"] = [
                {"value": "+1 202-555-0142", "type": "work"},
                {"value": "+1 202-555-0142 ext. 42", "type": "office"},
                {"value": "+1 202-555-0142 ext. 42", "type": "office"},
                {"value": "+1 202-555-0142 ext. 43", "type": "support"},
            ]
        if custom_fields:
            replacement["userDefined"] = [
                {"key": "Status", "value": "Active"},
                {"key": "status", "value": "active"},
                {"key": "Created", "value": "Ordinary user data"},
            ]
        replacement["names"] = [{"unstructuredName": f"Field Probe Updated {marker}"}]
        replacement["biographies"][0]["value"] = "Updated synthetic notes"
        replacement["urls"].append({"value": "https://example.com/second"})
        body = {
            "resourceName": resource,
            "metadata": {"sources": [deepcopy(contact_source(saved))]},
            **replacement,
        }
        perform(
            "replace-fields",
            people.updateContact(
                resourceName=resource,
                updatePersonFields=",".join(fields),
                personFields=READ_FIELDS,
                sources=["READ_SOURCE_TYPE_CONTACT"],
                body=body,
            ),
        )
        saved = read("read-replaced")
        from contacts_cli.contact_create import verify_created

        verify_created(replacement, saved)
        if email_fields:
            # Creation verification checks containment, not duplicate occurrence counts.
            def email_values(entries):
                return Counter(
                    (e.get("value"), e.get("type"), e.get("displayName")) for e in entries
                )

            if email_values(saved.get("emailAddresses", [])) != email_values(
                replacement["emailAddresses"]
            ):
                raise AssertionError("Email values or duplicate counts were not preserved")
        if phone_fields:

            def phone_values(entries):
                return Counter((e.get("value"), e.get("type")) for e in entries)

            if phone_values(saved.get("phoneNumbers", [])) != phone_values(
                replacement["phoneNumbers"]
            ):
                raise AssertionError(
                    "Phone formatting, extensions, labels, or duplicate counts changed"
                )
        sentinel = saved.get(sentinel_field, [])
        if len(sentinel) != 1 or sentinel[0].get("value") != sentinel_value:
            raise AssertionError(f"Untouched {sentinel_field} was not preserved")
        body = {
            "resourceName": resource,
            "metadata": {"sources": [deepcopy(contact_source(saved))]},
            **dict.fromkeys(fields, []),
        }
        perform(
            "clear-fields",
            people.updateContact(
                resourceName=resource,
                updatePersonFields=",".join(fields),
                personFields=READ_FIELDS,
                sources=["READ_SOURCE_TYPE_CONTACT"],
                body=body,
            ),
        )
        saved = read("read-cleared")
        remaining = [field for field in fields if saved.get(field)]
        if remaining:
            raise AssertionError(f"Fields not cleared: {remaining}")
        if [v.get("value") for v in saved.get(sentinel_field, [])] != [sentinel_value]:
            raise AssertionError(f"Untouched {sentinel_field} was not preserved after clear")
    finally:
        if resource is not None:
            perform("delete-synthetic-contact", people.deleteContact(resourceName=resource))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Authorize creation, edits, and cleanup of one synthetic contact",
    )
    parser.add_argument(
        "--custom-fields",
        action="store_true",
        help="Also validate custom fields in the mixed update and clear requests",
    )
    parser.add_argument(
        "--email-fields",
        action="store_true",
        help="Also validate email entries and duplicate counts in mixed updates; preserve a phone",
    )
    parser.add_argument(
        "--phone-fields",
        action="store_true",
        help="Also validate phones, extensions, formatting, and duplicates; preserve an external ID",
    )
    parser.add_argument("--token", type=Path, default=default_token_path())
    parser.add_argument(
        "--log", type=Path, default=Path(".contacts-cli/logs/field-edit-probe.jsonl")
    )
    args = parser.parse_args(argv)
    if not args.apply:
        fields = "nine fields, including custom fields" if args.custom_fields else "eight fields"
        if args.email_fields:
            fields += " plus emails (including duplicates and a display name); preserve one phone"
        if args.phone_fields:
            fields = fields.replace("; preserve one phone", "")
            fields += " plus phones (including extensions and duplicates); preserve one external ID"
        print(
            f"Preview only: create one synthetic contact; replace and clear {fields}; read back; delete it."
        )
        print(
            "No existing contacts are read or changed. Each request has a 15-second deadline and no retries."
        )
        print("Run with --apply only after authorizing these account writes.")
        return 0
    args.log.parent.mkdir(parents=True, exist_ok=True)
    marker = uuid4().hex[:12]

    def expired(*_):
        raise TimeoutError("Probe request exceeded 15 seconds; no retry")

    previous = signal.signal(signal.SIGALRM, expired)
    api = None
    try:
        signal.setitimer(signal.ITIMER_REAL, 15)
        api = connect(args.token)
        signal.setitimer(signal.ITIMER_REAL, 0)
        with args.log.open("x") as log:

            def perform(stage, request):
                started = time.monotonic()
                record = {"stage": stage, "marker": marker, "method": request.methodId}
                try:
                    signal.setitimer(signal.ITIMER_REAL, 15)
                    if request.method == "GET":
                        with read_budget("Field probe", request):
                            response = request.execute(num_retries=0)
                    else:
                        response = request.execute(num_retries=0)
                    record["response"] = response
                    return response
                except BaseException as exc:
                    record["error"] = {"type": type(exc).__name__, "message": str(exc)}
                    raise
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                    record["seconds"] = round(time.monotonic() - started, 3)
                    log.write(json.dumps(record) + "\n")
                    log.flush()
                    print(
                        f"{stage}: {record['seconds']}s; {'failed' if 'error' in record else 'finished'}",
                        flush=True,
                    )

            run_probe(
                api,
                perform,
                marker,
                custom_fields=args.custom_fields,
                email_fields=args.email_fields,
                phone_fields=args.phone_fields,
            )
        print(f"Probe passed; synthetic contact deleted. Evidence: {args.log}")
        return 0
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if api is not None:
            api.close()


if __name__ == "__main__":
    raise SystemExit(main())

"""Google API boundary for Gmail metadata reads and explicit contact writes."""

import base64
import json
import re
from urllib.parse import quote

from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError
from httplib2 import HttpLib2Error

from .address_inputs import matches_address_pattern
from .core import (
    CONTACT_FIELDS,
    Plan,
    Scan,
    address_key,
    contact_source,
    parse_from_details,
    update_body,
    validate_contact,
    verify_saved,
)
from .deadline import DeadlineHTTP, read_budget
from .duplicate import READ_FIELDS, download_photo, verify_duplicate
from .error_logs import TRACE, save_http_error, save_malformed_message, save_verification_error
from .errors import (
    ContactFailure,
    ContactNotFound,
    ContactVerificationFailure,
    SyncError,
    WriteUnverified,
)
from .metrics import ACTIVE, counts, execute_measured
from .quota import PeopleQuota, with_quota

# Conservative application guard, not a claimed Gmail server limit.
MAX_QUERY_BYTES = 6000


def exclusion_query(addresses, *, search=None):
    if search is not None and not search.strip():
        raise SyncError("--search must not be blank.")
    terms = [f"({search.strip()})"] if search is not None else []
    for address in sorted(addresses):
        # Restrict to common addr-spec syntax; never interpolate search operators,
        # quotes, backslashes, display names, or controls from contact/header data.
        if not re.fullmatch(r"[a-z0-9_%+-]+(?:\.[a-z0-9_%+-]+)*@[a-z0-9][a-z0-9.-]*", address):
            raise SyncError(
                "An email address has unsupported syntax for safe sender exclusion; "
                "no changes made."
            )
        terms.append(f'-from:"{address}"')
    query = " ".join(terms)
    if len(quote(query, safe="")) > MAX_QUERY_BYTES:
        raise SyncError("Sender search query exceeds the local 6,000-byte limit; no changes made.")
    return query


def execute(request, *, write: bool = False, operation: str = "update"):
    method = getattr(request, "methodId", "")
    people_request = isinstance(method, str) and method.startswith("people.")

    def attempt():
        # Never retry a mutation whose outcome may be unknown.
        if write:
            return execute_measured(request, num_retries=0)
        if not isinstance(getattr(request, "http", None), DeadlineHTTP):
            return execute_measured(request, num_retries=0 if people_request else 3)
        method = getattr(request, "methodId", None)
        operation_name = {
            "people.people.getBatchGet": "Reading contact",
            "people.people.get": "Reading contact",
            "people.contactGroups.list": "Reading contact labels",
            "people.contactGroups.get": "Reading contact label",
            "gmail.users.settings.sendAs.list": "Reading sending addresses",
            "gmail.users.labels.list": "Reading Gmail labels",
            "gmail.users.messages.list": "Searching messages",
            "gmail.users.messages.get": "Reading message headers",
        }.get(method if isinstance(method, str) else "", "Google API read")
        with read_budget(operation_name, request):
            return execute_measured(request, num_retries=0 if people_request else 3)

    try:
        return with_quota(request, attempt) if people_request else attempt()
    except HttpError as exc:
        save_http_error(exc, request, write=write, operation=operation)
        status = exc.resp.status
        if write and status >= 500:
            raise WriteUnverified(
                "Update outcome is unknown; inspect a new preview before retrying."
            ) from exc
        # Quota/rate failures can also arrive as 400; do not continue an affected batch.
        try:
            error_text = json.dumps(json.loads(exc.content).get("error", {})).casefold()
        except (ValueError, TypeError, AttributeError):
            error_text = ""
        quota = any(
            word in error_text
            for word in ("quota", "ratelimit", "rate_limit", "resource_exhausted")
        )
        if write and status in {400, 404, 409, 412} and not quota:
            raise ContactFailure(
                f"Contact {operation} rejected (possible conflict, limit, or bad data); "
                "rerun preview."
            ) from exc
        raise SyncError(
            f"Google API returned HTTP {status}; check access, API setup, and quotas."
        ) from exc
    except (OSError, GoogleAuthError, HttpLib2Error, ValueError) as exc:
        if write:
            raise WriteUnverified(
                "Update outcome is unknown; inspect a new preview before retrying."
            ) from exc
        raise SyncError("Google API read failed; check connectivity and authorization.") from exc


class GoogleAPI:
    def __init__(self, gmail, people, *, quota=None):
        self.gmail = gmail
        self.people = people
        if self.people is not None:
            self.people._http.contacts_quota = quota if quota is not None else PeopleQuota()
        self.write_started = False

    def close(self):
        self.gmail._http.close()

    def write(self, request, *, operation="update"):
        # Keep this set through subsequent reads: an interruption during
        # verification must not claim that no contact changes were made.
        self.write_started = True
        return execute(request, write=True, operation=operation)

    def sending_addresses(self):
        response = execute(
            self.gmail.users()
            .settings()
            .sendAs()
            .list(userId="me", fields="sendAs(sendAsEmail,isPrimary)")
        )
        aliases = response.get("sendAs") if isinstance(response, dict) else None
        if (
            not isinstance(aliases, list)
            or not aliases
            or any(not isinstance(alias, dict) for alias in aliases)
            or sum(alias.get("isPrimary") is True for alias in aliases) != 1
        ):
            raise SyncError("Incomplete Gmail sending-address list; no changes made.")
        addresses = set()
        for alias in aliases:
            address = alias.get("sendAsEmail")
            if not isinstance(address, str) or not address.strip():
                raise SyncError("Incomplete Gmail sending-address list; no changes made.")
            addresses.add(address_key(address))
        exclusion_query(addresses)
        return addresses

    def scan(
        self,
        label_name: str | None = None,
        *,
        search=None,
        existing_emails=(),
        excluded_emails=(),
        progress=None,
        label_found=None,
        choose_label=None,
    ) -> Scan:
        def report(stage, processed=0, senders=0, problems=0):
            if stage in {"Searching senders", "Search finished", "Search stopped"}:
                counts(messages=processed, senders=senders, invalid_headers=problems)
            if stage == "Search finished" and ACTIVE.get() is not None:
                ACTIVE.get().record["scan_complete"] = True
            if progress is not None:
                progress(stage, processed, senders, problems)

        patterns = {address_key(value) for value in excluded_emails if "*" in value}
        exact = [value for value in excluded_emails if "*" not in value]
        excluded = {address_key(address) for address in (*existing_emails, *exact)}
        query = exclusion_query(excluded, search=search)
        report("Reading sending addresses")
        excluded.update(self.sending_addresses())
        query = exclusion_query(excluded, search=search)
        label_id = None
        if search is None:
            report("Finding label")
            response = execute(self.gmail.users().labels().list(userId="me"))
            if not isinstance(response, dict) or not isinstance(response.get("labels", []), list):
                raise SyncError("Incomplete Gmail label response; search aborted.")
            labels = response.get("labels", [])
            if any(not isinstance(label, dict) for label in labels):
                raise SyncError("Incomplete Gmail label response; search aborted.")
            matches = [label for label in labels if label.get("name") == label_name]
            if not matches:
                similar = sorted(
                    {
                        label["name"]
                        for label in labels
                        if isinstance(label.get("name"), str)
                        and label["name"].casefold() == label_name.casefold()
                    }
                )
                if not similar:
                    raise SyncError(f"Gmail label {label_name!r} was not found.")
                if choose_label is None:
                    spellings = ", ".join(repr(name) for name in similar)
                    raise SyncError(f"Use an exact Gmail label spelling: {spellings}.")
                label_name = choose_label(label_name, similar)
                if label_name not in similar:
                    raise SyncError("Invalid Gmail label selection; no changes made.")
                matches = [label for label in labels if label.get("name") == label_name]
            if (
                len(matches) != 1
                or not isinstance(matches[0].get("id"), str)
                or not matches[0]["id"]
            ):
                raise SyncError("Label name must match exactly one existing Gmail label.")
            label_id = matches[0]["id"]
            if label_found is not None:
                label_found(label_name)
        messages = self.gmail.users().messages()
        seen_ids, senders = set(), {}
        labels = {}
        processed = 0
        skipped, problems = set(), []
        page_token, page_tokens, page_ids = None, set(), set()
        report("Searching senders")
        while True:
            page = execute(
                messages.list(
                    userId="me",
                    includeSpamTrash=True,
                    maxResults=1,
                    q=query,
                    **({"pageToken": page_token} if page_token is not None else {}),
                    **({"labelIds": [label_id]} if label_id is not None else {}),
                )
            )
            if not isinstance(page, dict):
                raise SyncError("Incomplete Gmail search response; no changes made.")
            items = page.get("messages", [])
            if not isinstance(items, list) or len(items) > 1:
                raise SyncError("Unexpected Gmail search results; no changes made.")
            if not items:
                if page.get("nextPageToken"):
                    raise SyncError("Empty Gmail search page has more results; no changes made.")
                break
            next_token = page.get("nextPageToken")
            if next_token is not None:
                if not isinstance(next_token, str) or not next_token or next_token in page_tokens:
                    raise SyncError("Invalid or repeated Gmail page token; no changes made.")
                page_tokens.add(next_token)
            item = items[0]
            message_id = item.get("id") if isinstance(item, dict) else None
            if not isinstance(message_id, str) or not message_id:
                raise SyncError("Gmail returned a message without an ID; search aborted.")
            if message_id in page_ids:
                raise SyncError("Gmail repeated a message within pagination; no changes made.")
            page_ids.add(message_id)
            if message_id in skipped:
                if next_token is None:
                    break
                page_token = next_token
                continue
            if message_id in seen_ids:
                raise SyncError(
                    "Gmail repeated a message despite sender exclusions; no changes made."
                )
            seen_ids.add(message_id)
            message = execute(
                messages.get(
                    userId="me", id=message_id, format="metadata", metadataHeaders=["From"]
                )
            )
            if (
                not isinstance(message, dict)
                or message.get("id") != message_id
                or (
                    label_id is not None
                    and (
                        not isinstance(message.get("labelIds"), list)
                        or label_id not in message["labelIds"]
                    )
                )
            ):
                raise SyncError(
                    "A message changed or lost its label during the search; rerun preview."
                )
            payload = message.get("payload")
            headers = payload.get("headers") if isinstance(payload, dict) else None
            processed += 1
            try:
                if not isinstance(headers, list) or any(not isinstance(h, dict) for h in headers):
                    raise SyncError("incomplete From header metadata")
                values = [
                    h.get("value") for h in headers if str(h.get("name", "")).lower() == "from"
                ]
                addresses = parse_from_details(values)
            except SyncError as exc:
                path = save_malformed_message(message, exc)
                detail = (
                    f"Details saved to: {path.resolve()}"
                    if path is not None
                    else "Details could not be saved locally."
                )
                problems.append(f"Skipped message {message_id}: {exc}. {detail}")
                skipped.add(message_id)
                report("Searching senders", processed, len(senders), len(skipped))
                if next_token is None:
                    break
                page_token = next_token
                continue
            discovered = {
                address_key(address): address
                for address, label in reversed(addresses)
                if address_key(address) not in excluded
            }
            if not discovered:
                report("Search stopped", processed, len(senders), len(skipped))
                raise SyncError(
                    "Gmail search returned no new sender despite exclusions; no changes made."
                )
            new = {
                key: address
                for key, address in discovered.items()
                if not any(matches_address_pattern(address, pattern) for pattern in patterns)
            }
            for address, label in addresses:
                key = address_key(address)
                if key in new:
                    labels.setdefault(key, label)
            senders.update(new)
            excluded.update(discovered)
            report("Searching senders", processed, len(senders), len(skipped))
            query = exclusion_query(excluded, search=search)
            page_token, page_tokens, page_ids = None, set(), set()
        report("Search finished", processed, len(senders), len(skipped))
        return Scan(
            processed,
            tuple(senders[key] for key in sorted(senders)),
            problems=tuple(problems),
            labels=tuple(sorted(labels.items())),
        )

    def _read_contact(self, resource, fields):
        """Return a raw Person, or None only for an explicit per-resource not-found."""

        def evidence(reason, **details):
            trace = TRACE.get()
            if trace is not None:
                trace.event(
                    "contact_read_failure", resource_name=resource, reason=reason, **details
                )

        try:
            batch = execute(
                self.people.people().getBatchGet(
                    resourceNames=[resource],
                    personFields=fields,
                    sources=["READ_SOURCE_TYPE_CONTACT"],
                )
            )
        except SyncError:
            evidence("request_failed")
            raise
        responses = batch.get("responses") if isinstance(batch, dict) else None
        if not isinstance(responses, list) or len(responses) != 1:
            evidence(
                "response_count",
                response_count=len(responses) if isinstance(responses, list) else None,
            )
            raise SyncError("Incomplete contact batch response.")
        response = responses[0]
        if not isinstance(response, dict) or response.get("requestedResourceName") != resource:
            evidence("requested_resource_mismatch")
            raise SyncError("Incomplete contact batch response.")
        status = response.get("status", {})
        if not isinstance(status, dict):
            evidence("invalid_status")
            raise SyncError("Incomplete contact batch response.")
        code, http = status.get("code", 0), response.get("httpStatusCode", 200)
        if not isinstance(code, int) or not isinstance(http, int):
            evidence("invalid_status_codes")
            raise SyncError("Incomplete contact batch response.")
        if code in {0, 5} and http in {200, 404} and (code == 5 or http == 404):
            return None
        if code != 0 or http != 200:
            evidence("per_resource_status", status_code=code, http_status=http)
            raise SyncError(
                "Contact could not be read completely; check its URL and authorized account."
            )
        person = response.get("person")
        if not isinstance(person, dict) or person.get("resourceName") != resource:
            evidence("person_resource_mismatch")
            raise SyncError("Incomplete contact response.")
        return person

    def get_contact(self, resource: str, fields: str = CONTACT_FIELDS) -> dict:
        person = self._read_contact(resource, fields)
        if person is None:
            if (trace := TRACE.get()) is not None:
                trace.event("contact_read_failure", resource_name=resource, reason="not_found")
            raise ContactNotFound(
                "Contact could not be read completely; check its URL and authorized account."
            )
        try:
            validate_contact(person)
        except SyncError as exc:
            if (trace := TRACE.get()) is not None:
                trace.event(
                    "contact_read_failure",
                    resource_name=resource,
                    reason="contact_validation",
                    detail=str(exc),
                )
            raise
        return person

    def remove_contact(self, person):
        """Recheck, delete once, and independently verify saved-contact absence.

        deleteContact has no etag precondition: the final read/write race cannot be eliminated.
        A missing precheck is a no-op; arbitrary read errors never count as deletion evidence.
        """
        resource = person["resourceName"]
        latest = self._read_contact(resource, CONTACT_FIELDS)
        if latest is None:
            return False
        try:
            validate_contact(latest)
            if contact_source(latest) != contact_source(person) or latest != person:
                raise SyncError("Contact changed since preview.")
        except SyncError as exc:
            raise ContactFailure(
                "Contact changed since preview; not removed. Rerun preview."
            ) from exc
        result = self.write(
            self.people.people().deleteContact(resourceName=resource), operation="deletion"
        )
        try:
            if result != {}:
                raise SyncError("Unexpected deletion response.")
            saved = self._read_contact(resource, "metadata")
            if saved is not None:
                metadata = saved.get("metadata")
                sources = metadata.get("sources") if isinstance(metadata, dict) else None
                if (
                    not isinstance(sources, list)
                    or not sources
                    or any(
                        not isinstance(source, dict)
                        or source.get("type") not in ("CONTACT", "PROFILE", "DOMAIN_PROFILE")
                        or not source.get("id")
                        for source in sources
                    )
                ):
                    raise SyncError("Incomplete deletion verification response.")
                if any(source["type"] == "CONTACT" for source in sources):
                    raise ContactVerificationFailure(
                        "Saved contact is still present after deletion."
                    )
        except ContactVerificationFailure:
            raise
        except SyncError as exc:
            raise WriteUnverified(
                "Deletion was submitted but could not be verified; inspect Google Contacts Trash before retrying."
            ) from exc
        return True

    def apply(self, plan: Plan) -> bool:
        if not plan.additions:
            return False
        body = update_body(plan)
        return self.apply_email_change(plan.person, body, lambda saved: verify_saved(plan, saved))

    def apply_email_change(self, person, body, verify):
        return self.apply_field_change(person, body, verify, "emailAddresses")

    def apply_field_change(self, person, body, verify, field):
        """Conflict protection, a single-field write, and two-stage verification."""
        latest = self.get_contact(person["resourceName"])
        # A second read catches changes during preview generation; source etag also
        # protects the interval between this read and the PATCH on Google's side.
        if contact_source(latest) != contact_source(person) or json.dumps(
            latest.get(field, []), sort_keys=True
        ) != json.dumps(person.get(field, []), sort_keys=True):
            raise ContactFailure("Contact changed since preview; no update made. Rerun preview.")
        result = self.write(
            self.people.people().updateContact(
                resourceName=person["resourceName"],
                updatePersonFields=field,
                personFields=CONTACT_FIELDS,
                sources=["READ_SOURCE_TYPE_CONTACT"],
                body=body,
            ),
        )
        stage = "update response"
        saved = result
        try:
            verify(result)
            stage = "independent readback"
            # Resource names can change when a contact links to a profile.
            saved = None
            saved = self.get_contact(result["resourceName"])
            verify(saved)
        except SyncError as exc:
            if field == "emailAddresses":
                save_verification_error(
                    exc,
                    stage=stage,
                    person=person,
                    expected=body.get("emailAddresses", []),
                    saved=saved,
                )
            error = (
                ContactVerificationFailure
                if isinstance(exc, ContactVerificationFailure)
                else WriteUnverified
            )
            raise error(
                f"Update was submitted but verification failed ({stage}): {exc}\n"
                "Inspect a new preview."
            ) from exc
        return True

    def duplicate(self, plan):
        schemas = self.people._rootDesc["schemas"]
        photo = download_photo(plan.photo_url) if plan.photo_url else None
        latest = self.get_contact(plan.person["resourceName"], READ_FIELDS)
        if latest != plan.person:
            raise SyncError("Contact changed since preview; no copy created. Rerun preview.")
        for membership in plan.body.get("memberships", []):
            resource = membership["contactGroupMembership"]["contactGroupResourceName"]
            group = execute(self.people.contactGroups().get(resourceName=resource))
            if group.get("groupType") != "USER_CONTACT_GROUP" and resource not in {
                "contactGroups/myContacts",
                "contactGroups/starred",
            }:
                raise SyncError(
                    "Contact has a system group Google cannot copy; no contact created."
                )
        try:
            result = self.write(
                self.people.people().createContact(
                    body=plan.body, personFields=READ_FIELDS, sources=["READ_SOURCE_TYPE_CONTACT"]
                ),
                operation="creation",
            )
        except WriteUnverified as exc:
            raise WriteUnverified(
                "Contact creation outcome is unknown. Inspect Google Contacts before retrying; "
                "another attempt may create another copy."
            ) from exc
        except SyncError as exc:
            raise SyncError(f"Contact creation failed: {exc}") from exc
        location = "Google Contacts"
        try:
            validate_contact(result)
            source = contact_source(result)
            if source["id"] == contact_source(plan.person)["id"]:
                raise SyncError(
                    "Creation returned the original contact; stopped before photo write."
                )
            resource = result["resourceName"]
            # The source ID and person ID are different identifiers. Use the
            # returned person resource for a /person/ link, without converting IDs.
            location = "https://contacts.google.com/person/" + resource.removeprefix("people/")
            if photo:
                self.write(
                    self.people.people().updateContactPhoto(
                        resourceName=resource,
                        body={
                            "photoBytes": base64.b64encode(photo).decode(),
                            "personFields": READ_FIELDS,
                            "sources": ["READ_SOURCE_TYPE_CONTACT"],
                        },
                    ),
                )
            saved = self.get_contact(resource, READ_FIELDS)
            if contact_source(saved)["id"] != source["id"]:
                raise SyncError("The saved contact identity changed during verification.")
            verify_duplicate(plan, saved, schemas)
        except (SyncError, KeyError, TypeError, ValueError) as exc:
            raise WriteUnverified(
                f"A copy was submitted but is not fully verified: {location}. "
                f"{exc} Inspect it before retrying; another attempt creates another copy."
            ) from exc
        return location

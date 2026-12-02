"""Pure From/To/Cc discovery contracts; no network calls or contact write plans."""

import re
from dataclasses import asdict, dataclass
from email import policy
from email.parser import HeaderParser

from .address_inputs import address_pattern_input, bare_address, matches_address_pattern
from .core import address_key
from .errors import SyncError
from .sender_criteria import extract_search_criteria

HEADERS = ("From", "To", "Cc")


@dataclass(frozen=True)
class DiscoverySettings:
    """An immutable effective-input snapshot, not paths to changing input files."""

    account: str
    own_addresses: tuple[str, ...]
    query: str | None = None
    label_id: str | None = None
    label_name: str | None = None
    exclusions: tuple[str, ...] = ()
    exclude_other: bool = False

    def __post_init__(self):
        if (self.query is None) == (self.label_id is None):
            raise SyncError("Discovery needs exactly one Gmail query or resolved label ID.")
        for value in (self.query, self.label_id, self.label_name):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise SyncError("Discovery source settings must not be blank.")
        if not isinstance(self.exclude_other, bool):
            raise SyncError("Invalid discovery exclusion mode.")
        account = address_key(bare_address(self.account))
        own = tuple(sorted({address_key(bare_address(x)) for x in self.own_addresses}))
        if account not in own:
            raise SyncError("The verified account must be among its sending identities.")
        excluded = tuple(sorted({address_key(address_pattern_input(x)) for x in self.exclusions}))
        object.__setattr__(self, "account", account)
        object.__setattr__(self, "own_addresses", own)
        object.__setattr__(self, "exclusions", excluded)
        self.criteria()  # Fail unsupported exclusion criteria before beginning discovery.

    def criteria(self):
        if not self.exclude_other:
            return None
        try:
            criteria = extract_search_criteria(self.query, fields=("from", "to", "cc"), strict=True)
        except ValueError as exc:
            raise SyncError(
                "--exclude-other has unsupported address criteria; use explicit exclusions."
            ) from exc
        if not criteria:
            raise SyncError(
                "--exclude-other requires positive from:/to:/cc: addresses or domains in a query."
            )
        return criteria

    def accepts(self, address):
        key = address_key(address)
        if key in self.own_addresses or any(
            matches_address_pattern(key, x) for x in self.exclusions
        ):
            return False
        criteria = self.criteria()
        return criteria is None or criteria.matches(key)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise SyncError("Invalid scan settings.")
        try:
            return cls(**value)
        except (TypeError, ValueError, AttributeError) as exc:
            raise SyncError("Invalid scan settings.") from exc


def sending_identity(response):
    """Verify sendAs shape and select the primary account, not a token filename or alias."""
    rows = response.get("sendAs") if isinstance(response, dict) else None
    if not isinstance(rows, list) or not rows or any(not isinstance(x, dict) for x in rows):
        raise SyncError("Incomplete Gmail sending identities.")
    primary = [x for x in rows if x.get("isPrimary") is True]
    if len(primary) != 1:
        raise SyncError("Expected one primary Gmail sending identity.")
    try:
        own = tuple(sorted({address_key(bare_address(x["sendAsEmail"])) for x in rows}))
        account = address_key(bare_address(primary[0]["sendAsEmail"]))
    except (KeyError, TypeError, AttributeError) as exc:
        raise SyncError("Incomplete Gmail sending identities.") from exc
    return account, own


def parse_header(field, value):
    if not isinstance(value, str):
        raise ValueError("Header is not text")
    value = re.sub(r"\r?\n[ \t]+", " ", value)
    if any(ord(c) < 32 and c != "\t" or ord(c) == 127 for c in value):
        raise ValueError("Header contains controls")
    try:
        header = HeaderParser(policy=policy.default).parsestr(f"{field}: {value}\n\n")[field]
        if header.defects or (field == "From" and not header.addresses):
            raise ValueError("Malformed header")
        result = []
        for entry in header.addresses:
            address = bare_address(entry.addr_spec)
            if any(ord(c) < 32 or ord(c) == 127 for c in entry.display_name):
                raise ValueError("Name contains controls")
            name = " ".join(entry.display_name.split())
            result.append((address, "" if address_key(name) == address_key(address) else name))
        return result
    except (SyncError, IndexError, AttributeError) as exc:
        raise ValueError("Malformed header") from exc


def extract_participants(message, expected_id, settings):
    """Return one observation per address/message and explicit header omission warnings.

    Wire-shape failures leave the message pending. Malformed individual fields are omitted
    wholly while other fields survive. Never persist bodies, raw headers, or subjects.
    """
    if not isinstance(message, dict) or message.get("id") != expected_id:
        raise SyncError("Message metadata identity is missing or differs from the requested ID.")
    payload = message.get("payload")
    headers = payload.get("headers") if isinstance(payload, dict) else None
    if not isinstance(headers, list) or any(
        not isinstance(x, dict) or not isinstance(x.get("name"), str) for x in headers
    ):
        raise SyncError("Incomplete message metadata; leave it pending for resume.")
    observations, warnings = {}, []
    for field in HEADERS:
        values = [x.get("value") for x in headers if x["name"].casefold() == field.casefold()]
        if not values and field != "From":
            continue
        try:
            if len(values) != 1:
                raise ValueError("Missing or repeated header")
            entries = parse_header(field, values[0])
        except ValueError:
            warnings.append(f"{field}: missing, repeated, or malformed; omitted")
            continue
        for address, name in entries:
            if not settings.accepts(address):
                continue
            key = address_key(address)
            item = observations.setdefault(key, {"email": address, "names": [], "headers": []})
            if name and name.casefold() not in {x.casefold() for x in item["names"]}:
                item["names"].append(name)
            if field not in item["headers"]:
                item["headers"].append(field)
    return list(observations.values()), warnings

"""Phone edit inputs: formatting-insensitive identity, explicit extensions, star patterns."""

import re
from fnmatch import fnmatchcase

from .address_inputs import split_entry
from .errors import SyncError
from .phone_edit import duplicate_phones, phone_identity


def pattern_key(value):
    # Use the same whole-number alphabet as phone_key, with * as the only wildcard.
    extension = re.search(r"(?:ext\.?|x|#|;ext=)\s*([0-9*]+)\s*$", value, re.I)
    base = value[: extension.start()] if extension else value
    if not re.fullmatch(r"\+?[0-9* ()./-]+", base):
        raise SyncError("expected a phone number or * pattern; other wildcards are unsupported")
    digits = re.sub(r"[^0-9*]", "", base)
    if not digits:
        raise SyncError("expected a phone number or * pattern")
    return digits + ("x" + extension[1] if extension else "")


def phone_inputs(values, paths, *, remove=False):
    option = "--remove" if remove else "--add"
    lines = [(value, f"{option} #{i}") for i, value in enumerate(values, 1)]
    for path in paths:
        path = path.expanduser()
        try:
            content = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise SyncError(f"Could not read phone file {path}: {exc}") from exc
        lines.extend(
            (line.strip(), f"{path}:{i}")
            for i, line in enumerate(content.splitlines(), 1)
            if line.strip() and not line.lstrip().startswith("#")
        )
    result = {}
    for line, origin in lines:
        value, label = split_entry(line)
        try:
            if any(ord(c) < 32 or ord(c) == 127 for c in value + label):
                raise SyncError("control characters are not supported")
            if remove and label:
                raise SyncError("removal takes a number or pattern, without a label")
            if "*" in value:
                if not remove:
                    raise SyncError("wildcards are only supported for removal")
                key = pattern_key(value)
            else:
                key = phone_identity({"value": value})
                if key is None:
                    raise SyncError("expected a phone number, optionally with an extension")
            if key in result and result[key][1].casefold() != label.casefold():
                raise SyncError(f"conflicting incoming labels for {value}; correct the inputs")
            result.setdefault(key, (value, label, origin))
        except SyncError as exc:
            raise SyncError(f"{origin}: {exc}") from exc
    if not result:
        raise SyncError("No phone inputs supplied.")
    return list(result.values())


def resolved_phone_key(value, entries):
    """Use a saved spelling's known canonical identity, never infer its country."""
    key = phone_identity({"value": value})
    if key is None:
        raise SyncError("Expected a supported phone number.")
    identities = set()
    for entry in entries:
        identity = phone_identity(entry)
        if identity is None:
            continue
        raw = phone_identity({"value": entry["value"]})
        if identity == key or (raw == key and identity[1] == key[1]):
            identities.add(identity)
    if len(identities) > 1:
        raise SyncError(
            f"Phone {value!r} matches different saved canonical numbers; "
            "use the complete international number and extension."
        )
    return next(iter(identities), key)


def resolved_phone_inputs(inputs, entries):
    """Coalesce input aliases before choices; never plan two edits to one saved group."""
    result = {}
    for value, label, origin in inputs:
        key = resolved_phone_key(value, entries)
        if key in result and result[key][1].casefold() != label.casefold():
            raise SyncError(
                f"Conflicting incoming labels for saved phone {value}: "
                f"{result[key][2]} and {origin}; correct the inputs before retrying."
            )
        result.setdefault(key, (value, label, origin))
    return result


def removal_candidates(entries, args):
    if args.duplicates:
        candidates, kept = duplicate_phones(entries)
        return candidates, kept, []
    candidates, missing = set(), []
    for value, _, _ in args.entries:
        pattern = pattern_key(value) if "*" in value else None
        key = resolved_phone_key(value, entries) if pattern is None else None
        found = []
        for i, entry in enumerate(entries):
            identity = phone_identity(entry)
            if identity is None:
                continue
            normalized = identity[0] + ("x" + identity[1] if identity[1] else "")
            if (pattern is None and identity == key) or (
                pattern is not None and fnmatchcase(normalized, pattern)
            ):
                found.append(i)
        if not found:
            missing.append(value)
        candidates.update(found)
    return sorted(candidates), [], missing

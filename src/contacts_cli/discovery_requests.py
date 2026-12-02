"""Metadata-only request builders shared by discovery and its isolated live probe.

No calls are executed here. Query and label shapes passed bounded live probes
before their integration into the discovery-only CLI.
"""

from .errors import SyncError

PAGE_FIELDS = "messages(id),nextPageToken,resultSizeEstimate"
MESSAGE_FIELDS = "id,payload(headers(name,value))"
SEND_AS_FIELDS = "sendAs(sendAsEmail,isPrimary)"


def page_request(gmail, settings, token=None, *, page_size=100):
    if type(page_size) is not int or not 1 <= page_size <= 100:
        raise SyncError("Discovery page size must be between 1 and 100.")
    source = (
        {"q": settings.query} if settings.query is not None else {"labelIds": [settings.label_id]}
    )
    if token is not None:
        source["pageToken"] = token
    return (
        gmail.users()
        .messages()
        .list(
            userId="me", maxResults=page_size, includeSpamTrash=True, fields=PAGE_FIELDS, **source
        )
    )


def message_request(gmail, message_id):
    return (
        gmail.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="metadata",
            metadataHeaders=["From", "To", "Cc"],
            fields=MESSAGE_FIELDS,
        )
    )


def sending_request(gmail):
    return gmail.users().settings().sendAs().list(userId="me", fields=SEND_AS_FIELDS)


def labels_request(gmail):
    return gmail.users().labels().list(userId="me", fields="labels(id,name)")


def exact_label(response, name):
    rows = response.get("labels") if isinstance(response, dict) else None
    if not isinstance(rows, list) or any(not isinstance(x, dict) for x in rows):
        raise SyncError("Incomplete Gmail label response.")
    matches = [x for x in rows if x.get("name") == name]
    if len(matches) != 1 or not isinstance(matches[0].get("id"), str) or not matches[0]["id"]:
        raise SyncError(
            "Gmail label must match exactly one existing label with this exact spelling."
        )
    return matches[0]["id"]

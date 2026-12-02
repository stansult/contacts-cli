"""Small deterministic discovery source; does not evaluate arbitrary Gmail queries."""

import json
from collections import deque
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httplib2

from contacts_cli.discovery_requests import MESSAGE_FIELDS, PAGE_FIELDS, SEND_AS_FIELDS
from contacts_cli.participant_discovery import InvalidPageToken, MissingMessage


def load_discovery_fixture():
    return json.loads(
        Path(__file__).with_name("fixtures").joinpath("participant-discovery.json").read_text()
    )


class FakeParticipantSource:
    def __init__(self):
        self.data = load_discovery_fixture()
        self.account = self.data["account"]
        self.pages = self.data["pages"]
        self.messages = self.data["messages"]
        self.calls = []
        self.failures = {}

    def _fail(self, operation, key):
        failures = self.failures.setdefault((operation, key), deque())
        if failures:
            raise failures.popleft()

    def list_page(self, settings, page_token):
        self.calls.append(("page", page_token, settings.query, settings.label_id))
        self._fail("page", page_token)
        if (page_token or "") not in self.pages:
            raise InvalidPageToken("Synthetic expired token")
        return deepcopy(self.pages[page_token or ""])

    def read_message(self, message_id):
        self.calls.append(("message", message_id))
        self._fail("message", message_id)
        if message_id not in self.messages:
            raise MissingMessage("Synthetic disappeared message")
        return deepcopy(self.messages[message_id])


class FakeDiscoveryHTTP:
    """Validate the actual discovery-document-built read requests at the HTTP boundary."""

    def __init__(self):
        self.source = FakeParticipantSource()
        self.calls = []

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        assert method == "GET" and body is None
        self.calls.append(uri)
        url, data = urlsplit(uri), None
        params = parse_qs(url.query)
        path = unquote(url.path)
        if path.endswith("/settings/sendAs"):
            assert params["fields"] == [SEND_AS_FIELDS]
            data = {
                "sendAs": [
                    {"sendAsEmail": a, "isPrimary": a == self.source.account}
                    for a in self.source.data["own_addresses"]
                ]
            }
        elif path.endswith("/labels"):
            assert params["fields"] == ["labels(id,name)"]
            data = {"labels": [{"id": "Label_1", "name": "Example/People"}]}
        elif path.endswith("/messages"):
            assert params["fields"] == [PAGE_FIELDS]
            assert params["includeSpamTrash"] == ["true"]
            assert 1 <= int(params["maxResults"][0]) <= 100
            assert params.get("q") == [self.source.data["query"]] or params.get("labelIds") == [
                "Label_1"
            ]
            data = self.source.pages[params.get("pageToken", [""])[0]]
        elif "/messages/" in path:
            assert params["fields"] == [MESSAGE_FIELDS]
            assert params["format"] == ["metadata"]
            assert params["metadataHeaders"] == ["From", "To", "Cc"]
            data = self.source.messages[path.rsplit("/", 1)[1]]
        else:
            raise AssertionError(f"Unexpected endpoint {path}")
        return httplib2.Response({"status": "200"}), json.dumps(data).encode()

    def close(self):
        pass

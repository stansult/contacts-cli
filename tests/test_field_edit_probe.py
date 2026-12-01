"""The opt-in probe confines every mutation and cleanup to its new synthetic contact."""

import json
from copy import deepcopy
from urllib.parse import urlsplit

import httplib2
import pytest

from contacts_cli.errors import SyncError
from scripts.probes import field_edit


@pytest.fixture
def probe_api(api, server, monkeypatch):
    original = server.request

    def request(uri, method="GET", **kwargs):
        if method == "DELETE":
            resource = urlsplit(uri).path.removeprefix("/v1/").removesuffix(":deleteContact")
            assert resource != server.person["resourceName"]
            status = 200 if server.created.pop(resource, None) is not None else 404
            return httplib2.Response({"status": str(status)}), b"{}"
        return original(uri, method, **kwargs)

    monkeypatch.setattr(server, "request", request)
    return api


def test_cleanup_fixture_deletes_only_created_resource(probe_api, server):
    server.created["people/c999"] = {"resourceName": "people/c999"}
    url = "https://people.googleapis.com/v1/people/c999:deleteContact"
    response, _ = server.request(url, "DELETE")
    assert response.status == 200
    assert "people/c999" not in server.created
    response, _ = server.request(url, "DELETE")
    assert response.status == 404
    with pytest.raises(AssertionError):
        server.request(
            "https://people.googleapis.com/v1/" + server.person["resourceName"] + ":deleteContact",
            "DELETE",
        )


def test_preview_never_connects(monkeypatch, capsys):
    monkeypatch.setattr(field_edit, "connect", lambda *_: pytest.fail("preview connected"))
    assert field_edit.main([]) == 0
    assert "Preview only" in capsys.readouterr().out


def test_probe_clears_only_test_fields_and_cleans_new_contact(probe_api, server):
    original = deepcopy(server.person)
    calls = []

    def perform(stage, request):
        calls.append((stage, request))
        return request.execute(num_retries=0)

    field_edit.run_probe(probe_api, perform, "test-marker")
    assert server.person == original
    assert [stage for stage, _ in calls] == [
        "create",
        "read-created",
        "replace-fields",
        "read-replaced",
        "clear-fields",
        "read-cleared",
        "delete-synthetic-contact",
    ]
    clear = json.loads(calls[4][1].body)
    assert set(clear) == {*field_edit.FIELDS, "resourceName", "metadata"}
    assert all(clear[field] == [] for field in field_edit.FIELDS)
    assert "emailAddresses" not in clear
    assert clear["resourceName"] != original["resourceName"]
    assert clear["resourceName"] in calls[-1][1].uri


def test_known_resource_is_cleaned_after_probe_failure(probe_api):
    stages = []

    def perform(stage, request):
        stages.append(stage)
        if stage == "replace-fields":
            raise TimeoutError("synthetic timeout")
        return request.execute(num_retries=0)

    with pytest.raises(TimeoutError, match="synthetic timeout"):
        field_edit.run_probe(probe_api, perform, "test-marker")
    assert stages[-1] == "delete-synthetic-contact"
    assert "clear-fields" not in stages


def test_unknown_creation_outcome_is_not_retried_or_deleted(probe_api):
    stages = []

    def perform(stage, request):
        stages.append(stage)
        raise TimeoutError("creation outcome unknown")

    with pytest.raises(TimeoutError):
        field_edit.run_probe(probe_api, perform, "test-marker")
    assert stages == ["create"]


def test_custom_field_probe_preview_never_connects(monkeypatch, capsys):
    monkeypatch.setattr(field_edit, "connect", lambda *_: pytest.fail("preview connected"))
    assert field_edit.main(["--custom-fields"]) == 0
    assert "nine fields, including custom fields" in capsys.readouterr().out


def test_custom_field_probe_mixed_mask_and_preservation(probe_api, server):
    original = deepcopy(server.person)
    calls = []

    def perform(stage, request):
        calls.append((stage, request))
        return request.execute(num_retries=0)

    field_edit.run_probe(probe_api, perform, "custom-test", custom_fields=True)
    assert server.person == original
    assert not server.created
    replacement = json.loads(calls[2][1].body)
    assert replacement["userDefined"] == [
        {"key": "Status", "value": "Active"},
        {"key": "status", "value": "active"},
        {"key": "Created", "value": "Ordinary user data"},
    ]
    from urllib.parse import parse_qs

    for _, request in (calls[2], calls[4]):
        mask = parse_qs(urlsplit(request.uri).query)["updatePersonFields"][0]
        assert set(mask.split(",")) == {*field_edit.FIELDS, "userDefined"}
    assert json.loads(calls[4][1].body)["userDefined"] == []
    assert "emailAddresses" not in replacement


def test_custom_probe_detects_retained_custom_field(probe_api, server):
    def perform(stage, request):
        if stage == "clear-fields":
            body = json.loads(request.body)
            body["userDefined"] = [{"key": "Unexpected", "value": "Retained"}]
            request.body = json.dumps(body)
        return request.execute(num_retries=0)

    with pytest.raises(AssertionError, match="Fields not cleared.*userDefined"):
        field_edit.run_probe(probe_api, perform, "custom-test", custom_fields=True)
    assert not server.created


def test_email_probe_preview_never_connects(monkeypatch, capsys):
    monkeypatch.setattr(field_edit, "connect", lambda *_: pytest.fail("preview connected"))
    assert field_edit.main(["--email-fields", "--custom-fields"]) == 0
    assert "email" in capsys.readouterr().out


def test_email_probe_mixed_mask_and_unrelated_phone(probe_api, server):
    from urllib.parse import parse_qs

    before = deepcopy(server.person)
    calls = []

    def perform(stage, request):
        calls.append((stage, request))
        return request.execute(num_retries=0)

    field_edit.run_probe(probe_api, perform, "email-test", custom_fields=True, email_fields=True)
    assert server.person == before and not server.created
    created = json.loads(calls[0][1].body)
    assert created["phoneNumbers"] == [{"value": "+12025550142", "type": "work"}]
    replacement = json.loads(calls[2][1].body)
    assert len(replacement["emailAddresses"]) == 3
    assert replacement["emailAddresses"][0] == replacement["emailAddresses"][1]
    assert replacement["emailAddresses"][2]["displayName"] == "Synthetic display name"
    for _, request in (calls[2], calls[4]):
        mask = parse_qs(urlsplit(request.uri).query)["updatePersonFields"][0]
        assert set(mask.split(",")) == {*field_edit.FIELDS, "userDefined", "emailAddresses"}
        assert "phoneNumbers" not in json.loads(request.body)
    assert json.loads(calls[4][1].body)["emailAddresses"] == []


@pytest.mark.parametrize("fault", ["email", "phone"])
def test_email_probe_rejects_corruption_and_cleans_up(probe_api, server, fault):
    def perform(stage, request):
        if stage == "replace-fields":
            body = json.loads(request.body)
            if fault == "email":
                body["emailAddresses"].pop()
            else:
                # Model an unrelated-field corruption independently of the requested mask.
                resource = body["resourceName"]
                server.created[resource]["phoneNumbers"] = []
            request.body = json.dumps(body)
        return request.execute(num_retries=0)

    with pytest.raises((AssertionError, SyncError)) as error:
        field_edit.run_probe(probe_api, perform, "email-fault", email_fields=True)
    assert "phone" in str(error.value).lower() or "email" in str(error.value).lower()
    assert not server.created


def test_phone_probe_preview_never_connects(monkeypatch, capsys):
    monkeypatch.setattr(field_edit, "connect", lambda *_: pytest.fail("preview connected"))
    assert field_edit.main(["--phone-fields", "--email-fields", "--custom-fields"]) == 0
    text = capsys.readouterr().out
    assert "phones" in text and "external ID" in text


def test_phone_probe_mixed_mask_preserves_unrelated_field(probe_api, server):
    from urllib.parse import parse_qs

    before = deepcopy(server.person)
    calls = []

    def perform(stage, request):
        calls.append((stage, request))
        return request.execute(num_retries=0)

    field_edit.run_probe(
        probe_api, perform, "phone-test", custom_fields=True, email_fields=True, phone_fields=True
    )
    assert server.person == before and not server.created
    assert len(calls) == 7
    created = json.loads(calls[0][1].body)
    assert created["externalIds"] == [{"value": "synthetic-field-probe", "type": "account"}]
    replacement = json.loads(calls[2][1].body)
    phones = replacement["phoneNumbers"]
    assert len(phones) == 4 and phones[1] == phones[2]
    assert phones[0]["value"] == "+1 202-555-0142"
    assert "42" in phones[1]["value"] and "43" in phones[3]["value"]
    for _, request in (calls[2], calls[4]):
        mask = parse_qs(urlsplit(request.uri).query)["updatePersonFields"][0]
        assert set(mask.split(",")) == {
            *field_edit.FIELDS,
            "userDefined",
            "emailAddresses",
            "phoneNumbers",
        }
        assert "externalIds" not in json.loads(request.body)
    assert json.loads(calls[4][1].body)["phoneNumbers"] == []


@pytest.mark.parametrize(
    "fault", ["duplicate", "extension", "label", "format", "sentinel", "clear"]
)
def test_phone_probe_detects_corruption_and_cleans_up(probe_api, server, fault):
    def perform(stage, request):
        response = request.execute(num_retries=0)
        if stage == "read-replaced":
            person = response["responses"][0]["person"]
            if fault == "duplicate":
                person["phoneNumbers"].pop(2)
            elif fault == "extension":
                person["phoneNumbers"][-1]["value"] = "+1 202-555-0142 ext. 44"
            elif fault == "label":
                person["phoneNumbers"][0]["type"] = "wrong"
            elif fault == "format":
                person["phoneNumbers"][0]["value"] = "+12025550142"
            elif fault == "sentinel":
                person["externalIds"] = []
        if stage == "read-cleared" and fault == "clear":
            response["responses"][0]["person"]["phoneNumbers"] = [{"value": "+12025550142"}]
        return response

    with pytest.raises((AssertionError, SyncError)):
        field_edit.run_probe(
            probe_api,
            perform,
            "phone-fault",
            custom_fields=True,
            email_fields=True,
            phone_fields=True,
        )
    assert not server.created


def test_phone_probe_fixture_preserves_counts_extensions_and_unmasked_external_id(server):
    from .test_fixture_contract import fetch

    phones = [
        {"value": "+1 202-555-0142 ext. 42", "type": "office"},
        {"value": "+1 202-555-0142 ext. 42", "type": "office"},
        {"value": "+1 202-555-0142 ext. 43", "type": "support"},
    ]
    server.person["externalIds"] = [{"value": "synthetic-field-probe", "type": "account"}]
    body = {"metadata": deepcopy(server.person["metadata"]), "phoneNumbers": phones, "urls": []}
    path = "/v1/people/c123:updateContact?updatePersonFields=phoneNumbers,urls"
    assert fetch(server, path, "PATCH", body)[0] == 200
    assert server.person["phoneNumbers"] == phones
    assert server.person["externalIds"] == [{"value": "synthetic-field-probe", "type": "account"}]
    body = {"metadata": deepcopy(server.person["metadata"]), "phoneNumbers": [], "urls": []}
    assert fetch(server, path, "PATCH", body)[0] == 200
    assert server.person["phoneNumbers"] == []
    assert server.person["externalIds"] == [{"value": "synthetic-field-probe", "type": "account"}]

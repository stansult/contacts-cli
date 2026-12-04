"""Intentional cross-stage combinations, through the CLI and strict fake services."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from tests.test_collect_contact import discovery_api as fixture_discovery_api
from tests.test_collection_saving import collection as fixture_collection
from tests.test_collection_saving import outcomes, run, saved_scan

collection = fixture_collection
discovery_api = fixture_discovery_api
CASES = json.loads(
    Path(__file__).with_name("fixtures").joinpath("collection-review-paths.json").read_text()
)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_cross_stage_review(case, collection, monkeypatch, tmp_path):
    _, server, http = collection
    server.person["organizations"] = [{"name": "Model Company", "location": "West"}]
    server.person["biographies"] = []
    server.person["userDefined"] = []
    before = deepcopy(server.person)
    store, scan = saved_scan(
        http, "Alice Example <alice@example.com>, Bob Example <bob@example.com>"
    )
    options = []
    if case["shared_file"]:
        path = tmp_path / "shared.json"
        path.write_text(json.dumps({"organizations": [{"name": "File Company"}]}))
        options = ["--shared-file", str(path)]
    code, text = run(monkeypatch, scan, case["answers"], *options)
    assert code == 0, text
    assert server.writes == 0 and not server.created and server.person == before
    assert not outcomes(store, scan, http)
    assert "\n\n\n" not in text
    for expected in case["expected_text"]:
        assert expected in text
    if case["shared_file"]:
        assert "Reading model contact" not in text
        assert text.count("Shared information for 2 proposed contacts") == 3
    if case["id"] == "model-scope-backtrack-combine":
        assert text.count("Reading model contact") == 1

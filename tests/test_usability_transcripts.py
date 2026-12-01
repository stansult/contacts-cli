"""Representative offline interactions: assertions always run; transcript export is opt-in."""

import json
import os
import shlex
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest

from contacts_cli import cli, output, progress

from .transcript_capture import Answers, TranscriptStream, save_capture

SCENARIOS = json.loads((Path(__file__).parent / "fixtures/usability-scenarios.json").read_text())
CASES = [
    pytest.param(case, geometry, id=f"{case['id']}-{geometry[0]}x{geometry[1]}")
    for case in SCENARIOS
    for geometry in case.get("geometries", [[100, 25]])
]


@pytest.mark.parametrize("case,geometry", CASES)
def test_usability_scenario(api, server, monkeypatch, tmp_path, request, case, geometry):
    # Reuse the independently contract-tested transport, with no authorizer or real token.
    people = []
    for i in range(case["count"]):
        person = deepcopy(server.person)
        person["resourceName"] = f"people/c{1000 + i}"
        person["metadata"]["sources"][0]["id"] = str(1000 + i)
        person["emailAddresses"] = [{"value": f"review-{i + 1}@example.com"}]
        for field in (
            "urls",
            "names",
            "organizations",
            "addresses",
            "biographies",
            "birthdays",
            "events",
            "nicknames",
        ):
            person.pop(field, None)
        person["names"] = [{"givenName": "Review", "familyName": f"Person {i + 1:02}"}]
        person.update(deepcopy(case["saved"]))
        server.created[person["resourceName"]] = person
        people.append(person)
    original = deepcopy(people)
    server.reject_write = case.get("reject_write", False)
    targets = tmp_path / "targets.txt"
    targets.write_text("\n".join(p["resourceName"] for p in people))
    input_file = tmp_path / "input.json"
    input_file.write_text(json.dumps(case["edits"], indent=2))
    args = [case.get("command", "add-field"), "--contact-file", str(targets)]
    args += ["--clear", case["clear"]] if "clear" in case else ["--file", str(input_file)]
    stream = TranscriptStream()
    answers = Answers(stream, case["answers"])
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *a: api)
    for name in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, name, stream)
    monkeypatch.setattr("builtins.input", answers)
    monkeypatch.setattr(
        "contacts_cli.list_view.shutil.get_terminal_size", lambda **_: os.terminal_size(geometry)
    )
    monkeypatch.setattr(
        output, "local_now", lambda: datetime.fromisoformat("2000-01-01T12:00:00+00:00")
    )
    # Keep actual progress rendering, but suppress its nondeterministic background thread.
    original_init = progress.StageProgress.__init__

    def init(stage, *a, **kw):
        kw["background"] = False
        original_init(stage, *a, **kw)

    monkeypatch.setattr(progress.StageProgress, "__init__", init)
    command = "./contacts-cli " + shlex.join(args).replace(str(tmp_path), "<fixtures>")
    stream.write(command + "\n")
    metadata = {
        "scenario": case["id"],
        "description": case["description"],
        "geometry": geometry,
        "command": command,
        "input": case["edits"],
        "before": original,
        "expected": case["expected"],
        "status": "failed",
    }
    try:
        result = cli.main(args)
        metadata["exit"] = result
        answers.assert_finished()
        assert result == case["expected"].get("exit", 0)
        assert server.writes == case["expected"]["writes"]
        for number, (before, after) in enumerate(zip(original, people, strict=True), 1):
            expected = deepcopy(before)
            expected.update(deepcopy(case["expected"].get("fields", {})))
            expected.update(deepcopy(case["expected"].get("overrides", {}).get(str(number), {})))

            # Etags are server-managed; every actual contact field must match the expected result.
            def clean(p):
                return {k: v for k, v in p.items() if k not in {"etag", "metadata"}}

            assert clean(after) == clean(expected)
        metadata["status"] = "passed"
    finally:
        metadata.update(after=deepcopy(people), writes=server.writes, answers=answers.used)
        save_capture(
            request.config.getoption("--transcript-dir"),
            f"{case['id']}-{geometry[0]}x{geometry[1]}",
            stream.getvalue().replace(str(tmp_path), "<fixtures>"),
            metadata,
        )

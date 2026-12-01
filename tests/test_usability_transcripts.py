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
from scripts.review_transcripts import CATALOGS

from .transcript_capture import Answers, TranscriptStream, save_capture, screen_text

SCENARIOS = [
    case
    for catalog in CATALOGS
    for case in json.loads((Path(__file__).parent / "fixtures" / catalog).read_text())
]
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
        person["names"] = [
            {
                "givenName": "Review",
                "familyName": f"Person {i + 1:02}",
                "displayName": f"Review Person {i + 1:02}",
            }
        ]
        person.update(deepcopy(case["saved"]))
        person.update(deepcopy(case.get("saved_overrides", {}).get(str(i + 1), {})))
        server.created[person["resourceName"]] = person
        people.append(person)
    server.groups.update(deepcopy(case.get("groups", {})))
    original_groups = deepcopy(server.groups)
    original_account_contact = deepcopy(server.person)
    original = deepcopy(people)
    server.reject_write = case.get("reject_write", False)
    server.reject_write_resources = {
        people[number - 1]["resourceName"] for number in case.get("reject_contacts", [])
    }
    targets = tmp_path / "targets.txt"
    targets.write_text("\n".join(p["resourceName"] for p in people))
    input_file = tmp_path / "input.json"
    input_file.write_text(json.dumps(case.get("edits", {}), indent=2))
    args = [case.get("command", "add-field")]
    if not case.get("account"):
        args += ["--contact-file", str(targets)]
    if "args" in case:
        args += case["args"]
    else:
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
        "input": case.get("edits", case.get("args")),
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
        assert server.groups == case["expected"].get("groups", original_groups)
        assert server.person == original_account_contact
        assert server.deleted == {
            people[n - 1]["resourceName"] for n in case["expected"].get("deleted", [])
        }
        text = screen_text(stream.getvalue())
        for phrase in case["expected"].get("contains", []):
            assert phrase in text
        for phrase, count in case["expected"].get("occurrences", {}).items():
            assert text.count(phrase) == count, (phrase, text.count(phrase), count)
        for phrase in case["expected"].get("absent", []):
            assert phrase not in text
        for number, (before, after) in enumerate(zip(original, people, strict=True), 1):
            expected = deepcopy(before)
            expected.update(deepcopy(case["expected"].get("fields", {})))
            expected.update(deepcopy(case["expected"].get("overrides", {}).get(str(number), {})))

            # Etags are server-managed; every actual contact field must match the expected result.
            def clean(p):
                return {k: v for k, v in p.items() if k not in {"etag", "metadata"}}

            assert clean(after) == clean(expected)
        if case.get("rerun"):
            before_rerun = deepcopy(people)
            writes = server.writes
            stream.write("\n# Repeat the successful command\n" + command + "\n")
            assert cli.main(args) == 0
            answers.assert_finished()
            assert server.writes == writes
            assert people == before_rerun
            metadata["rerun"] = "unchanged; no writes or prompts"
        metadata["status"] = "passed"
    finally:
        metadata.update(
            after=deepcopy(people),
            deleted=sorted(server.deleted),
            writes=server.writes,
            answers=answers.used,
        )
        save_capture(
            request.config.getoption("--transcript-dir"),
            f"{case['id']}-{geometry[0]}x{geometry[1]}",
            stream.getvalue().replace(str(tmp_path), "<fixtures>"),
            metadata,
        )

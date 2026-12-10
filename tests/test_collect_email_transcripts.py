"""Command discovery and complete sender-collection interactions, entirely offline."""

import json
import shlex
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest

from contacts_cli import cli, output, progress
from scripts.review_transcripts import COLLECTION_CATALOG
from tests.transcript_capture import Answers, TranscriptStream, save_capture, screen_text

CATALOG = Path(__file__).parent / "fixtures" / COLLECTION_CATALOG
CASES = [
    pytest.param(case, geometry, id=f"{case['id']}-{geometry[0]}x{geometry[1]}")
    for case in json.loads(CATALOG.read_text())
    for geometry in case.get("geometries", [[90, 24]])
]


@pytest.mark.parametrize("case,geometry", CASES)
def test_collect_email_transcript(api, server, monkeypatch, tmp_path, request, case, geometry):
    if case.get("malformed"):
        server.mailbox["messages"] = server.mailbox["messages"][:1]
        server.mailbox["messages"][0]["payload"]["headers"][0]["value"] = "broken"
    if case.get("empty"):
        server.mailbox["messages"] = []
    if case.get("query"):
        server.search_results[case["query"]] = {"m2", "m4"}
    if case.get("long"):
        template = deepcopy(server.mailbox["messages"][1])
        server.mailbox["messages"] = []
        for n in range(1, 13):
            message = deepcopy(template)
            message["id"] = f"long{n}"
            message["payload"]["headers"][0]["value"] = f"sender{n:02}@example.com"
            server.mailbox["messages"].append(message)
    if case.get("fault"):
        setattr(server, case["fault"], True)
    interrupted = []
    if case.get("interrupt"):
        original_request = server.request

        def interrupt(uri, *a, **kw):
            if "/messages/" in uri:
                interrupted.append(uri)
                raise KeyboardInterrupt
            return original_request(uri, *a, **kw)

        monkeypatch.setattr(server, "request", interrupt)
    before = deepcopy(server.person)
    stream = TranscriptStream()
    if case.get("redirected"):
        stream.isatty = lambda: False
    script = case["answers"]
    if case.get("long") and geometry[1] >= 24:
        script = ["v", "1,12", "y"]
    answers = Answers(stream, script)
    monkeypatch.setattr(sys, "argv", ["contacts-cli"])
    for name in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, name, stream)
    monkeypatch.setattr("builtins.input", answers)

    def connect(*args):
        assert not case.get("local"), "Help/argument errors must not authorize"
        return api

    monkeypatch.setattr(cli, "connect_with_authorization", connect)
    monkeypatch.setenv("COLUMNS", str(geometry[0]))
    monkeypatch.setenv("LINES", str(geometry[1]))
    monkeypatch.setattr(
        output, "local_now", lambda: datetime.fromisoformat("2000-01-01T12:00:00+00:00")
    )
    original_init = progress.StageProgress.__init__

    def init(stage, *a, **kw):
        kw["background"] = False
        original_init(stage, *a, **kw)

    monkeypatch.setattr(progress.StageProgress, "__init__", init)
    command = "./contacts-cli " + shlex.join(case["args"])
    stream.write(command + "\n")
    metadata = dict(
        scenario=case["id"],
        description=case["description"],
        geometry=geometry,
        command=command,
        input=case,
        before=before,
        status="failed",
    )
    try:
        try:
            code = cli.main(case["args"])
        except SystemExit as exc:
            code = exc.code
        metadata["exit"] = code
        assert code == case.get("exit", 0)
        answers.assert_finished()
        added = case.get("added", [])
        assert server.writes == bool(added)
        assert (
            server.person["emailAddresses"][: len(before["emailAddresses"])]
            == before["emailAddresses"]
        )
        assert [
            e["value"] for e in server.person["emailAddresses"][len(before["emailAddresses"]) :]
        ] == added
        assert {
            k: v
            for k, v in server.person.items()
            if k not in ("emailAddresses", "metadata", "etag")
        } == {k: v for k, v in before.items() if k not in ("emailAddresses", "metadata", "etag")}
        if case.get("local"):
            assert not server.calls
        if case.get("interrupt"):
            assert len(interrupted) == 1
            assert not any(call[0] == "PATCH" for call in server.calls)
        if case.get("rerun"):
            saved = deepcopy(server.person)
            stream.write("\n# Repeat the successful command\n" + command + "\n")
            assert cli.main(case["args"]) == 0
            answers.assert_finished()
            assert server.person == saved and server.writes == 1
        text = screen_text(stream.getvalue())
        for phrase in case.get("contains", []):
            assert phrase in text
        for phrase in case.get("absent", []):
            assert phrase not in text
        metadata["status"] = "passed"
    finally:
        metadata.update(after=deepcopy(server.person), writes=server.writes, answers=answers.used)
        save_capture(
            request.config.getoption("--transcript-dir"),
            f"{case['id']}-{geometry[0]}x{geometry[1]}",
            stream.getvalue().replace(str(tmp_path), "<fixtures>"),
            metadata,
        )


def test_failure_fixture_contract_distinguishes_rejection_from_readback_failure(server):
    from tests.test_fixture_contract import fetch

    before = deepcopy(server.person)
    write_path = "/v1/people/c123:updateContact?updatePersonFields=emailAddresses"
    read_path = (
        "/v1/people:batchGet?resourceNames=people/c123&personFields=emailAddresses"
        "&sources=READ_SOURCE_TYPE_CONTACT"
    )
    body = {
        "metadata": {"sources": [{"etag": "source-v1"}]},
        "emailAddresses": before["emailAddresses"] + [{"value": "fixture@example.com"}],
    }
    server.reject_write = True
    assert fetch(server, write_path, "PATCH", body)[0] == 400
    assert server.writes == 0 and server.person == before
    server.reject_write = False
    server.fail_verification = True
    assert fetch(server, read_path)[0] == 200
    assert fetch(server, write_path, "PATCH", body)[0] == 200
    assert server.writes == 1 and server.person["emailAddresses"] == body["emailAddresses"]
    assert fetch(server, read_path)[0] == 403


def test_collection_argument_hint_does_not_leak_to_other_commands(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect_with_authorization", lambda *_: pytest.fail("authorization"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["duplicate"])
    assert exc.value.code == 2
    assert "Message source:" not in capsys.readouterr().err


@pytest.mark.parametrize("launcher", [["/tmp/tool directory/contacts-cli"], ["contacts-cli"]])
def test_usage_example_uses_runnable_quoted_invocation(monkeypatch, launcher):
    monkeypatch.setattr("contacts_cli.collect_contact.command_invocation", lambda: launcher)
    example = cli.collection_usage().split("Example: ", 1)[1]
    assert shlex.split(example) == launcher + [
        "collect-email",
        "--search",
        "Jane Example",
        "--contact",
        "Jane Example",
    ]

"""Generate a fresh, ignored collection of synthetic CLI usability transcripts."""

import hashlib
import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = (
    "usability-scenarios.json",
    "usability-email-phone.json",
    "usability-label-custom.json",
    "usability-contact-removal.json",
    "usability-field-custom.json",
    "usability-field-email.json",
    "usability-field-phone.json",
    "usability-contact-all.json",
    "usability-inline-fields.json",
)
COLLECTION_CATALOG = "usability-collect-email.json"


def revision():
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    # Include untracked source files too; the fingerprint identifies the tested local state.
    files = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.split(b"\0")
    digest = hashlib.sha256()
    for filename in sorted(set(files) - {b""}):
        path = ROOT / filename.decode()
        if path.is_file():
            digest.update(filename + b"\0" + path.read_bytes() + b"\0")
    return {"commit": head, "dirty": bool(status), "source_sha256": digest.hexdigest()}


def build_index(folder, result, evidence):
    rows = []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text())
        if "scenario" not in data:
            continue
        rows.append(
            f"| [{path.stem}]({path.stem}.txt) | {data['description']} | {data['status']} | {data.get('exit', 'exception')} | {data['writes']} |"
        )
    summary = {
        **evidence,
        "pytest_exit": result,
        "transcripts": len(rows),
        "generated_utc": datetime.now(UTC).isoformat(),
    }
    (folder / "manifest.json").write_text(json.dumps(summary, indent=2) + "\n")
    (folder / "INDEX.md").write_text(
        "# Synthetic usability transcripts\n\n"
        + f"Commit: `{evidence['commit']}`; local changes: {evidence['dirty']}.\n\n"
        + f"Pytest exit: {result}. Passing assertions establish scenario outcomes, not usability approval.\n\n"
        + "All data and writes are synthetic. Wall timestamps are fixed; durations are real test timings.\n"
        + "Text resolves carriage-return redraws; raw output is retained in `.raw.txt`.\n"
        + "JSON files contain inputs, expected outcomes, answers, and before/after contacts.\n"
        + "`<fixtures>` paths identify temporary test inputs, not runnable live-account commands.\n\n"
        + "| Transcript | Scenario | Assertions | Exit | Fake writes |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(rows)
        + "\n"
    )


def main():
    parent = ROOT / ".contacts-cli" / "transcripts"
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(
        tempfile.mkdtemp(prefix=datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-"), dir=parent)
    )
    evidence = revision()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_usability_transcripts.py",
            "tests/test_collect_email_transcripts.py",
            "--transcript-dir",
            str(folder),
            "-q",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    (folder / "pytest.log").write_text(result.stdout + result.stderr)
    scenarios = [
        case
        for catalog in (*CATALOGS, COLLECTION_CATALOG)
        for case in json.loads((ROOT / "tests/fixtures" / catalog).read_text())
    ]
    expected = sum(len(case.get("geometries", [[100, 25]])) for case in scenarios)
    captured = [json.loads(path.read_text()) for path in folder.glob("*.json")]
    complete = len(captured) == expected and all(row.get("status") == "passed" for row in captured)
    code = result.returncode or (0 if complete else 1)
    evidence["expected_transcripts"] = expected
    build_index(folder, code, evidence)
    print(f"Transcripts: {folder / 'INDEX.md'}")
    print(f"Scenario checks: {'passed' if code == 0 else 'FAILED; inspect pytest.log'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())

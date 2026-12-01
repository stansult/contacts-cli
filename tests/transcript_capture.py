"""Capture real CLI output and scripted terminal answers, without live services."""

import io
import json
from pathlib import Path


class TranscriptStream(io.StringIO):
    def isatty(self):
        return True


def screen_text(raw):
    """Resolve carriage-return overwrites; retain blank lines and all finished output.

    This is deliberately not an ANSI terminal emulator. Raw output is retained separately.
    """
    lines, line, cursor = [], [], 0
    for char in raw:
        if char == "\r":
            cursor = 0
        elif char == "\n":
            lines.append("".join(line).rstrip())
            line, cursor = [], 0
        else:
            if cursor < len(line):
                line[cursor] = char
            else:
                line.append(char)
            cursor += 1
    if line:
        lines.append("".join(line).rstrip())
    return "\n".join(lines) + "\n"


class Answers:
    """Fail on unexpected prompts or unused answers, rather than silently choosing defaults."""

    def __init__(self, stream, answers):
        self.stream = stream
        self.pending = list(answers)
        self.paging = False
        self.used = []

    def __call__(self):
        if self.paging:
            prompt = screen_text(self.stream.getvalue()).splitlines()[-1]
            assert "return:" in prompt, f"Expected pager prompt, got {prompt!r}"
            last = "Enter/q: return:" in prompt
            value = "" if last else "n"
            self.paging = not last
        else:
            assert self.pending, "Unexpected extra prompt; add an explicit scenario answer"
            value = self.pending.pop(0)
            if value == {"pages": "all"}:
                self.paging, value = True, "p"
        self.used.append(value)
        if value == {"eof": True}:
            self.stream.write("<EOF>\n")
            raise EOFError
        self.stream.write(value + "\n")
        return value

    def assert_finished(self):
        assert not self.pending and not self.paging, "Scenario ended with unused answers"


def save_capture(directory, name, raw, metadata):
    if directory is None:
        return
    destination = Path(directory)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"{name}.raw.txt").write_text(raw, encoding="utf-8")
    (destination / f"{name}.txt").write_text(screen_text(raw), encoding="utf-8")
    (destination / f"{name}.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

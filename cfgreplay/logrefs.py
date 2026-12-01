"""Stable, numbered references for captured test logs (L01, L02, ...).

Log text is always treated as data: it is never executed and never trusted to
change behaviour. Numbering is 1-based over the exact captured bytes so a
reference like ``L12`` always points at the same line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MAX_LOG_LINES = 400
MAX_LINE_CHARS = 500

_ERROR_LINE = re.compile(r"^(?:\w[\w.]*(?:Error|Exception|Warning)): .+")
_PYTEST_FAILED = re.compile(r"^FAILED\s+(\S+?)(?:\s+-\s+(.*))?$")
_PYTEST_SUMMARY = re.compile(r"^=+ (.*?) =+$")
_TRACEBACK_EXC = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Interrupt|Warning))(?::\s*(.*))?$")


@dataclass(frozen=True)
class LogLine:
    ref: str
    number: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"ref": self.ref, "number": self.number, "text": self.text}


@dataclass(frozen=True)
class LogDoc:
    raw: str
    lines: list[LogLine]       # truncated view actually shown / fed to the model
    total_lines: int
    failed_tests: tuple[str, ...]
    error_lines: tuple[str, ...]   # refs of lines that look like failure evidence
    summary_line: str | None
    truncated: bool

    def line_map(self) -> dict[str, str]:
        return {line.ref: line.text for line in self.lines}

    def refs(self) -> list[str]:
        return [line.ref for line in self.lines]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_lines": self.total_lines,
            "truncated": self.truncated,
            "failed_tests": list(self.failed_tests),
            "error_line_refs": list(self.error_lines),
            "summary_line": self.summary_line,
            "lines": [line.to_dict() for line in self.lines],
        }


def make_ref(number: int) -> str:
    return f"L{number}"


def parse_log(raw: str | None) -> LogDoc:
    raw = raw or ""
    all_lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if all_lines and all_lines[-1] == "":
        all_lines.pop()
    total = len(all_lines)
    shown = all_lines[:MAX_LOG_LINES]
    lines = [
        LogLine(ref=make_ref(i), number=i, text=text[:MAX_LINE_CHARS])
        for i, text in enumerate(shown, start=1)
    ]
    failed: list[str] = []
    errors: list[str] = []
    summary: str | None = None
    in_traceback = False
    for line in lines:
        stripped = line.text.strip()
        if stripped.startswith("Traceback (most recent call last)"):
            in_traceback = True
            continue
        failed_match = _PYTEST_FAILED.match(stripped)
        if failed_match:
            failed.append(failed_match.group(1))
            continue
        summary_match = _PYTEST_SUMMARY.match(stripped)
        if summary_match and ("passed" in summary_match.group(1) or "failed" in summary_match.group(1)
                              or "error" in summary_match.group(1).lower()):
            summary = stripped
            continue
        looks_like_error = False
        if stripped.startswith("E ") or stripped.startswith("E\t"):
            looks_like_error = True
        elif _ERROR_LINE.match(stripped) or (in_traceback and _TRACEBACK_EXC.match(stripped)):
            looks_like_error = True
        elif "TypeError" in stripped or "AttributeError" in stripped or "ImportError" in stripped \
                or "ModuleNotFoundError" in stripped or "error:" in stripped.lower()[:20]:
            looks_like_error = True
        if looks_like_error:
            errors.append(line.ref)
        if stripped and not stripped.startswith("E ") and in_traceback and _TRACEBACK_EXC.match(stripped):
            in_traceback = False
    return LogDoc(
        raw=raw,
        lines=lines,
        total_lines=total,
        failed_tests=tuple(dict.fromkeys(failed)),
        error_lines=tuple(errors),
        summary_line=summary,
        truncated=total > MAX_LOG_LINES,
    )


def render_numbered(doc: LogDoc) -> str:
    return "\n".join(f"{line.ref}  {line.text}" for line in doc.lines)

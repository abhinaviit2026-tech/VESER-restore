"""Convert raw errors into structured, reusable lessons.

A small catalog of common error signatures (module-not-found, syntax error,
port-in-use, etc.) gives an instant heuristic diagnosis with no LLM call
required; unrecognized errors fall back to a generic lesson shell that the
self-repair loop / a human can fill in once the real cause is known.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import ErrorLesson


@dataclass
class ErrorPattern:
    name: str
    pattern: str
    likely_cause: str


_CATALOG = [
    ErrorPattern(
        "module_not_found",
        r"ModuleNotFoundError: No module named ['\"]([\w.]+)['\"]",
        "The active Python interpreter/venv is missing package {0!r}. "
        "Check the active venv, `pip install {0}`, and add it to requirements.txt if needed.",
    ),
    ErrorPattern(
        "import_error",
        r"ImportError: cannot import name ['\"]([\w.]+)['\"]",
        "{0!r} is not exported from the module it's imported from — likely a version "
        "mismatch, a circular import, or a typo in the import path.",
    ),
    ErrorPattern(
        "port_in_use",
        r"(?:Address already in use|EADDRINUSE).*?(\d{2,5})?",
        "Something else is already listening on the target port. Free the port or use "
        "a different one.",
    ),
    ErrorPattern(
        "syntax_error",
        r"SyntaxError: (.+)",
        "Invalid Python syntax: {0}. Check the referenced line for a typo, missing "
        "colon/parenthesis, or bad indentation.",
    ),
    ErrorPattern(
        "indentation_error",
        r"IndentationError: (.+)",
        "Inconsistent indentation ({0}). Check for mixed tabs/spaces or a misaligned block.",
    ),
    ErrorPattern(
        "attribute_error",
        r"AttributeError: ['\"]?([\w.]+)['\"]? object has no attribute ['\"]([\w.]+)['\"]",
        "{0} has no attribute {1!r} — likely a typo, an outdated API, or the object "
        "wasn't initialized as expected.",
    ),
    ErrorPattern(
        "type_error",
        r"TypeError: (.+)",
        "Type mismatch: {0}. Check argument types/counts at the call site.",
    ),
    ErrorPattern(
        "file_not_found",
        r"FileNotFoundError: .*?['\"]([^'\"]+)['\"]",
        "Path {0!r} does not exist at runtime — check the working directory and that "
        "the file is created/present before this step runs.",
    ),
    ErrorPattern(
        "permission_error",
        r"PermissionError: (.+)",
        "Permission denied ({0}). The process may lack rights to the file/port, or "
        "another process is holding a lock on it.",
    ),
    ErrorPattern(
        "assertion_error",
        r"AssertionError(?::\s*(.+))?",
        "A test/assertion failed{0}. Compare expected vs actual to find what changed.",
    ),
    ErrorPattern(
        "connection_error",
        r"(?:ConnectionRefusedError|ConnectionError): (.+)",
        "Could not reach a network service ({0}) — check it's running and the "
        "host/port/URL is correct.",
    ),
]

_COMPILED = [(p, re.compile(p.pattern)) for p in _CATALOG]


def classify_error(error_text: str) -> tuple[str, str]:
    """Return (signature, likely_cause) for a raw error string.

    Falls back to a generic signature/cause when nothing in the catalog matches.
    """
    text = (error_text or "").strip()
    for pattern, rx in _COMPILED:
        m = rx.search(text)
        if m:
            groups = [g for g in m.groups() if g is not None]
            try:
                cause = pattern.likely_cause.format(*groups)
            except (IndexError, KeyError):
                cause = pattern.likely_cause
            return pattern.name, cause
    first_line = text.splitlines()[0] if text else "unknown error"
    return "unclassified", f"Unrecognized error ({first_line[:120]}); needs manual root-cause analysis."


def build_error_lesson(
    error_text: str,
    file_involved: str = "",
    fix_attempted: str = "",
    fix_worked: bool = False,
    final_solution: str = "",
) -> ErrorLesson:
    signature, cause = classify_error(error_text)
    return ErrorLesson(
        error_signature=signature,
        exact_error=error_text.strip()[:2000],
        likely_cause=cause,
        file_involved=file_involved,
        fix_attempted=fix_attempted,
        fix_worked=fix_worked,
        final_solution=final_solution,
    )

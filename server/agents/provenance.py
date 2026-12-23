"""Number-provenance guard. OWNER: Person B.

The Briefer must never write raw numbers. It writes binding tokens like {{tc_0142.arrival.p50}}.
`check_provenance` rejects any numeric literal outside a token; `render_brief` fills tokens from
stored tool outputs and fails loudly if a token cannot be resolved.
"""
from __future__ import annotations

import re
from typing import Any

TOKEN_RE = re.compile(r"\{\{\s*(tc_[A-Za-z0-9_]+)\.([A-Za-z0-9_.]+)\s*\}\}")
LIST_MARKER_RE = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+", re.MULTILINE)
NUMBER_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*%?")


def check_provenance(brief: str) -> list[str]:
    """Return unbound numeric literals found in `brief` (empty list == pass)."""
    stripped = TOKEN_RE.sub(" ", brief)
    stripped = LIST_MARKER_RE.sub("", stripped)  # allow ordered-list numbering
    return NUMBER_RE.findall(stripped)


def _resolve(obj: Any, path: str) -> Any:
    cur = obj
    parts = path.split(".")
    if parts and parts[0] == "result" and isinstance(cur, dict) and "result" not in cur:
        parts = parts[1:]
    for part in parts:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            raise KeyError(f"cannot resolve '{part}' in path '{path}'")
    return cur


def render_brief(brief: str, tool_outputs: dict[str, Any]) -> str:
    """Replace {{tc_x.path}} tokens with values from tool_outputs[tc_x]."""
    unbound = check_provenance(brief)
    if unbound:
        raise ValueError(f"unbound numeric literals in brief: {unbound}")

    def sub(m: re.Match) -> str:
        tc_id, path = m.group(1), m.group(2)
        if tc_id not in tool_outputs:
            raise KeyError(f"unknown tool_call_id: {tc_id}")
        return str(_resolve(tool_outputs[tc_id], path))

    return TOKEN_RE.sub(sub, brief)

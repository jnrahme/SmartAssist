"""Pause the shell command a person just rejected.

A thumbs-down remembers a lesson, and it also asks before that same command
runs again. The hold matches the command's leading tokens, so extra flags on
a later call still match, and a different subcommand does not. Saying
"go ahead" (or `smartassist holds release`) clears it. Hard denies from the
gate engine still win, because those are checked first.
"""

from __future__ import annotations

import re
import shlex
import time
from pathlib import Path
from typing import Any

from smartassist.config import locked_update_json

HOLD_TTL_SECONDS = 24 * 60 * 60
RECENT_COMMAND_SECONDS = 30 * 60
SIGNATURE_LIMIT = 3
_RELEASE_RE = re.compile(
    r"^(?:go ahead|continue|proceed|resume|unblock)\b",
    re.IGNORECASE,
)
_SKIP_PROGRAMS = {"cd", "pushd", "popd", "export", "true", ":"}


def holds_path(storage: Path) -> Path:
    return Path(storage) / "command_holds.json"


def is_release_message(text: str) -> bool:
    return _RELEASE_RE.match(str(text or "").strip()) is not None


def command_tokens(command: str) -> list[str]:
    """Leading tokens of the last real program in a shell command."""
    segments = [segment.strip() for segment in re.split(r"(?:&&|\|\||;|\n)", command or "") if segment.strip()]
    chosen: list[str] = []
    for segment in segments:
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError:
            tokens = segment.split()
        if not tokens:
            continue
        program = Path(tokens[0]).name.lower()
        if program in _SKIP_PROGRAMS:
            continue
        chosen = tokens[:SIGNATURE_LIMIT]
    return chosen


def command_signature(command: str) -> str:
    return " ".join(command_tokens(command)).lower()


def command_matches_hold(command: str, signature: str) -> bool:
    held = signature.split()
    if not held:
        return False
    tokens = [token.lower() for token in command_tokens(command)]
    return tokens[: len(held)] == held


def record_recent_command(storage: Path, command: str, *, session_id: str = "", now: float | None = None) -> None:
    signature = command_signature(command)
    if not signature:
        return
    moment = time.time() if now is None else now

    def _update(current: dict[str, Any] | None) -> dict[str, Any]:
        state = _normalize(current)
        state["recent"] = {
            "signature": signature,
            "command": str(command).strip(),
            "session_id": session_id or "",
            "at": moment,
        }
        return state

    locked_update_json(holds_path(storage), _update, default=_empty())


def place_hold_from_recent(
    storage: Path,
    *,
    reason: str = "",
    session_id: str = "",
    now: float | None = None,
) -> dict[str, Any] | None:
    """Hold the command recorded in this project, if it is still recent."""
    moment = time.time() if now is None else now
    placed: dict[str, Any] | None = None

    def _update(current: dict[str, Any] | None) -> dict[str, Any]:
        nonlocal placed
        state = _normalize(current)
        recent = state.get("recent") or {}
        signature = str(recent.get("signature") or "")
        recorded_at = float(recent.get("at") or 0)
        if not signature or moment - recorded_at > RECENT_COMMAND_SECONDS:
            return state
        if session_id and recent.get("session_id") and recent.get("session_id") != session_id:
            return state
        hold = {
            "signature": signature,
            "command": recent.get("command") or signature,
            "reason": str(reason or "").strip()[:240],
            "session_id": session_id or recent.get("session_id") or "",
            "at": moment,
        }
        state["holds"] = [item for item in state["holds"] if item.get("signature") != signature]
        state["holds"].append(hold)
        placed = hold
        return state

    locked_update_json(holds_path(storage), _update, default=_empty())
    return placed


def matching_hold(storage: Path, command: str, *, now: float | None = None) -> dict[str, Any] | None:
    moment = time.time() if now is None else now
    state = _read(storage)
    for hold in reversed(state["holds"]):
        recorded_at = float(hold.get("at") or 0)
        if moment - recorded_at > HOLD_TTL_SECONDS:
            continue
        if command_matches_hold(command, str(hold.get("signature") or "")):
            return hold
    return None


def list_holds(storage: Path, *, now: float | None = None) -> list[dict[str, Any]]:
    moment = time.time() if now is None else now
    state = _read(storage)
    return [
        hold
        for hold in state["holds"]
        if moment - float(hold.get("at") or 0) <= HOLD_TTL_SECONDS
    ]


def release_holds(storage: Path) -> int:
    removed = 0

    def _update(current: dict[str, Any] | None) -> dict[str, Any]:
        nonlocal removed
        state = _normalize(current)
        removed = len(state["holds"])
        state["holds"] = []
        return state

    locked_update_json(holds_path(storage), _update, default=_empty())
    return removed


def _empty() -> dict[str, Any]:
    return {"recent": None, "holds": []}


def _normalize(current: dict[str, Any] | None) -> dict[str, Any]:
    state = _empty()
    if not isinstance(current, dict):
        return state
    recent = current.get("recent")
    if isinstance(recent, dict):
        state["recent"] = recent
    holds = current.get("holds")
    if isinstance(holds, list):
        state["holds"] = [item for item in holds if isinstance(item, dict)]
    return state


def _read(storage: Path) -> dict[str, Any]:
    path = holds_path(storage)
    if not path.exists():
        return _empty()
    try:
        import json

        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return _empty()
    return _normalize(raw if isinstance(raw, dict) else None)

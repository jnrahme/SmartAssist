"""Install-readiness audit for SmartAssist."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from pathlib import Path

from smartassist.claude_config import get_mcp_status
from smartassist.config import get_data_dir
from smartassist.runtime import resolve_cli_invocation

EXPECTED_HOOKS = {
    "UserPromptSubmit": {"command": "smartassist-prompt-inject", "matcher": None},
    "SessionStart": {"command": "smartassist-session-start", "matcher": "startup"},
    "PreToolUse": {"command": "smartassist-commit-hook", "matcher": "Bash|Edit|Write"},
    "PostToolUse": {"command": "smartassist-show-lessons", "matcher": "mcp__smartassist__rag_search"},
    "SessionEnd": {"command": "smartassist-session-end", "matcher": None},
}


def _is_hook_command(command, expected: str) -> bool:
    """True for the bare script name or an absolute path to it."""
    command = str(command or "").strip()
    return command == expected or (command.startswith("/") and Path(command).name == expected)


def _ok(name: str, detail: str) -> dict:
    return {"name": name, "status": "ok", "detail": detail}


def _warn(name: str, detail: str) -> dict:
    return {"name": name, "status": "warn", "detail": detail}


def _fail(name: str, detail: str) -> dict:
    return {"name": name, "status": "fail", "detail": detail}


def _load_settings(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _collect_hook_status(settings_path: Path) -> dict:
    settings = _load_settings(settings_path)
    hooks = settings.get("hooks", {})

    missing = []
    for event, expected in EXPECTED_HOOKS.items():
        groups = hooks.get(event, [])
        found = False
        for group in groups:
            matcher = group.get("matcher")
            has_command = any(
                _is_hook_command(inner.get("command"), expected["command"])
                for inner in group.get("hooks", [])
            )
            if not has_command:
                continue
            if expected["matcher"] is not None and matcher != expected["matcher"]:
                continue
            found = True
            break
        if not found:
            if expected["matcher"] is None:
                missing.append(f"{event}:{expected['command']}")
            else:
                missing.append(f"{event}:{expected['command']}@{expected['matcher']}")

    if missing:
        return _fail(
            "Hooks",
            "Missing hook registrations: " + ", ".join(missing),
        )

    return _ok("Hooks", f"All {len(EXPECTED_HOOKS)} SmartAssist hooks are registered")


def _command_is_runnable(command: str) -> bool:
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()

    if not parts:
        return False

    executable = parts[0]
    if "/" in executable:
        path = Path(executable).expanduser()
        return path.exists() and os.access(path, os.X_OK)

    return shutil.which(executable) is not None


def _collect_hook_command_status(settings_path: Path) -> dict:
    settings = _load_settings(settings_path)
    hooks = settings.get("hooks", {})

    missing = []
    checked = 0
    for event, expected in EXPECTED_HOOKS.items():
        groups = hooks.get(event, [])
        matched_command = None
        for group in groups:
            matcher = group.get("matcher")
            if expected["matcher"] is not None and matcher != expected["matcher"]:
                continue
            for inner in group.get("hooks", []):
                command = str(inner.get("command") or "").strip()
                if _is_hook_command(command, expected["command"]):
                    matched_command = command
                    break
            if matched_command:
                break

        if matched_command:
            checked += 1
        if matched_command and not _command_is_runnable(matched_command):
            missing.append(f"{event}:{matched_command}")

    if missing:
        return _fail(
            "Hook commands",
            "Registered hook commands are not executable from PATH: " + ", ".join(missing),
        )
    if checked < len(EXPECTED_HOOKS):
        return _warn(
            "Hook commands",
            "Skipped some executability checks because one or more hook registrations are missing",
        )

    return _ok("Hook commands", "All registered SmartAssist hook commands are executable")


def _matcher_includes_bash(matcher) -> bool:
    """True when a PreToolUse matcher can see a Bash tool call.

    An omitted matcher runs for every tool. Claude matchers are regular
    expressions, so ``Bash|Edit|Write`` matches Bash and ``Edit`` does not.
    """
    if matcher is None:
        return True
    text = str(matcher).strip()
    if text in {"", "*"}:
        return True
    try:
        return re.search(text, "Bash") is not None
    except re.error:
        return True


def _pretool_settings_paths() -> list[tuple[str, Path]]:
    """Settings files in the order Claude applies them, without duplicates."""
    home = Path.home()
    cwd = Path.cwd()
    candidates = [
        ("user", home / ".claude" / "settings.json"),
        ("user-local", home / ".claude" / "settings.local.json"),
        ("project", cwd / ".claude" / "settings.json"),
        ("project-local", cwd / ".claude" / "settings.local.json"),
    ]
    seen: set[Path] = set()
    paths: list[tuple[str, Path]] = []
    for source, path in candidates:
        if not path.exists():
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        paths.append((source, path))
    return paths


def pretool_hook_entries() -> list[dict]:
    """PreToolUse command hooks in settings order."""
    entries: list[dict] = []
    for source, path in _pretool_settings_paths():
        groups = _load_settings(path).get("hooks", {}).get("PreToolUse", [])
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher")
            hooks = group.get("hooks", [])
            if not isinstance(hooks, list):
                continue
            for inner in hooks:
                if not isinstance(inner, dict):
                    continue
                command = str(inner.get("command") or "").strip()
                if not command:
                    continue
                entries.append({"source": source, "matcher": matcher, "command": command})
    return entries


def later_pretool_rewriters(entries: list[dict]) -> list[dict]:
    """Hooks that run after SmartAssist and can still change a Bash command.

    PreToolUse hooks can return a replacement command. One that runs after
    ``smartassist-commit-hook`` can swap in a command the gate already allowed.
    """
    smartassist_at = [
        index
        for index, entry in enumerate(entries)
        if _is_hook_command(entry.get("command"), "smartassist-commit-hook")
    ]
    if not smartassist_at:
        return []
    cutoff = smartassist_at[0]
    return [
        entry
        for index, entry in enumerate(entries)
        if index > cutoff
        and not _is_hook_command(entry.get("command"), "smartassist-commit-hook")
        and _matcher_includes_bash(entry.get("matcher"))
    ]


def _collect_pretool_rewriter_status() -> dict:
    later = later_pretool_rewriters(pretool_hook_entries())
    if not later:
        return _ok(
            "PreToolUse order",
            "No later PreToolUse hook can rewrite a Bash command SmartAssist already allowed",
        )
    described = ", ".join(
        f"{entry['command']} ({entry['source']} settings)"
        for entry in later
    )
    return _warn(
        "PreToolUse order",
        "These hooks run after SmartAssist and can replace a Bash command the gate "
        f"already allowed: {described}",
    )


def _collect_data_status() -> dict:
    try:
        data_dir = get_data_dir()
    except RuntimeError as exc:
        return _fail("Project data", str(exc))

    expected = [
        data_dir / "data",
        data_dir / "lancedb",
        data_dir / "data" / "feedback_log.jsonl",
        data_dir / "data" / "reliability_scores.json",
        data_dir / "data" / "vectorization_log.json",
    ]
    missing = [str(path.relative_to(data_dir)) for path in expected if not path.exists()]
    if missing:
        return _fail(
            "Project data",
            f"{data_dir} is missing required paths: {', '.join(missing)}",
        )

    return _ok("Project data", str(data_dir))


def collect_doctor_report() -> dict:
    """Return a SmartAssist install-readiness report for the current environment."""
    checks: list[dict] = []

    try:
        invocation = resolve_cli_invocation(
            prefer_source_checkout=True,
            start_path=Path.cwd(),
        )
        checks.append(
            _ok("CLI", f"{invocation.mode}: {invocation.label}")
        )
    except RuntimeError as exc:
        checks.append(_fail("CLI", str(exc)))

    claude_dir = Path.home() / ".claude"
    if claude_dir.exists():
        checks.append(_ok("Claude config dir", str(claude_dir)))
    else:
        checks.append(
            _fail("Claude config dir", f"{claude_dir} is missing; install Claude Code first")
        )

    mcp_status = get_mcp_status()
    if mcp_status["registered"]:
        detail = f"{mcp_status['server_name']} via {mcp_status['source_label']}"
        if mcp_status["duplicate_sources"]:
            detail += " (duplicate registrations detected)"
            checks.append(_warn("MCP registration", detail))
        else:
            checks.append(_ok("MCP registration", detail))
    else:
        checks.append(
            _fail(
                "MCP registration",
                "SmartAssist is not registered for this project in .mcp.json, "
                "~/.claude.json, or legacy ~/.claude/mcp.json",
            )
        )

    settings_path = claude_dir / "settings.json"
    if settings_path.exists():
        checks.append(_collect_hook_status(settings_path))
        checks.append(_collect_hook_command_status(settings_path))
    else:
        checks.append(
            _fail("Hooks", f"{settings_path} is missing; run 'smartassist setup'")
        )

    checks.append(_collect_pretool_rewriter_status())
    checks.append(_collect_data_status())

    failing = [check for check in checks if check["status"] == "fail"]
    warning = [check for check in checks if check["status"] == "warn"]
    overall_status = "ready"
    if failing:
        overall_status = "fail"
    elif warning:
        overall_status = "warn"

    return {
        "overall_status": overall_status,
        "cwd": str(Path.cwd()),
        "home": os.environ.get("HOME", str(Path.home())),
        "checks": checks,
    }


def report_to_text(report: dict) -> str:
    """Render the doctor report as human-readable text."""
    lines = [
        "SMARTASSIST DOCTOR",
        "Checks Claude Code setup for this project.",
        "Status is ready, ready with warnings, or needs attention.",
        f"Project: {report['cwd']}",
        "",
    ]
    markers = {"ok": "[OK]", "warn": "[!!]", "fail": "[FAIL]"}
    labels = {
        "CLI": "SmartAssist command",
        "Claude config dir": "Claude Code settings",
        "MCP registration": "Agent connection settings",
        "Hooks": "Automatic memory hooks",
        "Hook commands": "Hook commands",
        "PreToolUse order": "Other PreToolUse hooks",
        "Project data": "Project memory",
    }

    for check in report["checks"]:
        name = labels.get(check["name"], check["name"])
        lines.append(f"{markers[check['status']]} {name}: {check['detail']}")

    lines.append("")
    if report["overall_status"] == "ready":
        lines.append("Status: ready")
    elif report["overall_status"] == "warn":
        lines.append("Status: ready with warnings")
    else:
        lines.append("Status: needs attention")

    needs_attention = {
        check["name"] for check in report["checks"] if check["status"] != "ok"
    }
    lines.append("\nNext steps:")
    if "Claude config dir" in needs_attention:
        lines.append("  Install and open Claude Code, then run smartassist setup in this project.")
    if "CLI" in needs_attention or "Hook commands" in needs_attention:
        lines.append("  If SmartAssist is installed with pipx, run pipx ensurepath and reopen your terminal.")
    if needs_attention:
        if "Claude config dir" not in needs_attention:
            lines.append("  Run smartassist setup in this project to refresh its Claude Code configuration.")
        lines.append("  Run smartassist doctor again after fixing the checks above.")
    else:
        lines.append("  Start a new Claude Code session here and approve SmartAssist if asked.")
        lines.append('  Ask: "What project conventions does SmartAssist remember?"')
    lines.append("\nThese checks inspect saved configuration, not a live agent connection.")
    lines.append("For other agents, use smartassist setup-agent --help.")

    return "\n".join(lines) + "\n"

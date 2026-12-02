"""PreToolUse gate engine for SmartAssist.

This module evaluates risky tool actions before execution and returns
deterministic allow/ask/deny decisions for the hook wrapper.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from smartassist.config import get_project_root, get_storage_path, locked_update_json
from smartassist.redact import redact_text

GateAction = Literal["deny", "ask", "warn"]
GateMatcher = Literal[
    "force_push",
    "protected_branch_push",
    "lockfile_reset",
    "sensitive_env_path",
    "sensitive_env_command",
    "git_reset_hard",
    "git_clean_forced",
    "rm_root_or_home",
    "sql_drop_table",
    "cloud_wipe",
    "regex",
]
GateTarget = Literal["command", "path"]

PROTECTED_BRANCHES = ("main", "master", "develop")
LOCKFILE_NAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lock",
    "bun.lockb",
    "npm-shrinkwrap.json",
    "Podfile.lock",
    "Cargo.lock",
    "composer.lock",
    "Gemfile.lock",
}
ENV_TEMPLATE_NAMES = {
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
}
PUSH_OPTIONS_WITH_VALUES = {
    "-u",
    "--set-upstream",
    "--repo",
    "--receive-pack",
    "--exec",
    "--upload-pack",
    "-o",
    "--push-option",
}
SEGMENT_SPLIT_RE = re.compile(r"(?:&&|\|\||;|\n)")
ENV_COMMAND_PATH_RE = re.compile(
    r"""(?<![A-Za-z0-9_./-])((?:\./|/)?(?:[^ '"\t\n]+/)?\.env(?:\.[A-Za-z0-9_.-]+)?)(?![A-Za-z0-9_.-])""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GateRule:
    """Single gate rule definition."""

    id: str
    action: GateAction
    message: str
    matcher: GateMatcher
    tool_names: tuple[str, ...]
    severity: str = "medium"
    target: GateTarget = "command"
    pattern: str | None = None

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> GateRule | None:
        """Parse a project-defined prevention rule.

        Invalid or incomplete rules are ignored so a bad local file does not
        disable the whole gate engine.
        """

        try:
            gate_id = str(raw["id"]).strip()
            action = str(raw["action"]).strip().lower()
            message = str(raw["message"]).strip()
            matcher = str(raw["matcher"]).strip()
        except (KeyError, TypeError, ValueError):
            return None

        if not gate_id or not message:
            return None
        if action not in {"deny", "ask", "warn"}:
            return None
        if matcher not in {
            "force_push",
            "protected_branch_push",
            "lockfile_reset",
            "sensitive_env_path",
            "sensitive_env_command",
            "git_reset_hard",
            "git_clean_forced",
            "rm_root_or_home",
            "sql_drop_table",
            "cloud_wipe",
            "regex",
        }:
            return None

        tool_names_raw = raw.get("tool_names", ["Bash"])
        if not isinstance(tool_names_raw, list) or not tool_names_raw:
            return None
        tool_names = tuple(str(name).strip() for name in tool_names_raw if str(name).strip())
        if not tool_names:
            return None

        target = str(raw.get("target", "command")).strip().lower()
        if target not in {"command", "path"}:
            return None

        pattern = raw.get("pattern")
        if matcher == "regex":
            if not isinstance(pattern, str) or not pattern.strip():
                return None
            try:
                re.compile(pattern)
            except re.error:
                return None
            pattern = pattern.strip()
        else:
            pattern = None

        severity = str(raw.get("severity", "medium")).strip().lower() or "medium"
        return cls(
            id=gate_id,
            action=action,  # type: ignore[arg-type]
            message=message,
            matcher=matcher,  # type: ignore[arg-type]
            tool_names=tool_names,
            severity=severity,
            target=target,  # type: ignore[arg-type]
            pattern=pattern,
        )


@dataclass(frozen=True)
class GateDecision:
    """Decision returned from the gate engine."""

    gate_id: str
    action: GateAction
    message: str
    severity: str


DEFAULT_RULES: tuple[GateRule, ...] = (
    GateRule(
        id="deny-force-push",
        action="deny",
        message="Force pushes are blocked. Use a safer branch-based workflow instead.",
        matcher="force_push",
        tool_names=("Bash",),
        severity="critical",
    ),
    GateRule(
        id="deny-git-reset-hard",
        action="deny",
        message="git reset --hard discards uncommitted work. Commit or stash before resetting.",
        matcher="git_reset_hard",
        tool_names=("Bash",),
        severity="critical",
    ),
    GateRule(
        id="deny-git-clean-forced",
        action="deny",
        message="git clean with force plus directory or ignored-file flags deletes files that are not in git.",
        matcher="git_clean_forced",
        tool_names=("Bash",),
        severity="critical",
    ),
    GateRule(
        id="deny-rm-root-or-home",
        action="deny",
        message="Refusing to recursively delete the filesystem root or the home directory.",
        matcher="rm_root_or_home",
        tool_names=("Bash",),
        severity="critical",
    ),
    GateRule(
        id="deny-sql-drop-table",
        action="deny",
        message="DROP TABLE is blocked. Use a reviewed migration instead of dropping a table from the shell.",
        matcher="sql_drop_table",
        tool_names=("Bash",),
        severity="critical",
    ),
    GateRule(
        id="deny-cloud-wipe",
        action="deny",
        message="This command can destroy cloud or cluster resources. Run it outside the agent after a human review.",
        matcher="cloud_wipe",
        tool_names=("Bash",),
        severity="critical",
    ),
    GateRule(
        id="ask-protected-branch-push",
        action="ask",
        message="Pushing directly to a protected branch needs explicit confirmation.",
        matcher="protected_branch_push",
        tool_names=("Bash",),
        severity="high",
    ),
    GateRule(
        id="ask-lockfile-reset",
        action="ask",
        message="Lockfile resets can hide dependency drift. Confirm before restoring a lockfile from git.",
        matcher="lockfile_reset",
        tool_names=("Bash",),
        severity="high",
    ),
    GateRule(
        id="ask-sensitive-env-edit",
        action="ask",
        message="Editing a real .env file can expose or overwrite secrets. Confirm before proceeding.",
        matcher="sensitive_env_path",
        tool_names=("Edit", "Write"),
        target="path",
        severity="high",
    ),
    GateRule(
        id="ask-sensitive-env-shell-write",
        action="ask",
        message="Shell writes to a real .env file need confirmation because they may change secrets.",
        matcher="sensitive_env_command",
        tool_names=("Bash",),
        severity="high",
    ),
)


def get_prevention_rules_path(storage_path: Path | None = None) -> Path | None:
    """Return the structured prevention-rules file path."""
    storage = _resolve_storage_path(storage_path)
    if storage is None:
        return None
    return storage / "prevention_rules.json"


def get_gate_stats_path(storage_path: Path | None = None) -> Path | None:
    """Return the gate-stats file path."""
    storage = _resolve_storage_path(storage_path)
    if storage is None:
        return None
    return storage / "gate_stats.json"


def load_prevention_rules(storage_path: Path | None = None) -> list[GateRule]:
    """Load structured project-specific prevention rules."""
    rules_path = get_prevention_rules_path(storage_path)
    if rules_path is None or not rules_path.exists():
        return []

    try:
        raw = json.loads(rules_path.read_text())
    except (OSError, json.JSONDecodeError):
        return []

    if isinstance(raw, dict):
        raw_rules = raw.get("rules", [])
    elif isinstance(raw, list):
        raw_rules = raw
    else:
        return []

    if not isinstance(raw_rules, list):
        return []

    parsed: list[GateRule] = []
    for item in raw_rules:
        if not isinstance(item, dict):
            continue
        rule = GateRule.from_mapping(item)
        if rule is not None:
            parsed.append(rule)
    return parsed


def load_gate_stats(storage_path: Path | None = None) -> dict[str, Any]:
    """Load current gate statistics, returning a normalized shape."""
    stats_path = get_gate_stats_path(storage_path)
    if stats_path is None or not stats_path.exists():
        return _empty_gate_stats()
    try:
        raw = json.loads(stats_path.read_text())
    except (OSError, json.JSONDecodeError):
        return _empty_gate_stats()

    stats = _empty_gate_stats()
    if not isinstance(raw, dict):
        return stats

    for key in ("blocked", "asked", "warned", "passed"):
        value = raw.get(key, 0)
        if isinstance(value, int) and value >= 0:
            stats[key] = value

    by_gate = raw.get("by_gate", {})
    if isinstance(by_gate, dict):
        for gate_id, counts in by_gate.items():
            if not isinstance(counts, dict):
                continue
            stats["by_gate"][gate_id] = {
                "deny": int(counts.get("deny", 0) or 0),
                "ask": int(counts.get("ask", 0) or 0),
                "warn": int(counts.get("warn", 0) or 0),
            }

    return stats


def evaluate_pretool_gate(
    tool_name: str,
    tool_input: dict[str, Any] | None,
    *,
    storage_path: Path | None = None,
    project_root: Path | None = None,
) -> GateDecision | None:
    """Evaluate built-in and project-specific rules for one tool action."""
    normalized_tool = str(tool_name or "").strip()
    payload = tool_input if isinstance(tool_input, dict) else {}
    storage = _resolve_storage_path(storage_path)
    rules = [*DEFAULT_RULES, *load_prevention_rules(storage)]

    credential = _credential_decision(normalized_tool, payload)
    if credential is not None:
        if storage is not None:
            record_gate_stat(storage, credential.gate_id, credential.action)
            write_gate_event(storage, credential, normalized_tool, payload)
        return credential

    for rule in rules:
        if normalized_tool not in rule.tool_names:
            continue
        if _matches_rule(rule, payload, project_root=project_root):
            if storage is not None:
                record_gate_stat(storage, rule.id, rule.action)
                write_gate_event(storage, GateDecision(rule.id, rule.action, rule.message, rule.severity), normalized_tool, payload)
            return GateDecision(
                gate_id=rule.id,
                action=rule.action,
                message=rule.message,
                severity=rule.severity,
            )

    if storage is not None and normalized_tool == "Bash":
        hold_decision = _hold_decision(storage, str(payload.get("command") or ""))
        if hold_decision is not None:
            record_gate_stat(storage, hold_decision.gate_id, hold_decision.action)
            write_gate_event(storage, hold_decision, normalized_tool, payload)
            return hold_decision

    if storage is not None:
        record_gate_pass(storage)
    return None


def _hold_decision(storage: Path, command: str) -> GateDecision | None:
    """Ask before a command the person just rejected. Hard rules already returned."""
    if not command.strip():
        return None
    from smartassist.holds import matching_hold

    hold = matching_hold(storage, command)
    if hold is None:
        return None
    reason = str(hold.get("reason") or "the last thumbs-down").strip()
    return GateDecision(
        gate_id="ask-thumbs-down-hold",
        action="ask",
        message=(
            f"This command is paused after a thumbs-down ({reason}). "
            'Say "go ahead" or run `smartassist holds release` to clear it.'
        ),
        severity="high",
    )


def build_pretool_hook_output(decision: GateDecision) -> dict[str, Any]:
    """Render a gate decision into Claude Code's PreToolUse JSON contract."""
    hook_output: dict[str, Any] = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": (
                f"SmartAssist gate [{decision.gate_id}] {decision.action.upper()}: "
                f"{decision.message}"
            ),
        }
    }

    if decision.action in {"deny", "ask"}:
        hook_output["hookSpecificOutput"]["permissionDecision"] = decision.action
        hook_output["hookSpecificOutput"]["permissionDecisionReason"] = (
            f"[SmartAssist:{decision.gate_id}] {decision.message}"
        )

    return hook_output


def write_gate_event(
    storage_path: Path,
    decision: GateDecision,
    tool_name: str,
    tool_input: dict[str, Any] | None,
) -> None:
    """Append a human-readable gate event to the live log for monitoring."""
    payload = tool_input if isinstance(tool_input, dict) else {}
    target = redact_text(
        payload.get("command") or payload.get("file_path") or payload.get("path") or ""
    )
    live_log = storage_path / "rag_live.log"
    lines = [
        "",
        f"{'=' * 60}",
        f"GATE {decision.action.upper()} [{decision.gate_id}]",
        f"Tool: {tool_name}",
        f"Target: {target}",
        f"Reason: {decision.message}",
    ]
    try:
        with open(live_log, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError:
        pass


def record_gate_stat(storage_path: Path, gate_id: str, action: GateAction) -> None:
    """Increment deny/ask/warn counters for a gate."""
    stats_path = storage_path / "gate_stats.json"

    def _update(current: dict[str, Any] | None) -> dict[str, Any]:
        stats = _empty_gate_stats()
        if isinstance(current, dict):
            stats.update({key: current.get(key, stats[key]) for key in ("blocked", "asked", "warned", "passed")})
            by_gate = current.get("by_gate", {})
            if isinstance(by_gate, dict):
                stats["by_gate"].update(by_gate)

        key = {"deny": "blocked", "ask": "asked", "warn": "warned"}[action]
        stats[key] = int(stats.get(key, 0) or 0) + 1
        gate_counts = stats["by_gate"].setdefault(gate_id, {"deny": 0, "ask": 0, "warn": 0})
        gate_counts[action] = int(gate_counts.get(action, 0) or 0) + 1
        return stats

    locked_update_json(stats_path, _update, default=_empty_gate_stats())


def record_gate_pass(storage_path: Path) -> None:
    """Increment the pass-through counter when no rule matched."""
    stats_path = storage_path / "gate_stats.json"

    def _update(current: dict[str, Any] | None) -> dict[str, Any]:
        stats = _empty_gate_stats()
        if isinstance(current, dict):
            stats.update({key: current.get(key, stats[key]) for key in ("blocked", "asked", "warned", "passed")})
            by_gate = current.get("by_gate", {})
            if isinstance(by_gate, dict):
                stats["by_gate"].update(by_gate)
        stats["passed"] = int(stats.get("passed", 0) or 0) + 1
        return stats

    locked_update_json(stats_path, _update, default=_empty_gate_stats())


def _empty_gate_stats() -> dict[str, Any]:
    return {
        "blocked": 0,
        "asked": 0,
        "warned": 0,
        "passed": 0,
        "by_gate": {},
    }


def _resolve_storage_path(storage_path: Path | None) -> Path | None:
    if storage_path is not None:
        return storage_path
    try:
        return get_storage_path()
    except RuntimeError:
        return None


def _matches_rule(rule: GateRule, tool_input: dict[str, Any], *, project_root: Path | None = None) -> bool:
    command = str(tool_input.get("command") or "")
    file_path = str(tool_input.get("file_path") or tool_input.get("path") or "")

    if rule.matcher == "force_push":
        return _is_force_push_command(command)
    if rule.matcher == "git_reset_hard":
        return _command_has(_is_git_reset_hard, command)
    if rule.matcher == "git_clean_forced":
        return _command_has(_is_git_clean_forced, command)
    if rule.matcher == "rm_root_or_home":
        return _command_has(_is_rm_root_or_home, command)
    if rule.matcher == "sql_drop_table":
        return _command_has(_is_sql_drop_table, command)
    if rule.matcher == "cloud_wipe":
        return _command_has(_is_cloud_wipe, command)
    if rule.matcher == "protected_branch_push":
        return _is_protected_branch_push(command, project_root=project_root)
    if rule.matcher == "lockfile_reset":
        return _is_lockfile_reset(command)
    if rule.matcher == "sensitive_env_path":
        return _is_sensitive_env_path(file_path)
    if rule.matcher == "sensitive_env_command":
        return _is_sensitive_env_command(command)
    if rule.matcher == "regex" and rule.pattern:
        target = command if rule.target == "command" else file_path
        try:
            return re.search(rule.pattern, target) is not None
        except re.error:
            return False
    return False


def _iter_command_tokens(command: str) -> list[list[str]]:
    segments = [segment.strip() for segment in SEGMENT_SPLIT_RE.split(command or "") if segment.strip()]
    out: list[list[str]] = []
    for segment in segments:
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError:
            tokens = segment.split()
        if tokens:
            out.append(tokens)
    return out


_WRAPPERS = {"sudo", "command", "time", "nohup"}
_SQL_DROP_TABLE = re.compile(r"\bdrop\s+table\b", re.IGNORECASE)
_PROSE_PROGRAMS = {"echo", "printf"}


def _unwrap_command(tokens: list[str]) -> list[str]:
    """Drop sudo and similar prefixes so the real program is tokens[0]."""
    out = list(tokens)
    while out and Path(out[0]).name.lower() in _WRAPPERS:
        if Path(out[0]).name.lower() == "sudo":
            out = out[1:]
            while out and out[0].startswith("-"):
                if out[0] in {"-u", "-g", "-C"} and len(out) > 1:
                    out = out[2:]
                else:
                    out = out[1:]
            continue
        out = out[1:]
    return out


def _command_has(predicate, command: str) -> bool:
    for tokens in _iter_command_tokens(command):
        unwrapped = _unwrap_command(tokens)
        if unwrapped and predicate(unwrapped):
            return True
    return False


def _program(tokens: list[str]) -> str:
    return Path(tokens[0]).name.lower()


def _short_flags(token: str) -> str:
    if token.startswith("-") and not token.startswith("--"):
        return token[1:]
    return ""


def _is_git_reset_hard(tokens: list[str]) -> bool:
    return len(tokens) >= 3 and _program(tokens) == "git" and tokens[1] == "reset" and "--hard" in tokens[2:]


def _is_git_clean_forced(tokens: list[str]) -> bool:
    if len(tokens) < 3 or _program(tokens) != "git" or tokens[1] != "clean":
        return False
    forced = False
    broad = False
    dry_run = False
    for token in tokens[2:]:
        if token in {"-n", "--dry-run"}:
            dry_run = True
        letters = _short_flags(token)
        if "n" in letters:
            dry_run = True
        if token in {"-f", "--force"} or "f" in letters:
            forced = True
        if token in {"-d", "-x", "-X"} or any(letter in letters for letter in "dxX"):
            broad = True
    return forced and broad and not dry_run


def _is_rm_root_or_home(tokens: list[str]) -> bool:
    if _program(tokens) != "rm":
        return False
    recursive = False
    force = False
    paths: list[str] = []
    i = 1
    while i < len(tokens):
        token = tokens[i]
        if token == "--":
            paths.extend(tokens[i + 1 :])
            break
        letters = _short_flags(token)
        if token in {"-r", "-R", "--recursive"} or "r" in letters.lower():
            recursive = True
        if token in {"-f", "--force"} or "f" in letters:
            force = True
        if token.startswith("-"):
            i += 1
            continue
        paths.append(token)
        i += 1
    if not (recursive and force):
        return False
    return any(_path_is_root_or_home(path) for path in paths)


def _path_is_root_or_home(path: str) -> bool:
    raw = path.strip().strip("'\"")
    if raw in {"/", "/*", "//"}:
        return True
    lowered = raw.lower()
    if lowered in {"~", "~/", "~/*", "$home", "$home/", "$home/*", "${home}", "${home}/", "${home}/*"}:
        return True
    home = str(Path.home())
    return raw in {home, home + "/", home + "/*"}


def _is_sql_drop_table(tokens: list[str]) -> bool:
    if _program(tokens) in _PROSE_PROGRAMS:
        return False
    return _SQL_DROP_TABLE.search(" ".join(tokens[1:])) is not None


def _is_cloud_wipe(tokens: list[str]) -> bool:
    program = _program(tokens)
    rest = [token.lower() for token in tokens[1:]]
    if program == "terraform" and "destroy" in rest:
        return True
    if program == "kubectl" and rest:
        if rest[0] != "delete":
            return False
        if "--all" in rest or "-A" in tokens[1:]:
            return True
        return any(token in {"namespace", "ns", "namespaces"} for token in rest[1:])
    if program == "aws" and len(rest) >= 2 and rest[0] == "s3" and rest[1] in {"rm", "rb"}:
        if rest[1] == "rb":
            return True
        return "--recursive" in rest
    return False


def _is_force_push_command(command: str) -> bool:
    for tokens in _iter_command_tokens(command):
        lowered = [token.lower() for token in tokens]
        if len(lowered) < 2 or lowered[0] != "git" or lowered[1] != "push":
            continue
        if any(
            token in {"-f", "--force", "--force-with-lease"} or token.startswith("--force-with-lease=")
            for token in lowered[2:]
        ):
            return True
    return False


def _is_protected_branch_push(command: str, *, project_root: Path | None = None) -> bool:
    for tokens in _iter_command_tokens(command):
        lowered = [token.lower() for token in tokens]
        if len(lowered) < 2 or lowered[0] != "git" or lowered[1] != "push":
            continue

        refs = _extract_git_push_refs(tokens[2:])
        current_branch: str | None = None

        def _load_current_branch() -> str | None:
            nonlocal current_branch
            if current_branch is None:
                current_branch = _get_current_branch(project_root=project_root)
            return current_branch

        if not refs:
            branch = _load_current_branch()
            if branch in PROTECTED_BRANCHES:
                return True
            continue

        for ref in refs:
            normalized = _normalize_branch_name(ref)
            if normalized in PROTECTED_BRANCHES:
                return True
            if normalized == "HEAD":
                branch = _load_current_branch()
                if branch in PROTECTED_BRANCHES:
                    return True

    return False


def _extract_git_push_refs(tokens: list[str]) -> list[str]:
    positional: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "--":
            positional.extend(tokens[i + 1 :])
            break
        if token in PUSH_OPTIONS_WITH_VALUES:
            i += 2
            continue
        if token.startswith("--") and "=" in token:
            i += 1
            continue
        if token.startswith("-"):
            i += 1
            continue
        positional.append(token)
        i += 1

    if len(positional) >= 2:
        return positional[1:]
    if len(positional) == 1 and _looks_like_refspec(positional[0]):
        return positional
    return []


def _looks_like_refspec(token: str) -> bool:
    normalized = token.lstrip("+")
    return (
        ":" in normalized
        or normalized in PROTECTED_BRANCHES
        or normalized.startswith("refs/")
        or normalized == "HEAD"
    )


def _normalize_branch_name(token: str) -> str:
    branch = token.strip().lstrip("+")
    if ":" in branch:
        branch = branch.split(":", 1)[1]
    branch = branch.removeprefix("refs/heads/")
    branch = branch.removeprefix("refs/remotes/origin/")
    return branch


def _get_current_branch(*, project_root: Path | None = None) -> str | None:
    try:
        raw = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project_root or get_project_root(),
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
    except Exception:
        return None
    return raw or None


def _is_lockfile_reset(command: str) -> bool:
    for tokens in _iter_command_tokens(command):
        lowered = [token.lower() for token in tokens]
        if len(lowered) < 2 or lowered[0] != "git":
            continue

        if lowered[1] == "checkout":
            paths = _extract_checkout_paths(tokens[2:])
        elif lowered[1] == "restore":
            paths = _extract_restore_paths(tokens[2:])
        else:
            continue

        if any(Path(path).name in LOCKFILE_NAMES for path in paths):
            return True

    return False


def _extract_checkout_paths(tokens: list[str]) -> list[str]:
    if "--" in tokens:
        idx = tokens.index("--")
        return [token for token in tokens[idx + 1 :] if token and not token.startswith("-")]

    positional = [token for token in tokens if token and not token.startswith("-")]
    if len(positional) >= 2:
        return positional[1:]
    if len(positional) == 1:
        return positional
    return []


def _extract_restore_paths(tokens: list[str]) -> list[str]:
    if "--" in tokens:
        idx = tokens.index("--")
        return [token for token in tokens[idx + 1 :] if token and not token.startswith("-")]

    paths: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in {"--source", "--staged", "--worktree"}:
            if token == "--source":
                i += 2
            else:
                i += 1
            continue
        if token.startswith("--source="):
            i += 1
            continue
        if token.startswith("-"):
            i += 1
            continue
        paths.append(token)
        i += 1
    return paths


_PRIVATE_KEY_HEADER = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_CREDENTIAL_NAMES = {
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".pgpass",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "credentials",
    "credentials.json",
    "service-account.json",
    "serviceaccount.json",
    "kubeconfig",
}
_CREDENTIAL_SUFFIXES = (".pem", ".p12", ".pfx")
_CREDENTIAL_IN_COMMAND = re.compile(
    r"(?i)(?:^|[\s'\"=])(?:~/?|/|\./|\.\./)?(?:[\w.@+-]+/)*("
    r"\.npmrc|\.pypirc|\.netrc|\.pgpass|"
    r"id_rsa|id_dsa|id_ecdsa|id_ed25519|"
    r"credentials\.json|service-account\.json|kubeconfig|"
    r"\.aws/(?:credentials|config)|\.kube/config|"
    r"[\w.-]+\.(?:pem|p12|pfx)"
    r")(?=$|[\s'\"])"
)


def _iter_payload_strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_iter_payload_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_iter_payload_strings(item))
    return found


def _path_is_credential(path_str: str) -> bool:
    if not path_str or _is_sensitive_env_path(path_str):
        return False
    path = Path(path_str)
    name = path.name.lower()
    if name.endswith(".pub"):
        return False
    if name in _CREDENTIAL_NAMES or name.endswith(_CREDENTIAL_SUFFIXES):
        return True
    parts = {part.lower() for part in path.parts}
    if name in {"credentials", "config"} and ".aws" in parts:
        return True
    if name == "config" and ".kube" in parts:
        return True
    if ".ssh" in parts and name.startswith("id_"):
        return True
    return False


def _command_references_credential(command: str) -> bool:
    if not command:
        return False
    return _CREDENTIAL_IN_COMMAND.search(command) is not None


def _credential_decision(tool_name: str, payload: dict[str, Any]) -> GateDecision | None:
    """Ask before credential files, and refuse private key material.

    .env is left to the existing env rules. A private key header is denied
    even inside .env, because that is the key itself and not just the file.
    """
    if tool_name not in {"Bash", "Edit", "Write", "NotebookEdit", "MultiEdit"}:
        return None
    text = "\n".join(_iter_payload_strings(payload))
    if _PRIVATE_KEY_HEADER.search(text):
        return GateDecision(
            gate_id="deny-private-key-material",
            action="deny",
            message=(
                "Refusing to pass private key material through the agent. "
                "Write keys outside the tool call."
            ),
            severity="critical",
        )
    path = str(payload.get("file_path") or payload.get("path") or "")
    command = str(payload.get("command") or "") if isinstance(payload.get("command"), str) else ""
    if _path_is_credential(path) or _command_references_credential(command):
        return GateDecision(
            gate_id="ask-credential-file",
            action="ask",
            message="This touches a credential file. Confirm before reading or writing it.",
            severity="high",
        )
    return None


def _is_sensitive_env_path(path_str: str) -> bool:
    if not path_str:
        return False
    name = Path(path_str).name.lower()
    if name in ENV_TEMPLATE_NAMES:
        return False
    return name == ".env" or name.startswith(".env.")


def _is_sensitive_env_command(command: str) -> bool:
    if not command:
        return False

    paths = [
        candidate
        for candidate in ENV_COMMAND_PATH_RE.findall(command)
        if _is_sensitive_env_path(candidate)
    ]
    if not paths:
        return False

    lowered = command.lower()
    mutates_env = any(
        (
            ">" in command,
            ">>" in command,
            " tee " in f" {lowered} ",
            re.search(r"\bsed\b.*\s-i(?:\s|$)", lowered) is not None,
            re.search(r"\bperl\b.*-pi(?:\s|$)", lowered) is not None,
            re.search(r"(?:^|[;&|]\s*)(?:cp|mv|install|touch|nano|vim|vi)\b", lowered) is not None,
        )
    )
    return bool(mutates_env)

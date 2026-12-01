"""Compile repeated corrections into gate rules.

Boundary packs already remember a correction that showed up more than once.
That text is injected at session start, and the model can ignore it. These
helpers turn the prohibited command in that correction into a ``rules`` entry
``load_prevention_rules`` already enforces, so the next matching shell command
asks before it runs.
"""

from __future__ import annotations

import hashlib
import re
import shlex
from typing import Any

from smartassist.gates import GateRule

LEARNED_RULE_PREFIX = "learned-boundary-"
_MAX_RULES = 8
_MAX_TOKENS = 4

_PROGRAMS = {
    "git",
    "npm",
    "npx",
    "yarn",
    "pnpm",
    "bun",
    "bunx",
    "rm",
    "docker",
    "kubectl",
    "terraform",
    "aws",
    "psql",
    "mysql",
    "ssh",
    "curl",
}
_PROHIBITION = re.compile(
    r"(?i)(?:\bdo not\b|\bdon't\b|\bdont\b|\bnever\b|\bavoid\b|\bstop\b|"
    r"\binstead of\b|\brather than\b)\s+([^.\n]{0,180})"
)
_BACKTICK = re.compile(r"`([^`\n]{1,180})`")
_COMMAND_HEAD = re.compile(
    r"(?i)(?<![A-Za-z0-9_./-])("
    + "|".join(sorted(_PROGRAMS, key=len, reverse=True))
    + r")\b"
)
_PUSH_PROTECTED = re.compile(
    r"(?i)push(?:ing)?\s+(?:directly\s+)?(?:to\s+)?(?:the\s+)?(?:main|master)\b"
)
_PROSE = {
    "about",
    "account",
    "against",
    "and",
    "because",
    "before",
    "changes",
    "directly",
    "for",
    "from",
    "into",
    "laptop",
    "onto",
    "please",
    "production",
    "rather",
    "repository",
    "than",
    "that",
    "the",
    "then",
    "this",
    "when",
    "while",
    "with",
    "without",
    "working",
    "your",
}
_SEGMENT = r"(?:^|(?:[;&|\n]\s*)+)"
_WRAPPER = r"(?:(?:sudo|command|time|nohup|env)(?:\s+-\S+|\s+-u\s+\S+)*\s+)?"
_ENV = r"(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
_GIT_GLOBAL = (
    r"(?:"
    r"(?:-C|--git-dir|--work-tree|--namespace|--config-env|--super-prefix|--exec-path|-c)\s+\S+\s+"
    r"|--(?:git-dir|work-tree|namespace|config-env|super-prefix|exec-path)=\S+\s+"
    r"|(?:--no-pager|-P|--paginate|--bare|--literal-pathspecs|--no-replace-objects)\s+"
    r")*"
)
_PUSH_MAIN_PATTERN = (
    r"(?i)"
    + _SEGMENT
    + _ENV
    + _WRAPPER
    + _ENV
    + r"git\s+"
    + _GIT_GLOBAL
    + r"push\b[^\n;&|]*\b(?:main|master)\b"
)


def learned_rules_for_boundaries(boundaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return ask-rules for prohibited commands named by promoted boundaries."""
    rules: list[dict[str, Any]] = []
    seen: set[str] = set()
    for boundary in boundaries:
        if not isinstance(boundary, dict):
            continue
        for rule in _rules_for_boundary(boundary):
            pattern = rule["pattern"]
            if pattern in seen:
                continue
            if GateRule.from_mapping(rule) is None:
                continue
            seen.add(pattern)
            rules.append(rule)
            if len(rules) >= _MAX_RULES:
                return rules
    return rules


def merge_learned_rules(existing: list[Any], learned: list[dict[str, Any]]) -> list[Any]:
    """Replace previously generated rules and keep hand-written ones."""
    kept = [
        rule
        for rule in existing
        if not (isinstance(rule, dict) and str(rule.get("id") or "").startswith(LEARNED_RULE_PREFIX))
    ]
    kept.extend(learned)
    return kept


def _rules_for_boundary(boundary: dict[str, Any]) -> list[dict[str, Any]]:
    lesson = str(boundary.get("lesson") or "").strip()
    text = "\n".join(
        part
        for part in (
            lesson,
            str(boundary.get("sample_query") or ""),
            str(boundary.get("sample_context") or ""),
        )
        if part
    )
    windows = [match.group(1) for match in _PROHIBITION.finditer(text)]
    commands: list[list[str]] = []
    saw_git_push = False
    for window in windows:
        for signature in _commands_in(window):
            if _covered_by_builtin_force_push(signature):
                continue
            commands.append(signature)
            if [token.lower() for token in signature[:2]] == ["git", "push"]:
                saw_git_push = True

    rules = [_command_rule(signature, lesson, boundary) for signature in commands]
    if not saw_git_push and any(_PUSH_PROTECTED.search(window) for window in windows):
        rules.append(_push_protected_rule(lesson, boundary))
    return [rule for rule in rules if rule is not None]


def _commands_in(window: str) -> list[list[str]]:
    found: list[list[str]] = []
    for raw in _BACKTICK.findall(window):
        signature = _signature(raw)
        if signature:
            found.append(signature)
    if found:
        return found
    for match in _COMMAND_HEAD.finditer(window):
        signature = _signature(window[match.start() :])
        if signature:
            found.append(signature)
    return found


def _signature(text: str) -> list[str] | None:
    segment = re.split(r"(?:&&|\|\||;|\n)", text, maxsplit=1)[0]
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        tokens = segment.split()
    cleaned: list[str] = []
    for token in tokens:
        token = token.strip().strip("`").strip()
        if not token:
            continue
        if len(cleaned) >= 2 and token.lower() in _PROSE:
            break
        cleaned.append(token)
        if len(cleaned) >= _MAX_TOKENS:
            break
    if len(cleaned) < 2 or cleaned[0].lower() not in _PROGRAMS:
        return None
    program = cleaned[0].lower()
    if program == "rm" and not any(not token.startswith("-") for token in cleaned[1:]):
        return None
    if program == "git" and cleaned[1].lower() == "push" and len(cleaned) < 3:
        return None
    return cleaned


def _covered_by_builtin_force_push(tokens: list[str]) -> bool:
    if [token.lower() for token in tokens[:2]] != ["git", "push"]:
        return False
    return any(
        token.lower() in {"-f", "--force", "--force-with-lease"}
        or token.lower().startswith("--force")
        or token.startswith("+")
        for token in tokens[2:]
    )


def _command_rule(
    tokens: list[str],
    lesson: str,
    boundary: dict[str, Any],
) -> dict[str, Any] | None:
    pattern = command_prefix_pattern(tokens)
    return _rule(pattern, lesson, boundary)


def _push_protected_rule(lesson: str, boundary: dict[str, Any]) -> dict[str, Any] | None:
    return _rule(_PUSH_MAIN_PATTERN, lesson, boundary)


def _rule(pattern: str, lesson: str, boundary: dict[str, Any]) -> dict[str, Any] | None:
    try:
        re.compile(pattern)
    except re.error:
        return None
    summary = " ".join(lesson.split())
    if len(summary) > 180:
        summary = summary[:177] + "..."
    if not summary:
        summary = "a correction that was repeated"
    return {
        "id": LEARNED_RULE_PREFIX + hashlib.sha256(pattern.encode()).hexdigest()[:12],
        "action": "ask",
        "message": f"Repeated feedback asked to stop this before it runs: {summary}",
        "matcher": "regex",
        "tool_names": ["Bash"],
        "target": "command",
        "pattern": pattern,
        "severity": "high",
        "generated_by": "boundary_pack",
        "boundary_id": str(boundary.get("id") or ""),
    }


def command_prefix_pattern(tokens: list[str]) -> str:
    """Match the command at the start of a shell segment, after wrappers.

    ``git -C <dir>`` and similar global options may sit between ``git`` and
    the subcommand. Other programs match as a plain token prefix.
    """
    if tokens[0].lower() == "git" and len(tokens) >= 2:
        rest = r"\s+".join(re.escape(token) for token in tokens[1:])
        core = r"git\s+" + _GIT_GLOBAL + rest
    else:
        core = r"\s+".join(re.escape(token) for token in tokens)
    return rf"(?i){_SEGMENT}{_ENV}{_WRAPPER}{_ENV}{core}(?:\s|$)"

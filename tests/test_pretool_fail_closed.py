"""A PreToolUse failure blocks the tool instead of letting it run."""

import io
import json

import pytest

from smartassist.hooks import commit_hook


def _stdin(payload) -> io.StringIO:
    if isinstance(payload, str):
        stream = io.StringIO(payload)
    else:
        stream = io.StringIO(json.dumps(payload))
    stream.isatty = lambda: False  # type: ignore[attr-defined]
    return stream


def test_gate_exception_denies_and_exits_2(monkeypatch, capsys):
    def boom(*_args, **_kwargs):
        raise RuntimeError("db locked")

    monkeypatch.setattr(commit_hook, "evaluate_pretool_gate", boom)
    monkeypatch.setattr(
        commit_hook.sys,
        "stdin",
        _stdin({"tool_name": "Bash", "tool_input": {"command": "git status"}}),
    )

    with pytest.raises(SystemExit) as caught:
        commit_hook.main()

    assert caught.value.code == 2
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "pretool-hook-error" in output["hookSpecificOutput"]["permissionDecisionReason"]
    assert "RuntimeError" in output["hookSpecificOutput"]["permissionDecisionReason"]
    assert "db locked" not in captured.out
    assert "db locked" not in captured.err


def test_unreadable_payload_blocks(monkeypatch, capsys):
    monkeypatch.setattr(commit_hook.sys, "stdin", _stdin("{"))

    with pytest.raises(SystemExit) as caught:
        commit_hook.main()

    assert caught.value.code == 2
    output = json.loads(capsys.readouterr().out)
    assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "could not read" in output["hookSpecificOutput"]["permissionDecisionReason"]


def test_payload_without_a_tool_name_blocks(monkeypatch, capsys):
    monkeypatch.setattr(
        commit_hook.sys,
        "stdin",
        _stdin({"tool_input": {"command": "git push --force"}}),
    )

    with pytest.raises(SystemExit) as caught:
        commit_hook.main()

    assert caught.value.code == 2
    output = json.loads(capsys.readouterr().out)
    assert output["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_commit_capture_failure_does_not_deny_an_allowed_command(monkeypatch, capsys):
    def boom(*, verbose):
        raise RuntimeError("git missing")

    monkeypatch.setattr(commit_hook, "capture_commit_lessons", boom)
    monkeypatch.setattr(
        commit_hook.sys,
        "stdin",
        _stdin({"tool_name": "Bash", "tool_input": {"command": "git status"}}),
    )

    commit_hook.main()

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "commit capture failed" in captured.err
    assert "RuntimeError" in captured.err

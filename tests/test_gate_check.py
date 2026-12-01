"""stdin gate-check shows a decision without running the command."""

import io
import json

from smartassist.cli import cmd_gate_check


def test_gate_check_denies_force_push_without_running_it(capsys, monkeypatch):
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": "git push --force origin HEAD"},
        })),
    )

    assert cmd_gate_check() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "deny-force-push" in payload["hookSpecificOutput"]["permissionDecisionReason"]


def test_gate_check_prints_empty_object_when_allowed(capsys, monkeypatch):
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": "git status"},
        })),
    )

    assert cmd_gate_check() == 0
    assert capsys.readouterr().out.strip() == "{}"


def test_gate_check_rejects_invalid_json(capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("not-json"))

    assert cmd_gate_check() == 1
    assert "JSON" in capsys.readouterr().err

"""A thumbs-down pauses the shell command that just ran."""

import io
import json
from unittest.mock import patch

from smartassist.cli import cmd_holds
from smartassist.gates import evaluate_pretool_gate
from smartassist.holds import (
    command_signature,
    place_hold_from_recent,
    record_recent_command,
    release_holds,
)
from smartassist.hooks.commit_hook import handle_pre_tool_use


def test_signature_keeps_the_command_and_ignores_a_leading_cd():
    assert command_signature("cd app && npm run deploy:staging --verbose") == "npm run deploy:staging"


def test_thumbs_down_asks_before_the_same_command_runs_again(set_data_dir, capsys):
    storage = set_data_dir / "data"
    handle_pre_tool_use(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "npm run deploy:staging"},
            "session_id": "s1",
        }
    )
    capsys.readouterr()

    from smartassist.hooks.prompt_inject import main

    with patch("sys.stdin", io.StringIO(json.dumps({
        "prompt": ":( that deployed to the wrong environment",
        "session_id": "s1",
    }))):
        main()
    context = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "npm run deploy:staging" in context

    again = evaluate_pretool_gate(
        "Bash",
        {"command": "npm run deploy:staging --verbose"},
        storage_path=storage,
    )
    other = evaluate_pretool_gate(
        "Bash",
        {"command": "npm run test"},
        storage_path=storage,
    )

    assert again is not None
    assert again.action == "ask"
    assert again.gate_id == "ask-thumbs-down-hold"
    assert other is None


def test_force_push_stays_denied_while_a_hold_exists(set_data_dir):
    storage = set_data_dir / "data"
    record_recent_command(storage, "git push --force origin HEAD", session_id="s1")
    place_hold_from_recent(storage, reason="no", session_id="s1")

    decision = evaluate_pretool_gate(
        "Bash",
        {"command": "git push --force origin HEAD"},
        storage_path=storage,
    )

    assert decision is not None
    assert decision.action == "deny"
    assert decision.gate_id == "deny-force-push"


def test_stale_command_is_not_held(set_data_dir):
    storage = set_data_dir / "data"
    record_recent_command(storage, "npm test", session_id="s1", now=1)
    assert place_hold_from_recent(storage, session_id="s1", now=10_000) is None


def test_go_ahead_clears_the_hold(set_data_dir, capsys, monkeypatch):
    storage = set_data_dir / "data"
    record_recent_command(storage, "npm run deploy:staging", session_id="s1")
    place_hold_from_recent(storage, reason="wrong env", session_id="s1")

    from smartassist.hooks.prompt_inject import main

    with patch("sys.stdin", io.StringIO(json.dumps({"prompt": "go ahead", "session_id": "s1"}))):
        main()
    message = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "released 1" in message

    assert evaluate_pretool_gate(
        "Bash",
        {"command": "npm run deploy:staging"},
        storage_path=storage,
    ) is None
    assert release_holds(storage) == 0


def test_holds_cli_lists_and_releases(set_data_dir, capsys, monkeypatch):
    storage = set_data_dir / "data"
    record_recent_command(storage, "npm run deploy:staging")
    place_hold_from_recent(storage, reason="wrong env")
    monkeypatch.setattr("sys.argv", ["smartassist", "holds"])

    assert cmd_holds() == 0
    assert "npm run deploy:staging" in capsys.readouterr().out

    monkeypatch.setattr("sys.argv", ["smartassist", "holds", "release"])
    assert cmd_holds() == 0
    assert "Released 1" in capsys.readouterr().out

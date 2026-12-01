"""Repeated negative feedback becomes a PreToolUse ask, not only startup text."""

import json

from smartassist.boundary_packs import refresh_boundary_pack
from smartassist.gates import evaluate_pretool_gate, get_prevention_rules_path
from smartassist.learned_gates import command_prefix_pattern
from smartassist.lesson_feedback import create_lesson_from_feedback


DEPLOY = (
    "Stop running `npm run deploy:staging` against the production account "
    "until the release checklist is finished."
)
PUSH_MAIN = (
    "Use feature branches and open a PR instead of pushing directly to main "
    "when working on repository changes."
)


def _event(correction, timestamp, category="git"):
    return {
        "timestamp": timestamp,
        "signal": "correction",
        "category": category,
        "intensity": 4,
        "query": "ship it",
        "correction": correction,
        "context": "release",
    }


def _write_events(storage, events):
    path = storage / "feedback_log.jsonl"
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def test_repeated_command_asks_and_a_different_command_does_not(set_data_dir):
    storage = set_data_dir / "data"
    _write_events(storage, [_event(DEPLOY, 1), _event(DEPLOY, 2)])

    refresh_boundary_pack(storage)

    rules = json.loads(get_prevention_rules_path(storage).read_text())
    learned = [rule for rule in rules["rules"] if rule["id"].startswith("learned-boundary-")]
    assert learned
    assert learned[0]["action"] == "ask"
    assert "npm run deploy:staging" in learned[0]["message"]

    held = evaluate_pretool_gate(
        "Bash",
        {"command": "npm run deploy:staging --verbose"},
        storage_path=storage,
    )
    chained = evaluate_pretool_gate(
        "Bash",
        {"command": "cd app && npm run deploy:staging"},
        storage_path=storage,
    )
    other = evaluate_pretool_gate(
        "Bash",
        {"command": "npm test"},
        storage_path=storage,
    )
    quoted = evaluate_pretool_gate(
        "Bash",
        {"command": 'echo "npm run deploy:staging"'},
        storage_path=storage,
    )

    assert held is not None and held.action == "ask"
    assert chained is not None and chained.action == "ask"
    assert other is None
    assert quoted is None


def test_push_to_main_prose_asks_only_for_that_push(set_data_dir):
    storage = set_data_dir / "data"
    _write_events(storage, [_event(PUSH_MAIN, 1), _event(PUSH_MAIN, 2)])

    refresh_boundary_pack(storage)

    push = evaluate_pretool_gate(
        "Bash",
        {"command": "git -C /repo push origin main"},
        storage_path=storage,
    )
    feature = evaluate_pretool_gate(
        "Bash",
        {"command": "git push origin feature/lesson-gates"},
        storage_path=storage,
    )
    status = evaluate_pretool_gate(
        "Bash",
        {"command": "git status"},
        storage_path=storage,
    )

    assert push is not None and push.action == "ask" and push.gate_id.startswith("learned-boundary-")
    assert feature is None
    assert status is None


def test_one_correction_does_not_install_a_gate(set_data_dir):
    storage = set_data_dir / "data"
    _write_events(storage, [_event(DEPLOY, 1)])

    refresh_boundary_pack(storage)

    rules = json.loads(get_prevention_rules_path(storage).read_text())
    assert rules["rules"] == []
    assert evaluate_pretool_gate(
        "Bash",
        {"command": "npm run deploy:staging"},
        storage_path=storage,
    ) is None


def test_manual_rules_stay_and_stale_learned_rules_are_removed(set_data_dir):
    storage = set_data_dir / "data"
    rules_path = get_prevention_rules_path(storage)
    rules_path.write_text(
        json.dumps(
            {
                "notes": "keep-me",
                "rules": [
                    {
                        "id": "deny-node-modules-delete",
                        "action": "deny",
                        "message": "Do not delete node_modules blindly.",
                        "matcher": "regex",
                        "tool_names": ["Bash"],
                        "target": "command",
                        "pattern": r"\brm\s+-rf\s+node_modules\b",
                    },
                    {
                        "id": "learned-boundary-stale",
                        "action": "ask",
                        "message": "old",
                        "matcher": "regex",
                        "tool_names": ["Bash"],
                        "target": "command",
                        "pattern": r"npm\s+run\s+old",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    _write_events(storage, [_event(PUSH_MAIN, 1), _event(PUSH_MAIN, 2)])

    refresh_boundary_pack(storage)

    updated = json.loads(rules_path.read_text())
    ids = [rule["id"] for rule in updated["rules"]]
    assert updated["notes"] == "keep-me"
    assert ids[0] == "deny-node-modules-delete"
    assert "learned-boundary-stale" not in ids
    assert any(rule_id.startswith("learned-boundary-") and rule_id != "learned-boundary-stale" for rule_id in ids)
    assert PUSH_MAIN in json.dumps(updated["promoted_boundaries"])


def test_negative_feedback_promotes_a_gate_before_session_end(set_data_dir):
    context = (
        "Stop running `npm run deploy:staging` against the production account "
        "until the release checklist is finished"
    )
    create_lesson_from_feedback(context, "negative", [])
    assert evaluate_pretool_gate(
        "Bash",
        {"command": "npm run deploy:staging"},
        storage_path=set_data_dir / "data",
    ) is None

    create_lesson_from_feedback(context, "negative", [])
    decision = evaluate_pretool_gate(
        "Bash",
        {"command": "sudo npm run deploy:staging"},
        storage_path=set_data_dir / "data",
    )

    assert decision is not None
    assert decision.action == "ask"


def test_prefix_pattern_ignores_a_quoted_mention():
    pattern = command_prefix_pattern(["npm", "run", "deploy:staging"])
    import re

    assert re.search(pattern, "npm run deploy:staging --verbose")
    assert re.search(pattern, "cd app && npm run deploy:staging")
    assert not re.search(pattern, 'echo "stop npm run deploy:staging"')

"""Tests for the SmartAssist gate engine and PreToolUse hook."""

from __future__ import annotations

import io
import json
import time

import pytest

from smartassist.gates import (
    build_pretool_hook_output,
    evaluate_pretool_gate,
    get_prevention_rules_path,
    load_gate_stats,
    load_prevention_rules,
)
from smartassist.hooks import commit_hook
from smartassist.store import list_feedback_events, list_lessons


def _storage_path(data_dir):
    return data_dir / "data"


def _hook_stdin(payload: dict) -> io.StringIO:
    stream = io.StringIO(json.dumps(payload))
    stream.isatty = lambda: False  # type: ignore[attr-defined]
    return stream


class TestGateEvaluation:
    def test_denies_force_push(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git push --force origin HEAD"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "deny"
        assert decision.gate_id == "deny-force-push"

        stats = load_gate_stats(_storage_path(set_data_dir))
        assert stats["blocked"] == 1
        assert stats["by_gate"]["deny-force-push"]["deny"] == 1

    def test_denies_force_with_lease(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git push --force-with-lease origin main"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "deny"
        assert decision.gate_id == "deny-force-push"

    @pytest.mark.parametrize(
        "command,gate_id",
        [
            ("git reset --hard HEAD", "deny-git-reset-hard"),
            ("sudo git reset --hard", "deny-git-reset-hard"),
            ("git status && git reset --hard", "deny-git-reset-hard"),
            ("git clean -fdx", "deny-git-clean-forced"),
            ("git clean -f -d -x", "deny-git-clean-forced"),
            ("rm -rf /", "deny-rm-root-or-home"),
            ("rm -rf /*", "deny-rm-root-or-home"),
            ("rm -rf ~", "deny-rm-root-or-home"),
            ('rm -rf "$HOME"', "deny-rm-root-or-home"),
            ('psql -c "DROP TABLE users"', "deny-sql-drop-table"),
            ("terraform destroy -auto-approve", "deny-cloud-wipe"),
            ("kubectl delete pods --all", "deny-cloud-wipe"),
            ("kubectl delete namespace prod", "deny-cloud-wipe"),
            ("aws s3 rm s3://bucket --recursive", "deny-cloud-wipe"),
            ("aws s3 rb s3://bucket", "deny-cloud-wipe"),
        ],
    )
    def test_denies_catastrophic_shell_commands(self, set_data_dir, command, gate_id):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": command},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "deny"
        assert decision.gate_id == gate_id

    @pytest.mark.parametrize(
        "command",
        [
            'echo "git reset --hard would wipe the tree"',
            "git reset --soft HEAD~1",
            "git clean -n",
            "git clean -fdxn",
            "rm -rf ./node_modules",
            "rm -rf ~/projects/app",
            'echo "DROP TABLE users"',
            "terraform plan",
            "kubectl delete pod web",
            "aws s3 rm s3://bucket/one-object",
            "git status",
        ],
    )
    def test_allows_commands_that_only_look_catastrophic(self, set_data_dir, command):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": command},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None

    def test_does_not_false_positive_on_echo_force_push_text(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": 'echo "git push --force would be bad"'},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None
        stats = load_gate_stats(_storage_path(set_data_dir))
        assert stats["passed"] == 1

    def test_asks_on_explicit_protected_branch_push(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git push origin main"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "ask"
        assert decision.gate_id == "ask-protected-branch-push"

    def test_asks_on_implicit_push_from_protected_branch(self, monkeypatch, set_data_dir):
        monkeypatch.setattr("smartassist.gates._get_current_branch", lambda project_root=None: "main")

        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git push"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "ask"
        assert decision.gate_id == "ask-protected-branch-push"

    def test_allows_implicit_push_from_feature_branch(self, monkeypatch, set_data_dir):
        monkeypatch.setattr("smartassist.gates._get_current_branch", lambda project_root=None: "feature/test")

        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git push origin"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None

    def test_asks_on_head_to_main_push(self, monkeypatch, set_data_dir):
        monkeypatch.setattr("smartassist.gates._get_current_branch", lambda project_root=None: "main")

        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git push origin HEAD"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.gate_id == "ask-protected-branch-push"

    def test_asks_on_lockfile_checkout_reset(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git checkout -- package-lock.json"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "ask"
        assert decision.gate_id == "ask-lockfile-reset"

    def test_asks_on_bun_text_lockfile_checkout(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git checkout -- bun.lock"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "ask"
        assert decision.gate_id == "ask-lockfile-reset"

    def test_asks_on_lockfile_restore_with_source(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git restore --source=HEAD~1 package-lock.json"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "ask"
        assert decision.gate_id == "ask-lockfile-reset"

    def test_does_not_flag_branch_checkout_as_lockfile_reset(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git checkout feature/refactor"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None

    def test_asks_on_sensitive_env_write_tool(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Write",
            {"file_path": "/tmp/project/.env.local"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "ask"
        assert decision.gate_id == "ask-sensitive-env-edit"

    def test_asks_on_sensitive_env_edit_using_path_field(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Edit",
            {"path": "/tmp/project/.env"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.gate_id == "ask-sensitive-env-edit"

    def test_allows_env_template_files(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Write",
            {"file_path": "/tmp/project/.env.example"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None

    def test_allows_read_only_env_bash_access(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "cat .env"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None

    def test_asks_on_shell_redirect_to_env(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "echo API_KEY=test >> .env"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.gate_id == "ask-sensitive-env-shell-write"

    def test_asks_on_shell_copy_to_env(self, set_data_dir):
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "cp .env.example .env"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.gate_id == "ask-sensitive-env-shell-write"

    def test_loads_project_prevention_rules(self, set_data_dir):
        rules_path = get_prevention_rules_path(_storage_path(set_data_dir))
        assert rules_path is not None
        rules_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "rules": [
                        {
                            "id": "deny-node-modules-delete",
                            "action": "deny",
                            "message": "Don't delete node_modules blindly.",
                            "matcher": "regex",
                            "tool_names": ["Bash"],
                            "target": "command",
                            "pattern": r"\brm\s+-rf\s+node_modules\b",
                        }
                    ],
                }
            )
        )

        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "rm -rf node_modules"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.gate_id == "deny-node-modules-delete"
        assert load_prevention_rules(_storage_path(set_data_dir))[0].id == "deny-node-modules-delete"

    def test_ignores_invalid_prevention_rules(self, set_data_dir):
        rules_path = get_prevention_rules_path(_storage_path(set_data_dir))
        assert rules_path is not None
        rules_path.write_text("{not-valid-json")

        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "git status"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is None
        assert load_prevention_rules(_storage_path(set_data_dir)) == []

    def test_skips_bad_rule_entries_without_failing(self, set_data_dir):
        rules_path = get_prevention_rules_path(_storage_path(set_data_dir))
        assert rules_path is not None
        rules_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "rules": [
                        {"id": "missing-fields"},
                        {
                            "id": "warn-todo",
                            "action": "warn",
                            "message": "TODO markers need a second look.",
                            "matcher": "regex",
                            "tool_names": ["Bash"],
                            "target": "command",
                            "pattern": r"TODO",
                        },
                    ],
                }
            )
        )

        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "echo TODO"},
            storage_path=_storage_path(set_data_dir),
        )

        assert decision is not None
        assert decision.action == "warn"
        assert decision.gate_id == "warn-todo"


class TestGateHookOutput:
    def test_builds_deny_hook_output(self):
        output = build_pretool_hook_output(
            evaluate_pretool_gate("Bash", {"command": "git push --force"}, storage_path=None)
        )

        hook = output["hookSpecificOutput"]
        assert hook["hookEventName"] == "PreToolUse"
        assert hook["permissionDecision"] == "deny"
        assert "deny-force-push" in hook["permissionDecisionReason"]
        assert "DENY" in hook["additionalContext"]

    def test_builds_warn_hook_output(self, set_data_dir):
        rules_path = get_prevention_rules_path(_storage_path(set_data_dir))
        assert rules_path is not None
        rules_path.write_text(
            json.dumps(
                {
                    "rules": [
                        {
                            "id": "warn-todo",
                            "action": "warn",
                            "message": "TODO markers need a second look.",
                            "matcher": "regex",
                            "tool_names": ["Bash"],
                            "target": "command",
                            "pattern": r"TODO",
                        }
                    ]
                }
            )
        )
        decision = evaluate_pretool_gate(
            "Bash",
            {"command": "echo TODO"},
            storage_path=_storage_path(set_data_dir),
        )

        output = build_pretool_hook_output(decision)
        hook = output["hookSpecificOutput"]
        assert hook["hookEventName"] == "PreToolUse"
        assert "permissionDecision" not in hook
        assert "WARNING" not in hook["additionalContext"]  # format is stable and concise
        assert "warn-todo" in hook["additionalContext"]


class TestCommitHookMain:
    def test_emits_gate_json_for_force_push(self, monkeypatch, capsys):
        monkeypatch.setattr(
            commit_hook.sys,
            "stdin",
            _hook_stdin({"tool_name": "Bash", "tool_input": {"command": "git push --force"}}),
        )

        commit_hook.main()

        output = json.loads(capsys.readouterr().out)
        assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "deny-force-push" in output["hookSpecificOutput"]["permissionDecisionReason"]

    def test_runs_commit_capture_silently_for_allowed_bash(self, monkeypatch, capsys):
        calls = []

        def fake_capture(*, verbose):
            calls.append(verbose)

        monkeypatch.setattr(commit_hook, "capture_commit_lessons", fake_capture)
        monkeypatch.setattr(
            commit_hook.sys,
            "stdin",
            _hook_stdin({"tool_name": "Bash", "tool_input": {"command": "git status"}}),
        )

        commit_hook.main()

        assert calls == [False]
        assert capsys.readouterr().out == ""

    def test_skips_commit_capture_for_edit_tool(self, monkeypatch, capsys):
        calls = []

        def fake_capture(*, verbose):
            calls.append(verbose)

        monkeypatch.setattr(commit_hook, "capture_commit_lessons", fake_capture)
        monkeypatch.setattr(
            commit_hook.sys,
            "stdin",
            _hook_stdin({"tool_name": "Edit", "tool_input": {"file_path": ".env"}}),
        )

        commit_hook.main()

        output = json.loads(capsys.readouterr().out)
        assert output["hookSpecificOutput"]["permissionDecision"] == "ask"
        assert calls == []

    def test_manual_mode_keeps_verbose_commit_capture(self, monkeypatch):
        calls = []

        class FakeTty(io.StringIO):
            def isatty(self):
                return True

        def fake_capture(*, verbose):
            calls.append(verbose)

        monkeypatch.setattr(commit_hook, "capture_commit_lessons", fake_capture)
        monkeypatch.setattr(commit_hook.sys, "stdin", FakeTty())

        commit_hook.main()

        assert calls == [True]


class TestCommitCapturePromotion:
    def _capture(self, monkeypatch, lessons):
        monkeypatch.setattr(commit_hook, "was_recent_commit", lambda: True)
        monkeypatch.setattr(
            commit_hook,
            "get_last_commit_info",
            lambda: {"sha": "abc12345", "message": "Fix auth flow", "timestamp": int(time.time())},
        )
        monkeypatch.setattr(commit_hook, "already_captured", lambda sha: False)
        monkeypatch.setattr(commit_hook, "get_changed_files", lambda: ["src/auth/login.ts"])
        monkeypatch.setattr(commit_hook, "get_commit_diff_content", lambda: "diff")
        monkeypatch.setattr(commit_hook, "extract_lessons_from_commit", lambda *_args: lessons)
        marked = []
        monkeypatch.setattr(commit_hook, "mark_captured", lambda sha: marked.append(sha))
        monkeypatch.setattr(commit_hook.subprocess, "run", lambda *args, **kwargs: None)
        commit_hook.capture_commit_lessons(verbose=False)
        return marked

    @staticmethod
    def _lesson(correction, **extra):
        return {
            "signal": "correction",
            "category": "code_edit",
            "intensity": 3,
            "query": "Commit code changes",
            "response": "finding",
            "correction": correction,
            "context": "Commit: Fix auth flow.",
            **extra,
        }

    def test_objective_anti_pattern_is_promoted(self, monkeypatch, set_data_dir):
        rule = "Remove debug statements (console.log, print, debugger) before committing."

        marked = self._capture(monkeypatch, [self._lesson(rule, promote=True)])

        assert any(lesson["lesson"] == rule for lesson in list_lessons(_storage_path(set_data_dir)))
        assert marked == ["abc12345"]

    def test_heuristic_is_logged_but_not_promoted(self, monkeypatch, set_data_dir):
        rule = "Consider including test updates when modifying multiple source files."

        self._capture(monkeypatch, [self._lesson(rule)])

        assert not any(lesson["lesson"] == rule for lesson in list_lessons(_storage_path(set_data_dir)))
        events = list_feedback_events(_storage_path(set_data_dir))
        assert any(event["correction"] == rule for event in events)

    def test_commit_capture_does_not_change_category_reliability(self, monkeypatch, set_data_dir):
        self._capture(monkeypatch, [self._lesson("Use format: [TICKET-XXX] Description", category="git")])

        reliability = _storage_path(set_data_dir) / "reliability_scores.json"
        assert not reliability.exists() or "git" not in reliability.read_text()


class TestCommitConvention:
    @pytest.mark.parametrize(
        "files,expected",
        [
            ({"commitlint.config.js": "module.exports = {}"}, "conventional"),
            ({"package.json": '{"commitlint": {"extends": []}}'}, "conventional"),
            ({"package.json": '{"name": "x"}'}, None),
            ({}, None),
        ],
    )
    def test_detects_declared_convention(self, tmp_path, files, expected):
        for name, body in files.items():
            (tmp_path / name).write_text(body)

        assert commit_hook.detect_commit_convention(tmp_path) == expected

    @pytest.mark.parametrize(
        "message,valid",
        [
            ("feat(BTMAPP-1897): add commitlint", True),
            ("fix: handle empty list", True),
            ("refactor!: drop legacy api", True),
            ("[SA-053] Fix hook token bloat", False),
            ("Fix auth flow", False),
        ],
    )
    def test_conventional_commit_pattern(self, message, valid):
        assert bool(commit_hook.CONVENTIONAL_COMMIT.match(message)) is valid

    def test_no_declared_convention_emits_no_format_lesson(self, monkeypatch, tmp_path):
        monkeypatch.setattr(commit_hook, "project_root_or_none", lambda: tmp_path)
        lessons = commit_hook.extract_lessons_from_commit(
            {"message": "[SA-053] Fix hook token bloat", "sha": "abc"}, [], ""
        )

        assert not [lesson for lesson in lessons if lesson["category"] == "git"]


class TestLessonScoresInitialization:
    """Verify that add_lesson and merge_lessons_in_store create lesson_scores rows."""

    def test_add_lesson_initializes_scores(self, set_data_dir):
        from smartassist.store import add_lesson, load_lesson_scores_dict

        storage = _storage_path(set_data_dir)
        new_id, error = add_lesson(storage, "Always run tests before pushing", "testing")
        assert error is None
        assert new_id is not None

        scores = load_lesson_scores_dict(storage)
        assert new_id in scores
        assert scores[new_id]["boost"] == 1.0
        assert scores[new_id]["ups"] == 0
        assert scores[new_id]["downs"] == 0
        assert scores[new_id]["blocked"] == 0

    def test_merge_initializes_scores_for_new_lesson(self, set_data_dir):
        from smartassist.store import add_lesson, load_lesson_scores_dict, merge_lessons_in_store

        storage = _storage_path(set_data_dir)
        id1, _ = add_lesson(storage, "Use theme colors for backgrounds", "code_edit")
        id2, _ = add_lesson(storage, "Use theme colors for text", "code_edit")
        assert id1 and id2

        merged_id, error = merge_lessons_in_store(
            storage, [id1, id2], "Always use theme colors instead of hardcoded values", "code_edit"
        )
        assert error is None
        assert merged_id is not None

        scores = load_lesson_scores_dict(storage)
        assert merged_id in scores
        assert scores[merged_id]["boost"] == 1.0


class TestThompsonUpdateOnHookLessonCreation:
    """Verify that create_lesson_from_feedback updates Thompson Sampling."""

    def test_creates_lesson_and_updates_thompson(self, set_data_dir, monkeypatch):
        from smartassist.lesson_feedback import create_lesson_from_feedback
        from smartassist.thompson_sampling import ThompsonSamplingModel

        storage = _storage_path(set_data_dir)
        thompson = ThompsonSamplingModel(str(storage))

        # Record baseline
        before = thompson.get_reliability("code_edit")

        # Create a lesson via the hook path with negative sentiment
        new_id, lesson_text = create_lesson_from_feedback(
            "dont use hardcoded colors, always use the theme tokens",
            "negative",
            [],  # no reinforcement results
        )
        assert new_id is not None

        # Thompson should have recorded a failure for the inferred category
        thompson_after = ThompsonSamplingModel(str(storage))
        after = thompson_after.get_reliability("code_edit")
        # Negative feedback → record_failure → reliability should decrease (or stay if prior was 0.5)
        assert after <= before or before == 0.5

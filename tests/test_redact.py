"""Secrets are stripped before lessons, feedback, and logs are written."""

import json

from smartassist.gates import GateDecision, write_gate_event
from smartassist.hooks.prompt_inject import write_to_live_log, write_to_live_log_feedback
from smartassist.lesson_feedback import create_lesson_from_feedback, log_comparison_entry
from smartassist.redact import redact_text
from smartassist.store import add_lesson, append_feedback_event, list_feedback_events, list_lessons

TOKEN = "ghp_" + "A" * 36
PRIVATE_KEY = (
    "-----BEGIN OPENSSH PRIVATE KEY-----\n"
    "abcdefghijklmnopqrstuvwxyz012345\n"
    "-----END OPENSSH PRIVATE KEY-----"
)
LESSON = (
    f"Never commit the deploy token {TOKEN} or api_key={TOKEN} "
    "when preparing the staging release"
)


def test_redact_replaces_secret_shapes_and_leaves_ordinary_text():
    text = (
        f"Use {TOKEN} and {PRIVATE_KEY} plus password=hunter22 "
        "and Authorization: Bearer sk-proj-" + "b" * 24
    )
    redacted = redact_text(text)

    assert TOKEN not in redacted
    assert "BEGIN OPENSSH PRIVATE KEY" not in redacted
    assert "hunter22" not in redacted
    assert "sk-proj-" not in redacted
    assert redact_text(redacted) == redacted
    assert redact_text("Always use semantic color tokens from the theme") == (
        "Always use semantic color tokens from the theme"
    )
    assert redact_text("Set token: always for this label") == "Set token: always for this label"


def test_lesson_and_feedback_event_do_not_keep_the_token(set_data_dir):
    storage = set_data_dir / "data"
    lesson_id, error = add_lesson(storage, LESSON, "security")
    assert error is None
    stored = list_lessons(storage)[0]
    assert stored["id"] == lesson_id
    assert TOKEN not in stored["lesson"]
    assert "[redacted]" in stored["lesson"]

    append_feedback_event(
        storage,
        {
            "timestamp": 1,
            "signal": "correction",
            "category": "security",
            "intensity": 3,
            "query": f"curl -H 'Authorization: Bearer {TOKEN}'",
            "response": "",
            "correction": LESSON,
            "context": f"https://user:{TOKEN}@example.com/repo",
            "provenance": {"source": "user", "note": TOKEN},
        },
    )
    event = list_feedback_events(storage)[-1]
    blob = json.dumps(event)
    assert TOKEN not in blob
    assert "user:[redacted]@" in event["context"] or "[redacted]" in event["context"]


def test_comparison_gate_and_live_logs_do_not_keep_the_token(set_data_dir):
    storage = set_data_dir / "data"
    log_comparison_entry(storage, "hook", "negative", LESSON, LESSON, True)
    comparison = (storage / "lesson_comparison.jsonl").read_text()
    assert TOKEN not in comparison

    write_gate_event(
        storage,
        GateDecision("ask-test", "ask", "confirm", "high"),
        "Bash",
        {"command": f"curl -H 'Authorization: Bearer {TOKEN}' https://example.com"},
    )
    write_to_live_log(
        storage,
        f"remember {TOKEN} while debugging",
        [{"id": "L001", "lesson": LESSON, "category": "security", "score": 0.9}],
    )
    write_to_live_log_feedback(storage, f":( {TOKEN}", "negative", user_context=LESSON)

    live = (storage / "rag_live.log").read_text()
    assert TOKEN not in live
    assert "[redacted]" in live


def test_feedback_lesson_stored_from_a_pasted_token_is_redacted(set_data_dir):
    context = (
        f"Never paste the deploy token {TOKEN} into a commit message "
        "or a lesson about the staging release"
    )
    _lesson_id, lesson = create_lesson_from_feedback(context, "negative", [])

    assert lesson is not None
    assert TOKEN not in lesson
    stored = (set_data_dir / "data" / "feedback_log.jsonl").read_text()
    assert TOKEN not in stored

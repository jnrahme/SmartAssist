"""Shared feedback module for RAG lesson scoring.

Used by both hooks/prompt_inject.py and claude-rag-monitor to manage
per-lesson scores, last injection state, and feedback commands.
"""

import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

from smartassist.config import (
    get_storage_path,
    atomic_write_json,
    spawn_background_job,
)
from smartassist.store import (
    add_lesson,
    append_feedback_event,
    ensure_lesson,
    list_lessons,
    load_last_injection_map,
    load_lesson_scores_dict,
    load_session_state_map,
    retire_lesson,
    save_last_injection_map,
    save_lesson_scores_dict,
    save_session_state_map,
)

DEFAULT_BOOST = 1.0
BOOST_INCREMENT = 0.3
DEMOTE_DECREMENT = 0.4
BOOST_CAP = 3.0
BOOST_FLOOR = 0.0
MAX_CURATED_LESSONS = 300


def _scores_path() -> Path:
    return get_storage_path() / "lesson_scores.json"


def _injection_path() -> Path:
    return get_storage_path() / "last_injection.json"


def _session_state_path() -> Path:
    return get_storage_path() / "rag_session_state.json"


def load_lesson_scores():
    """Load lesson scores from disk. Returns dict of {id: {boost, ups, downs, blocked}}."""
    try:
        return load_lesson_scores_dict(get_storage_path())
    except Exception:
        return {}


def save_lesson_scores(data):
    """Write lesson scores to disk."""
    save_lesson_scores_dict(get_storage_path(), data)


def load_last_injection(session_id=None):
    """Load last injection mapping. Returns dict of {"1": "L026", "2": "L094", ...}.

    With a session_id, an injection recorded by a different session is ignored so
    feedback in one session never rewards or demotes lessons another session saw.
    """
    try:
        last = load_last_injection_map(get_storage_path())
    except Exception:
        return {}
    recorded = last.get("_session_id") if last else None
    if session_id and recorded and recorded != session_id:
        return {}
    return last


def save_last_injection(results, session_id=None):
    """Write last injection mapping from ranked results list.

    Args:
        results: list of dicts with "id" keys, in display order.
        session_id: Claude session that saw the injection.
    """
    mapping = {str(i + 1): r["id"] for i, r in enumerate(results)}
    mapping["_timestamp"] = time.time()
    if session_id:
        mapping["_session_id"] = session_id
    save_last_injection_map(get_storage_path(), mapping)


def load_session_state(session_id):
    """Load session dedup state. Returns set of already-injected lesson IDs.

    Clears state if session_id has changed.
    """
    try:
        return load_session_state_map(get_storage_path(), session_id)
    except Exception:
        return set()


def save_session_state(session_id, injected_ids):
    """Write session dedup state."""
    save_session_state_map(get_storage_path(), session_id, injected_ids)


def get_or_create_score(scores, lesson_id):
    """Get existing score entry or create default.

    New V2 fields (retired, retired_reason, retired_at) are backwards-compatible:
    existing entries without these keys get defaults via .get() in callers.
    """
    if lesson_id not in scores:
        scores[lesson_id] = {
            "boost": DEFAULT_BOOST,
            "ups": 0,
            "downs": 0,
            "blocked": False,
            "retired": False,
            "retired_reason": "",
            "retired_at": None,
        }
    return scores[lesson_id]


def apply_feedback(command):
    """Parse and apply a feedback command. Returns (success, message).

    Commands:
        +N  -- promote lesson #N from last injection (boost += 0.3, cap 3.0)
        -N  -- demote lesson #N (boost -= 0.4, floor 0.0)
        xN  -- block lesson #N permanently
        u ID -- unblock a lesson by ID (e.g., u L026)
    """
    command = command.strip()
    if not command:
        return False, "Empty command"

    scores = load_lesson_scores()
    last = load_last_injection()

    # Unblock command: u L026
    if command.startswith("u "):
        lesson_id = command[2:].strip().upper()
        if lesson_id in scores and scores[lesson_id].get("blocked"):
            scores[lesson_id]["blocked"] = False
            scores[lesson_id]["boost"] = DEFAULT_BOOST
            save_lesson_scores(scores)
            return True, f"Unblocked {lesson_id} (boost reset to {DEFAULT_BOOST})"
        return False, f"{lesson_id} is not blocked"

    # +N, -N, xN commands
    if len(command) < 2:
        return False, f"Unknown command: {command}"

    action = command[0]
    if action not in ("+", "-", "x"):
        return False, f"Unknown command: {command}"

    try:
        slot = command[1:]
        slot_num = int(slot)
    except ValueError:
        return False, f"Invalid slot number: {command}"

    slot_key = str(slot_num)
    if slot_key not in last:
        visible_slots = sum(1 for key in last if not key.startswith("_"))
        return False, (
            f"No lesson at slot #{slot_num} (last injection had {visible_slots} lessons)"
        )

    lesson_id = last[slot_key]
    entry = get_or_create_score(scores, lesson_id)

    if action == "+":
        entry["ups"] += 1
        entry["boost"] = min(entry["boost"] + BOOST_INCREMENT, BOOST_CAP)
        save_lesson_scores(scores)
        return (
            True,
            f"Promoted {lesson_id} (boost: {entry['boost']:.1f}x, ups: {entry['ups']})",
        )

    if action == "-":
        entry["downs"] += 1
        entry["boost"] = max(entry["boost"] - DEMOTE_DECREMENT, BOOST_FLOOR)
        save_lesson_scores(scores)
        return (
            True,
            f"Demoted {lesson_id} (boost: {entry['boost']:.1f}x, downs: {entry['downs']})",
        )

    if action == "x":
        entry["blocked"] = True
        entry["boost"] = 0.0
        save_lesson_scores(scores)
        return True, f"Blocked {lesson_id} permanently (use 'u {lesson_id}' to unblock)"

    return False, f"Unknown command: {command}"


def remove_from_curated(storage_path, lesson_id):
    """Retire a lesson from the active corpus. No-op if missing."""
    try:
        retire_lesson(storage_path, lesson_id)
    except Exception as exc:
        log.warning("Failed to retire %s from the active corpus: %s", lesson_id, exc)


def _trigger_full_revectorization():
    """Rebuild LanceDB from the curated lesson corpus after structural changes."""
    spawn_background_job("smartassist.tools.cleanup_and_vectorize", lock_name="vectorize", wait=True)


def find_recurring_lessons(user_context, session_id=None, max_age=900, min_coverage=0.6):
    """Return recently injected lesson IDs that the negative feedback restates.

    "never stash, keep the changes" right after the stash lesson was shown means the
    agent ignored a known lesson: a recurring mistake, not evidence the lesson is bad.
    """
    from smartassist.hooks.prompt_inject import build_idf, tokenize

    feedback_tokens = set(tokenize(user_context or ""))
    if not feedback_tokens:
        return []
    last = load_last_injection(session_id)
    if not last:
        return []
    injection_time = last.get("_timestamp", 0)
    if injection_time and (time.time() - injection_time) > max_age:
        return []
    injected = [v for k, v in last.items() if not k.startswith("_")]
    lessons = list_lessons(get_storage_path())
    texts = {lesson.get("id", ""): lesson.get("lesson", "") for lesson in lessons}
    idf = build_idf(lessons)
    max_idf = max(idf.values(), default=1.0)
    feedback_weight = sum(idf.get(t, max_idf) for t in feedback_tokens)
    recurring = []
    for lesson_id in injected:
        lesson_tokens = set(tokenize(texts.get(lesson_id, "")))
        shared = feedback_tokens & lesson_tokens
        # IDF weighting: sharing "stash" is evidence, sharing "keep"/"change" is not
        coverage = sum(idf.get(t, max_idf) for t in shared) / feedback_weight
        if coverage >= min_coverage:
            recurring.append(lesson_id)
    return recurring


def reinforce_recent_lessons(sentiment, max_age=900, session_id=None, only_ids=None):
    """Auto-boost or demote all recently injected lessons.

    Called directly by the hook — no Claude involvement needed.

    Returns list of (lesson_id, old_boost, new_boost, retired) tuples.
    Returns [] if no recent injection, stale, or recorded by another session.
    """
    last = load_last_injection(session_id)
    if not last:
        return []

    # Staleness check
    injection_time = last.get("_timestamp", 0)
    if injection_time and (time.time() - injection_time) > max_age:
        return []

    scores = load_lesson_scores()
    storage_path = get_storage_path()
    results = []
    needs_rebuild = False

    for key, lesson_id in last.items():
        if key.startswith("_"):
            continue
        if only_ids is not None and lesson_id not in only_ids:
            continue

        entry = get_or_create_score(scores, lesson_id)

        # Skip blocked/retired lessons
        if entry.get("blocked", False) or entry.get("retired", False):
            continue

        old_boost = entry["boost"]

        if sentiment == "positive":
            entry["ups"] += 1
            entry["boost"] = min(entry["boost"] + BOOST_INCREMENT, BOOST_CAP)
            retired = False
        else:
            entry["downs"] += 1
            entry["boost"] = max(entry["boost"] - DEMOTE_DECREMENT, BOOST_FLOOR)
            # Auto-retire: boost at 0.0 AND never been helpful
            retired = False
            if entry["boost"] <= BOOST_FLOOR and entry.get("ups", 0) == 0:
                entry["blocked"] = True
                entry["retired"] = True
                entry["retired_reason"] = (
                    "auto-retired: boost 0.0 with 0 positive feedback"
                )
                entry["retired_at"] = datetime.now().isoformat()
                retired = True
                remove_from_curated(storage_path, lesson_id)
                needs_rebuild = True

        results.append((lesson_id, old_boost, entry["boost"], retired))

    save_lesson_scores(scores)
    if needs_rebuild:
        _trigger_full_revectorization()
    return results


def add_to_curated(storage_path, lesson_text, category):
    """Append a lesson to the active corpus. Returns (new_id, None) or (None, error_msg)."""
    return add_lesson(storage_path, lesson_text, category, origin="lesson_feedback")


def normalize_feedback_sentiment(feedback_text, sentiment=""):
    normalized = sentiment.lower().strip() if sentiment else ""
    if normalized in {"positive", "negative"}:
        return normalized

    lower = str(feedback_text or "").strip().lower()
    positive_hints = (
        "good job",
        "great job",
        "nice job",
        "good use of",
        "great use of",
        "love how",
        "love the",
        "i like how",
        "i liked how",
        "thumbs up",
        "thumbs_up",
        "thumb-up",
        "thumb up",
        ":)",
        "👍",
        "+1",
    )
    negative_hints = (
        "dont ",
        "don't ",
        "never ",
        "wrong",
        "bad ",
        "thumbs down",
        "thumbs_down",
        "thumb-down",
        "thumb down",
        ":(",
        "👎",
        "-1",
        "we dont",
        "we don't",
        "should not",
    )
    if any(hint in lower for hint in positive_hints):
        return "positive"
    if any(hint in lower for hint in negative_hints):
        return "negative"
    return "negative"


def estimate_feedback_intensity(feedback_text):
    lower = str(feedback_text or "").lower()
    strong_hints = ("never", "always", "must", "we don't", "we dont", "should not")
    medium_hints = ("prefer", "avoid", "use", "don't", "dont")
    if any(hint in lower for hint in strong_hints):
        return 4
    if any(hint in lower for hint in medium_hints):
        return 3
    return 3


# ── Shared quality-gate constants (used by both hook path and MCP tools) ──

ACTION_VERBS = {
    # existing 31 verbs
    "use",
    "stop",
    "never",
    "always",
    "avoid",
    "prefer",
    "check",
    "run",
    "ensure",
    "include",
    "test",
    "verify",
    "add",
    "remove",
    "replace",
    "apply",
    "call",
    "import",
    "export",
    "wrap",
    "split",
    "move",
    "keep",
    "delete",
    "update",
    "follow",
    "mock",
    "assert",
    "validate",
    "configure",
    "set",
    "create",
    # new additions
    "don't",
    "do",
    "handle",
    "implement",
    "extract",
    "document",
    "define",
    "initialize",
}

GENERIC_STARTS = {
    "good job",
    "be careful",
    "remember to",
    "nice work",
    "well done",
    "great job",
    "bad job",
    "try to",
    "make sure to",
}

# ── Feedback transforms: (prefix, replacement) ───────────────────────────
# Matched longest-first. Only one prefix stripped per input.

_FEEDBACK_TRANSFORMS = [
    # "use of X" patterns — preserve the verb as "Use X"
    ("good use of ", "Use "),
    ("great use of ", "Use "),
    ("nice use of ", "Use "),
    ("excellent use of ", "Use "),
    # "job on X" patterns — strip completely
    ("good job on ", ""),
    ("great job on ", ""),
    ("nice job on ", ""),
    ("good job ", ""),
    ("great job ", ""),
    ("nice job ", ""),
    # "i like/love" patterns — strip, remaining text has the verb
    ("i like how you ", ""),
    ("i liked how you ", ""),
    ("i like the ", ""),
    ("i liked the ", ""),
    ("love how you ", ""),
    ("love the ", ""),
    # bare adjectives — strip
    ("good ", ""),
    ("great ", ""),
    ("nice ", ""),
    ("excellent ", ""),
    ("bad ", ""),
    ("poor ", ""),
    ("terrible ", ""),
]

# ── Contraction normalization ─────────────────────────────────────────────

_CONTRACTIONS = {
    "dont": "don't",
    "cant": "can't",
    "shouldnt": "shouldn't",
    "wouldnt": "wouldn't",
    "isnt": "isn't",
    "hasnt": "hasn't",
    "didnt": "didn't",
    "doesnt": "doesn't",
    "couldnt": "couldn't",
    "wont": "won't",
}


MIN_LESSON_CHARS = 15
MIN_LESSON_WORDS = 4
_VAGUE_WORDS = {
    "a", "an", "the", "it", "its", "this", "that", "these", "those", "them", "they",
    "again", "going", "here", "there", "now", "then", "ok", "okay", "please", "just",
    "like", "not", "no", "yes", "so", "and", "or", "but", "to", "of", "in", "on", "for",
    "with", "we", "you", "i", "me", "my", "our", "your", "is", "are", "was", "be", "all",
    "thing", "things", "way", "one", "more", "less", "good", "bad", "right", "wrong",
}


# Praise anywhere in the text means it describes what went well, not a rule
_PRAISE_MARKERS = re.compile(
    r"\bi (really )?(like|love|liked|loved) (how|that|the way)\b|\b(good|great|nice|awesome) (job|work)\b"
    r"|\bwell done\b|\bthank(s| you)\b"
)


def _has_concrete_subject(text):
    """True when the text names something beyond verbs and filler words."""
    words = re.findall(r"[a-z0-9_.@/-]+", text.lower().replace("'", ""))
    verbs = {v.replace("'", "") for v in ACTION_VERBS}
    return any(len(w) >= 3 and w not in _VAGUE_WORDS and w not in verbs for w in words)


def _context_to_lesson(user_context):
    """Convert user feedback context to an imperative lesson statement.

    Pipeline:
      1. Strip praise/complaint prefixes (preserving verbs where possible)
      2. Normalize contractions ("dont" → "don't")
      3. Sanitize conversational wrapping + capitalize + strip emojis
      4. Quality gate: >= 15 chars, >= 4 words, names a concrete subject
      5. Quality gate: no generic starts
      6. Quality gate: must contain action verb

    Returns None if the result fails any quality gate.
    """
    from smartassist.tools.cleanup_and_vectorize import sanitize_to_lesson

    text = user_context.strip()
    lower = text.lower()

    # 1. Apply praise/complaint transforms (longest prefix first)
    for prefix, replacement in sorted(
        _FEEDBACK_TRANSFORMS, key=lambda t: len(t[0]), reverse=True
    ):
        if lower.startswith(prefix):
            text = replacement + text[len(prefix) :]
            break

    # 2. Normalize contractions ("dont" → "don't")
    for informal, formal in _CONTRACTIONS.items():
        text = re.sub(r"\b" + informal + r"\b", formal, text, flags=re.IGNORECASE)

    # 3. Strip conversational wrapping + capitalize + strip emojis
    text = sanitize_to_lesson(text)

    # 4. Quality gate: a rule needs a few words and a concrete subject, so
    # "Never use npm here" passes and "ok do it" / "keep going" do not
    if len(text) < MIN_LESSON_CHARS or len(text.split()) < MIN_LESSON_WORDS:
        return None
    if not _has_concrete_subject(text) or _PRAISE_MARKERS.search(text.lower()):
        return None

    # 5. Quality gate: no generic starts
    text_lower = text.lower()
    for generic in GENERIC_STARTS:
        if text_lower.startswith(generic):
            return None

    # 6. Quality gate: must contain action verb
    has_verb = any(
        f" {verb} " in f" {text_lower} " or text_lower.startswith(f"{verb} ")
        for verb in ACTION_VERBS
    )
    if not has_verb:
        return None

    from smartassist.redact import redact_text

    return redact_text(text)


_CATEGORY_KEYWORDS = {
    "testing": [
        "test",
        "jest",
        "mock",
        "e2e",
        "coverage",
        "detox",
        "assertion",
        "spec",
    ],
    "git": ["git", "commit", "branch", "merge", "push", "rebase", "ticket"],
    "code_edit": [
        "style",
        "lint",
        "format",
        "component",
        "import",
        "color",
        "theme",
        "pattern",
        "refactor",
    ],
    "architecture": ["architecture", "structure", "directory", "module", "folder"],
    "security": ["security", "auth", "credential", "token", "secret", "env"],
    "debugging": ["debug", "error", "crash", "log", "stack trace"],
    "pr_review": ["pr", "review", "pull request", "approval"],
}


def _infer_category_from_text(text):
    """Infer category by keyword matching against the feedback text."""
    lower = text.lower()
    for cat, keywords in _CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if " " in kw:
                if kw in lower:
                    return cat
            elif len(kw) <= 3:
                if re.search(rf"\b{re.escape(kw)}\b", lower):
                    return cat
            else:
                if re.search(rf"\b{re.escape(kw)}", lower):
                    return cat
    return None


def infer_feedback_category(storage_path, feedback_text, category_hint=""):
    normalized = category_hint.lower().strip() if category_hint else ""
    if normalized in _CATEGORY_KEYWORDS:
        return normalized

    matched = _infer_category_from_text(feedback_text)
    if matched:
        return matched

    lessons = list_lessons(storage_path)
    lower = str(feedback_text or "").lower()
    for lesson in lessons:
        category = str(lesson.get("category") or "")
        lesson_text = str(lesson.get("lesson") or "").lower()
        if category and lesson_text and lesson_text in lower:
            return category

    return "code_edit"


def find_similar_lessons(storage_path, lesson_text, category="", *, limit=3):
    from smartassist.tools.cleanup_and_vectorize import normalize_text

    normalized_target = normalize_text(lesson_text)
    target_tokens = {token for token in normalized_target.split() if token}
    candidates = []

    for lesson in list_lessons(storage_path):
        lesson_id = str(lesson.get("id") or "")
        existing_text = str(lesson.get("lesson") or "")
        existing_category = str(lesson.get("category") or "")
        if not lesson_id or not existing_text:
            continue
        if category and existing_category and existing_category != category:
            continue

        normalized_existing = normalize_text(existing_text)
        existing_tokens = {token for token in normalized_existing.split() if token}
        if not existing_tokens or not target_tokens:
            continue

        overlap = target_tokens & existing_tokens
        union = target_tokens | existing_tokens
        similarity = len(overlap) / len(union) if union else 0.0
        exact = normalized_existing == normalized_target
        containment = (
            normalized_existing in normalized_target
            or normalized_target in normalized_existing
        )

        candidates.append(
            {
                "id": lesson_id,
                "lesson": existing_text,
                "category": existing_category,
                "similarity": similarity,
                "exact": exact,
                "containment": containment,
            }
        )

    candidates.sort(
        key=lambda item: (
            not item["exact"],
            not item["containment"],
            -item["similarity"],
            item["id"],
        )
    )
    return candidates[:limit]


def _infer_category(reinforcement_results, storage_path, user_context=""):
    """Infer lesson category from the feedback text, then boosted lessons, then default."""
    # 1. The feedback itself says what it is about
    if user_context:
        matched = _infer_category_from_text(user_context)
        if matched:
            return matched

    # 2. Majority vote from reinforced lessons
    if reinforcement_results:
        curated_map = {
            lesson.get("id", ""): lesson.get("category", "")
            for lesson in list_lessons(storage_path)
        }

        counts = {}
        for lid, _, _, _ in reinforcement_results:
            cat = curated_map.get(lid, "")
            if cat:
                counts[cat] = counts.get(cat, 0) + 1

        if counts:
            return max(counts.items(), key=lambda item: item[1])[0]

    return "code_edit"


def create_lesson_from_feedback(user_context, sentiment, reinforcement_results):
    """Create a lesson directly from user feedback context. No Claude involvement.

    Returns (new_id, lesson_text) or (None, None) if context is too vague.
    """
    lesson_text = _context_to_lesson(user_context)
    if not lesson_text:
        return None, None

    storage_path = get_storage_path()
    category = _infer_category(reinforcement_results, storage_path, user_context)

    new_id, error, _created = ensure_lesson(
        storage_path,
        lesson_text,
        category,
        origin="lesson_feedback",
    )
    if error:
        return None, None

    # Update Thompson Sampling for the new lesson's category
    try:
        from smartassist.thompson_sampling import ThompsonSamplingModel

        thompson = ThompsonSamplingModel(str(storage_path))
        if sentiment == "positive":
            thompson.record_success(category, 3)
        else:
            thompson.record_failure(category, 3)
    except Exception:
        pass

    signal = "thumbs_up" if sentiment == "positive" else "correction"
    append_feedback_event(
        storage_path,
        {
            "timestamp": time.time(),
            "signal": signal,
            "category": category,
            "intensity": 3,
            "query": "",
            "response": "",
            "correction": lesson_text,
            "context": f"hook-created from feedback: {user_context}",
            "provenance": {"source": "user", "via": "prompt_hook"},
        },
    )

    # A second thumbs-down should be able to stop the command in this session,
    # not only as text at the next SessionStart.
    if sentiment == "negative":
        try:
            from smartassist.boundary_packs import refresh_boundary_pack

            refresh_boundary_pack(storage_path)
        except Exception:
            log.exception("Could not promote repeated feedback into a gate rule")

    return new_id, lesson_text


def log_comparison_entry(
    storage_path, source, sentiment, feedback_context, lesson_text, passed_gates
):
    """Log a lesson draft to the comparison file for A/B analysis.

    Args:
        storage_path: Path to the data directory.
        source: "hook" or "claude"
        sentiment: "positive" or "negative"
        feedback_context: The user's original feedback context string.
        lesson_text: The lesson text (or None if gates failed).
        passed_gates: Whether it passed quality gates.
    """
    from smartassist.redact import redact_text

    entry = {
        "timestamp": time.time(),
        "source": source,
        "sentiment": sentiment,
        "feedback_context": redact_text(feedback_context),
        "lesson_text": redact_text(lesson_text),
        "passed_gates": passed_gates,
    }
    comparison_log = storage_path / "lesson_comparison.jsonl"
    try:
        with open(comparison_log, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def format_scores_table(scores=None):
    """Format all lesson scores as a readable table."""
    if scores is None:
        scores = load_lesson_scores()
    if not scores:
        return "No lesson scores recorded yet."

    lines = []
    lines.append(f"  {'ID':<6} {'Boost':>6} {'Ups':>4} {'Downs':>5} {'Status':<10}")
    lines.append(
        f"  {chr(9472) * 6} {chr(9472) * 6} {chr(9472) * 4} {chr(9472) * 5} {chr(9472) * 10}"
    )
    for lid in sorted(scores.keys()):
        s = scores[lid]
        status = "\033[31mBLOCKED\033[0m" if s.get("blocked") else "active"
        boost = f"{s.get('boost', 1.0):.1f}x"
        lines.append(
            f"  {lid:<6} {boost:>6} {s.get('ups', 0):>4} {s.get('downs', 0):>5} {status:<10}"
        )
    return "\n".join(lines)

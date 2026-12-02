import io
import json
import time
from unittest.mock import patch

import pytest

from smartassist.store import (
    add_lesson,
    append_feedback_event,
    auto_merge_duplicate_lessons_in_store,
    coerce_score_float,
    list_search_documents,
    load_last_rag_results,
    load_lesson_scores_dict,
    save_last_rag_results,
    save_lesson_scores_dict,
    search_projection_documents,
)


def test_coerce_score_float_keeps_the_zero_floor():
    assert coerce_score_float(0) == 0.0
    assert coerce_score_float(0.0) == 0.0
    assert coerce_score_float(None) == 1.0
    assert coerce_score_float("") == 1.0
    assert coerce_score_float(2.5) == 2.5


def _score(boost, *, ups, downs):
    return {
        "boost": boost,
        "ups": ups,
        "downs": downs,
        "blocked": False,
        "retired": False,
        "retired_reason": "",
        "retired_at": None,
    }


class TestSearchProjectionDocuments:
    def test_source_type_filter_returns_only_events(self, set_data_dir):
        storage = set_data_dir / "data"
        add_lesson(
            storage,
            "Always use semantic theme tokens instead of hardcoded hex values",
            "code_edit",
        )
        append_feedback_event(
            storage,
            {
                "timestamp": time.time(),
                "signal": "correction",
                "category": "code_edit",
                "intensity": 4,
                "correction": "Use semantic theme tokens instead of hardcoded hex values",
                "context": "Last time hardcoded styles broke theme switching",
            },
        )

        results, meta = search_projection_documents(
            storage,
            "semantic theme tokens hardcoded hex values",
            top_k=5,
            source_types=["event"],
        )

        assert results
        assert all(result["source_type"] == "event" for result in results)
        assert meta["source_type_filter_used"] == ["event"]

    def test_identical_lesson_and_event_both_remain_distinct(self, set_data_dir):
        storage = set_data_dir / "data"
        lesson_text = "Always use semantic theme tokens instead of hardcoded hex values"

        add_lesson(storage, lesson_text, "code_edit")
        append_feedback_event(
            storage,
            {
                "timestamp": time.time(),
                "signal": "correction",
                "category": "code_edit",
                "intensity": 4,
                "correction": lesson_text,
                "context": "Last time hardcoded styles broke theme switching",
            },
        )

        docs = list_search_documents(storage)
        assert {doc["source_type"] for doc in docs} >= {"lesson", "event"}

    def test_zero_boost_is_stored_and_ranks_below_the_default(self, set_data_dir):
        """A demotion to the floor must stay 0, not snap back to the default 1.0."""
        storage = set_data_dir / "data"
        demoted, err = add_lesson(
            storage,
            "Regenerate derived schema files before every migration",
            "testing",
        )
        kept, err_kept = add_lesson(
            storage,
            "Regenerate derived schema files before every migration run",
            "testing",
        )
        assert err is None and err_kept is None

        save_lesson_scores_dict(
            storage,
            {
                demoted: _score(0.0, ups=2, downs=5),
                kept: _score(1.0, ups=0, downs=0),
            },
        )

        stored = load_lesson_scores_dict(storage)
        assert stored[demoted]["boost"] == 0.0
        assert stored[kept]["boost"] == 1.0

        results, _meta = search_projection_documents(
            storage,
            "regenerate derived schema files before migration",
            top_k=5,
        )
        by_id = {result["source_id"]: result for result in results}
        assert by_id[demoted]["boost"] == 0.0
        assert by_id[kept]["score"] > by_id[demoted]["score"]

    def test_search_ranking_uses_the_hook_bounded_boost(self, set_data_dir):
        """A floor boost still ranks, and a cap cannot triple the lexical score."""
        from smartassist.hooks.prompt_inject import boost_factor

        storage = set_data_dir / "data"
        lesson_id, err = add_lesson(
            storage,
            "Regenerate derived schema files before every migration",
            "testing",
        )
        assert err is None
        query = "regenerate derived schema files before migration"

        def score_for(boost):
            save_lesson_scores_dict(storage, {lesson_id: _score(boost, ups=1, downs=0)})
            results, _meta = search_projection_documents(storage, query, top_k=5)
            match = next(result for result in results if result["source_id"] == lesson_id)
            assert match["boost"] == boost
            return match["score"]

        neutral = score_for(1.0)
        floor = score_for(0.0)
        capped = score_for(3.0)

        assert floor == pytest.approx(neutral * boost_factor(0.0))
        assert capped == pytest.approx(neutral * boost_factor(3.0))
        assert floor > 0
        assert capped < neutral * 3

    def test_auto_merge_keeps_a_zero_boost_floor(self, set_data_dir):
        storage = set_data_dir / "data"
        survivor, err = add_lesson(
            storage,
            "Write the migration before editing the generated client",
            "testing",
        )
        duplicate, err_dup = add_lesson(
            storage,
            "Write the migration before editing generated clients",
            "testing",
        )
        assert err is None and err_dup is None
        save_lesson_scores_dict(
            storage,
            {
                survivor: _score(0.0, ups=2, downs=4),
                duplicate: _score(0.0, ups=1, downs=3),
            },
        )

        merged, merge_err = auto_merge_duplicate_lessons_in_store(
            storage, survivor, [duplicate]
        )

        assert merge_err is None
        assert merged == [duplicate]
        scores = load_lesson_scores_dict(storage)
        assert scores[survivor]["boost"] == 0.0
        assert scores[survivor]["ups"] == 3
        assert scores[survivor]["downs"] == 7


class TestLastRagResultsState:
    def test_save_and_load_last_rag_results(self, set_data_dir):
        storage = set_data_dir / "data"

        save_last_rag_results(
            storage,
            [
                {"id": "L001", "score": 0.8},
                {"id": "L002", "score": 0.4},
            ],
        )

        results = load_last_rag_results(storage, max_age=900)

        assert [result["id"] for result in results] == ["L001", "L002"]
        assert results[0]["score"] == 0.8
        assert all("injection_timestamp" in result for result in results)


class TestPromptInjectDualMemory:
    def test_hook_includes_episodic_memory_even_when_lessons_dominate(
        self, set_data_dir, capsys
    ):
        from smartassist.hooks.prompt_inject import main

        storage = set_data_dir / "data"
        add_lesson(
            storage,
            "Always use semantic theme tokens instead of hardcoded hex values in styles",
            "code_edit",
        )
        add_lesson(
            storage,
            "Use semantic color tokens from the theme in all styles",
            "code_edit",
        )
        add_lesson(
            storage,
            "Keep style constants in a dedicated styles.ts file",
            "code_edit",
        )
        append_feedback_event(
            storage,
            {
                "timestamp": time.time(),
                "signal": "correction",
                "category": "code_edit",
                "intensity": 4,
                "correction": "Use semantic theme tokens instead of hardcoded hex values",
                "context": "Last time hardcoded styles broke theme switching",
            },
        )

        hook_input = json.dumps(
            {
                "prompt": "did you use semantic theme tokens in the styles file or hardcoded hex values",
                "session_id": "memalign-test",
            }
        )
        with patch("sys.stdin", io.StringIO(hook_input)):
            main()

        captured = capsys.readouterr()
        output = json.loads(captured.out.strip())
        context = output["hookSpecificOutput"]["additionalContext"]
        assert "Project-specific rules (apply these):" in context
        assert "Past corrections on similar work:" in context
        assert "theme switching" in context

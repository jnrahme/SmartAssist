from unittest.mock import patch

from smartassist.mcp_server import _write_to_live_log
from smartassist.tools.generate_dashboard import main, _parse_live_log


def test_dashboard_reads_active_sqlite_lessons_without_vector_cache(tmp_path):
    from smartassist import store
    from smartassist.tools.generate_dashboard import get_db_stats

    active_id, error = store.add_lesson(tmp_path, "Use project theme tokens", "code_edit")
    assert error is None
    retired_id, error = store.add_lesson(tmp_path, "Use the old theme", "code_edit")
    assert error is None
    store.retire_lesson(tmp_path, retired_id)
    with patch("smartassist.tools.generate_dashboard.get_storage_path", return_value=tmp_path):
        stats = get_db_stats()
    assert stats["healthy"] is True
    assert stats["count"] == 1
    assert stats["lessons"][0]["id"] == active_id
    assert stats["categories"] == {"code_edit": 1}


def test_empty_dashboard_explains_first_steps_and_preserves_script_boundary(tmp_path):
    from smartassist.tools.generate_dashboard import generate_html

    lesson = "Keep literal </script><script>alert('lesson')</script> as text"
    with patch("smartassist.tools.generate_dashboard.get_storage_path", return_value=tmp_path):
        page = generate_html(
            {"count": 1, "healthy": True, "lessons": [{"lesson": lesson, "category": "testing", "context": ""}]},
            {"total": 0}, {},
            {"total": 0, "hit_rate": 0, "avg_latency": 0},
            {"synced": False}, {"registered": False},
        )
    assert "Memory available" in page
    assert "Waiting for your first correction" in page
    assert "Optional; lexical search works without it" in page
    assert '<label for="searchInput">' in page
    assert "No lessons yet." in page
    assert lesson not in page
    assert r"\u003c/script>" in page


def test_dashboard_usage_accepts_timezone_aware_and_invalid_event_dates(tmp_path):
    import json
    from datetime import datetime, timezone
    from smartassist.tools.generate_dashboard import get_usage_stats

    events = [
        {"timestamp": datetime.now(timezone.utc).isoformat(), "tool": "rag_search", "query": "theme", "results_count": 1},
        {"timestamp": "invalid", "tool": "rag_search", "query": "tests", "results_count": 0},
        {"timestamp": datetime.now().timestamp(), "tool": "rag_search", "query": "commits", "results_count": 1},
        {"timestamp": None, "tool": "rag_search", "query": "docs", "results_count": 0},
    ]
    (tmp_path / "usage_log.jsonl").write_text("\n".join(json.dumps(item) for item in events))
    with (
        patch("smartassist.tools.generate_dashboard.get_storage_path", return_value=tmp_path),
        patch("smartassist.tools.generate_dashboard._sync_external_activity"),
    ):
        stats = get_usage_stats()
    assert stats["total"] == 4
    assert stats["last_24h"] == 2
    assert stats["last_7d"] == 2
    assert stats["recent"][1]["time"] == "Unknown"
    assert stats["recent"][2]["time"] != "Unknown"
    assert stats["recent"][3]["time"] == "Unknown"


def test_unreadable_memory_renders_repair_guidance_instead_of_crashing(tmp_path):
    from smartassist.tools.generate_dashboard import _collect_and_generate

    (tmp_path / "smartassist.db").write_bytes(b"not a sqlite database")
    with (
        patch("smartassist.tools.generate_dashboard.get_storage_path", return_value=tmp_path),
        patch("smartassist.tools.generate_dashboard._sync_external_activity"),
        patch("smartassist.tools.generate_dashboard.get_mcp_status", return_value={"registered": False}),
    ):
        page = _collect_and_generate()
    assert "Project memory could not be read" in page
    assert "smartassist doctor" in page
    assert "Category scores are unavailable" in page


class TestGenerateDashboardMain:
    def test_default_mode_ensures_running(self, capsys):
        with (
            patch("sys.argv", ["smartassist", "dashboard"]),
            patch(
                "smartassist.tools.generate_dashboard.ensure_dashboard_running",
                return_value={"url": "http://localhost:3005"},
            ) as mock_ensure,
        ):
            assert main() == 0

        mock_ensure.assert_called_once_with(preferred_port=3000, open_browser=True)
        assert "Dashboard ready at: http://localhost:3005" in capsys.readouterr().out

    def test_stop_mode_uses_runtime_stop(self, capsys):
        with (
            patch("sys.argv", ["smartassist", "dashboard", "--stop"]),
            patch(
                "smartassist.tools.generate_dashboard.stop_dashboard",
                return_value=(True, "Dashboard stopped."),
            ) as mock_stop,
        ):
            assert main() == 0

        mock_stop.assert_called_once_with()
        assert "Dashboard stopped." in capsys.readouterr().out


class TestGenerateDashboardLiveFeed:
    def test_parses_timestamped_mcp_search_event(self, tmp_path):
        _write_to_live_log(
            tmp_path, "search", 'rag_search "theme colors" -> 2 result(s)'
        )

        with (
            patch(
                "smartassist.tools.generate_dashboard.get_storage_path",
                return_value=tmp_path,
            ),
            patch(
                "smartassist.tools.generate_dashboard.sync_codex_activity"
            ) as mock_sync,
        ):
            events = _parse_live_log()

        assert len(events) == 1
        assert events[0]["type"] == "search"
        assert "theme colors" in events[0]["description"]
        mock_sync.assert_called_once_with()

    def test_parses_timestamped_mcp_dashboard_event(self, tmp_path):
        _write_to_live_log(tmp_path, "dashboard", "rag_dashboard snapshot opened")

        with (
            patch(
                "smartassist.tools.generate_dashboard.get_storage_path",
                return_value=tmp_path,
            ),
            patch(
                "smartassist.tools.generate_dashboard.sync_codex_activity"
            ) as mock_sync,
        ):
            events = _parse_live_log()

        assert len(events) == 1
        assert events[0]["type"] == "tool"
        assert "rag_dashboard" in events[0]["description"]
        mock_sync.assert_called_once_with()

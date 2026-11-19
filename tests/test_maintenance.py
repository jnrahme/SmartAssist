"""Maintenance previews preserve logs and caches; normal runs retain cleanup."""

import json

from smartassist.tools import maintenance


def _rotation_fixture(set_data_dir, monkeypatch):
    storage = set_data_dir / "data"
    feedback = storage / "feedback_log.jsonl"
    feedback.write_text("".join(json.dumps({"line": i}) + "\n" for i in range(6)))
    counter = storage / "vectorization_log.json"
    counter.write_text(json.dumps({"total_vectorized": 6}))
    monkeypatch.setattr(maintenance, "FEEDBACK_LOG_MAX_LINES", 4)
    monkeypatch.setattr(maintenance, "FEEDBACK_LOG_KEEP_LINES", 2)
    return storage, feedback, counter


def test_dry_run_preserves_oversized_feedback_and_skips_cache_compaction(set_data_dir, monkeypatch, capsys):
    storage, feedback, counter = _rotation_fixture(set_data_dir, monkeypatch)
    before = {path.name: path.read_bytes() for path in storage.iterdir()}
    checks = []
    monkeypatch.setattr("sys.argv", ["smartassist", "maintenance", "--dry-run"])
    monkeypatch.setattr(maintenance, "check_staleness", lambda dry_run: checks.append(dry_run))

    def unexpected_compaction():
        raise AssertionError("A preview must not compact the vector cache")

    monkeypatch.setattr(maintenance, "compact_database", unexpected_compaction)
    maintenance.main()

    assert checks == [True]
    assert {path.name: path.read_bytes() for path in storage.iterdir()} == before
    assert len(feedback.read_text().splitlines()) == 6
    assert json.loads(counter.read_text())["total_vectorized"] == 6
    assert "Skipped vector compaction and feedback log rotation" in capsys.readouterr().out


def test_normal_maintenance_still_compacts_and_rotates_feedback(set_data_dir, monkeypatch):
    storage, feedback, counter = _rotation_fixture(set_data_dir, monkeypatch)
    checks = []
    compacted = []
    monkeypatch.setattr("sys.argv", ["smartassist", "maintenance"])
    monkeypatch.setattr(maintenance, "check_staleness", lambda dry_run: checks.append(dry_run))
    monkeypatch.setattr(maintenance, "compact_database", lambda: compacted.append(True))

    maintenance.main()

    assert checks == [False]
    assert compacted == [True]
    assert len(feedback.read_text().splitlines()) == 2
    assert len(list(storage.glob("feedback_log.jsonl.*.bak"))) == 1
    assert json.loads(counter.read_text())["total_vectorized"] == 2

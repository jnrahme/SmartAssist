import json
import sys

from smartassist import cli
from smartassist.config import get_storage_path
from smartassist.hooks.prompt_inject import tokenize
from smartassist.jsonl_sync import export_state, lesson_text, sync
from smartassist.store import (
    list_lessons,
    load_lesson_scores_dict,
    load_reliabilities_dict,
    save_lesson_scores_dict,
    save_reliabilities_dict,
)


def _write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


ROWS = [
    {"id": "L-0001", "category": "gate", "title": "Stale generated files failed the gate",
     "prevention_rule": "Regenerate derived files before every gate run."},
    {"id": "L-0002", "category": "git", "title": "Push work early.", "prevention_rule": "Push work early."},
]


def test_lesson_text_combines_title_and_rule():
    assert lesson_text(ROWS[0]) == (
        "Stale generated files failed the gate. Rule: Regenerate derived files before every gate run."
    )
    assert lesson_text(ROWS[1]) == "Push work early."
    assert lesson_text({"lesson": "Exact text"}) == "Exact text"
    assert lesson_text({"title": "T", "prevention_rule": "Do X.", "what_happened": "Y broke."}) == (
        "T. Rule: Do X. Context: Y broke."
    )


def test_sync_imports_by_id_updates_and_retires(tmp_path):
    storage = get_storage_path()
    src = tmp_path / "lessons.jsonl"
    _write(src, ROWS)
    first = sync(storage, src)
    assert first["added"] == 2
    assert {l["id"] for l in list_lessons(storage)} == {"L-0001", "L-0002"}

    again = sync(storage, src)
    assert again["added"] == 0 and again["unchanged"] == 2

    changed = [dict(ROWS[0], prevention_rule="Run the generator, then the gate.")]
    _write(src, changed)
    third = sync(storage, src)
    assert third["updated"] == 1 and third["retired"] == 1
    active = {l["id"]: l["lesson"] for l in list_lessons(storage)}
    assert list(active) == ["L-0001"]
    assert "Run the generator" in active["L-0001"]


def test_feedback_state_survives_a_fresh_store(tmp_path, monkeypatch):
    storage = get_storage_path()
    src = tmp_path / "lessons.jsonl"
    _write(src, ROWS)
    sync(storage, src)
    scores = load_lesson_scores_dict(storage)
    scores["L-0001"].update(ups=3, boost=1.6)
    save_lesson_scores_dict(storage, scores)
    save_reliabilities_dict(storage, {"gate": {"alpha": 4.0, "beta": 1.0, "total_samples": 3}})
    sync(storage, src)  # writes the state sidecar
    state_file = tmp_path / "lessons.smartassist-state.json"
    assert json.loads(state_file.read_text())["scores"]["L-0001"]["ups"] == 3

    fresh = tmp_path / "fresh" / ".claude" / "smartassist"
    (fresh / "data").mkdir(parents=True)
    monkeypatch.setenv("SMARTASSIST_DATA_DIR", str(fresh))
    result = sync(get_storage_path(), src)
    assert result["state_merged"] >= 1
    assert load_lesson_scores_dict(get_storage_path())["L-0001"]["ups"] == 3
    assert export_state(get_storage_path())["scores"]["L-0001"]["boost"] == 1.6
    assert load_reliabilities_dict(get_storage_path())["gate"]["alpha"] == 4.0


def test_sync_jsonl_cli(tmp_path, monkeypatch, capsys):
    src = tmp_path / "lessons.jsonl"
    _write(src, ROWS)
    monkeypatch.setattr(sys, "argv", ["smartassist", "sync-jsonl", str(src)])
    assert cli.cmd_sync_jsonl() == 0
    assert "2 added" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["smartassist", "sync-jsonl", str(tmp_path / "missing.jsonl")])
    assert cli.cmd_sync_jsonl() == 1


def test_tokenize_drops_sentence_ending_dots():
    assert tokenize("Briefs were too granular. Rule") == tokenize("briefs were too granular rule")
    assert "package.json" in tokenize("edit package.json")

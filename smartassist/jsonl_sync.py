"""Sync SmartAssist memory with a git-tracked lessons JSONL file.

The JSONL file is the source of truth for lesson content. SmartAssist keeps the
search index and the learned feedback (boost, ups/downs, per-lesson Thompson state, category reliability), and
that learned state round-trips through a small JSON sidecar so a fresh install
(for example after a machine reset) can be rebuilt from git alone.

Each JSONL record needs an ``id``. Lesson text comes from ``lesson`` if present,
otherwise from ``title`` plus ``prevention_rule``. ``category`` is kept as is.
Records with ``"state": "retired"`` are skipped.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from smartassist.config import atomic_write_json
from smartassist.store import (
    _canonical_hash,
    _rebuild_search_projection,
    export_lessons,
    export_reliability,
    export_scores,
    open_store,
)

STATE_VERSION = 1


def lesson_text(record: dict[str, Any]) -> str:
    """Lesson text for search: lesson, or title + rule, plus what happened as context."""
    if record.get("lesson"):
        text = str(record["lesson"]).strip()
    else:
        title = str(record.get("title") or "").strip()
        rule = str(record.get("prevention_rule") or "").strip()
        if not rule or rule.startswith(title.rstrip(".:")):
            text = rule or title
        elif not title:
            text = rule
        else:
            text = f"{title.rstrip('.')}. Rule: {rule}"
    what = str(record.get("what_happened") or record.get("context") or "").strip()
    if what and what not in text:
        text = f"{text} Context: {what[:400]}"
    return text


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError as exc:
            raise ValueError(f"{path}:{n}: invalid JSON ({exc})") from exc
    return rows


def import_jsonl(storage: Path, path: Path) -> dict[str, int]:
    """Upsert lessons from ``path`` under their own ids; retire ones removed from the file."""
    from smartassist.thompson_rerank import ensure_thompson_table

    origin = f"jsonl:{Path(path).name}"
    wanted = {}
    for r in read_jsonl(path):
        lid = str(r.get("id") or "").strip().upper()
        text = lesson_text(r)
        if lid and text and r.get("state", "active") == "active":
            wanted[lid] = (text, str(r.get("category") or "general"))
    counts = {"added": 0, "updated": 0, "unchanged": 0, "retired": 0}
    now = time.time()
    with open_store(storage) as conn:
        ensure_thompson_table(conn)
        existing = {
            row["lesson_id"]: row
            for row in conn.execute("SELECT lesson_id, text, category_key, state, origin FROM lessons")
        }
        for lid, (text, cat) in wanted.items():
            row = existing.get(lid)
            if row is None:
                conn.execute(
                    "INSERT INTO lessons(lesson_id, text, category_key, state, origin, created_at, updated_at, content_hash)"
                    " VALUES (?, ?, ?, 'active', ?, ?, ?, ?)",
                    (lid, text, cat, origin, now, now, _canonical_hash(text, cat)),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO lesson_scores(lesson_id, boost, ups, downs, blocked, retired) VALUES (?, 1.0, 0, 0, 0, 0)",
                    (lid,),
                )
                counts["added"] += 1
            elif row["text"] != text or row["category_key"] != cat or row["state"] != "active":
                conn.execute(
                    "UPDATE lessons SET text = ?, category_key = ?, state = 'active', origin = ?, updated_at = ?,"
                    " content_hash = ?, retired_reason = NULL, retired_at = NULL WHERE lesson_id = ?",
                    (text, cat, origin, now, _canonical_hash(text, cat), lid),
                )
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1
        for lid, row in existing.items():
            if row["origin"] == origin and row["state"] == "active" and lid not in wanted:
                conn.execute(
                    "UPDATE lessons SET state = 'retired', retired_reason = ?, retired_at = ?, updated_at = ?"
                    " WHERE lesson_id = ?",
                    (f"removed from {Path(path).name}", time.strftime("%Y-%m-%dT%H:%M:%S"), now, lid),
                )
                counts["retired"] += 1
        _rebuild_search_projection(conn)
        export_lessons(conn, storage)
        export_scores(conn, storage)
        conn.commit()
    return counts


def export_state(storage: Path) -> dict[str, Any]:
    """Learned feedback state as plain JSON (no lesson text)."""
    from smartassist.thompson_rerank import ensure_thompson_table

    with open_store(storage) as conn:
        ensure_thompson_table(conn)
        scores = {
            r["lesson_id"]: {"boost": r["boost"], "ups": r["ups"], "downs": r["downs"], "blocked": bool(r["blocked"])}
            for r in conn.execute("SELECT lesson_id, boost, ups, downs, blocked FROM lesson_scores ORDER BY lesson_id")
            if r["ups"] or r["downs"] or r["blocked"] or abs(r["boost"] - 1.0) > 1e-9
        }
        thompson = {
            f"{r['lesson_id']}|{r['context_key']}": {
                "alpha": r["alpha"], "beta": r["beta"], "last_updated": r["last_updated"],
                "injection_count": r["injection_count"],
            }
            for r in conn.execute(
                "SELECT lesson_id, context_key, alpha, beta, last_updated, injection_count FROM lesson_thompson"
                " ORDER BY lesson_id, context_key"
            )
            if abs(r["alpha"] - 1.0) > 1e-9 or abs(r["beta"] - 1.0) > 1e-9
        }
        reliability = {
            r["category_key"]: {
                "alpha": r["alpha"], "beta": r["beta"], "last_updated": r["last_updated"],
                "total_samples": r["total_samples"],
            }
            for r in conn.execute(
                "SELECT category_key, alpha, beta, last_updated, total_samples FROM category_reliability ORDER BY category_key"
            )
        }
    return {"version": STATE_VERSION, "scores": scores, "thompson": thompson, "reliability": reliability}


def merge_state(storage: Path, state: dict[str, Any]) -> int:
    """Merge a saved state into the store. Keeps whichever side has more evidence."""
    from smartassist.thompson_rerank import ensure_thompson_table

    merged = 0
    with open_store(storage) as conn:
        ensure_thompson_table(conn)
        for lid, s in (state.get("scores") or {}).items():
            row = conn.execute("SELECT ups, downs FROM lesson_scores WHERE lesson_id = ?", (lid,)).fetchone()
            if row is not None and row["ups"] + row["downs"] >= s.get("ups", 0) + s.get("downs", 0):
                continue
            conn.execute(
                "INSERT INTO lesson_scores(lesson_id, boost, ups, downs, blocked, retired) VALUES (?, ?, ?, ?, ?, 0)"
                " ON CONFLICT(lesson_id) DO UPDATE SET boost = excluded.boost, ups = excluded.ups,"
                " downs = excluded.downs, blocked = excluded.blocked",
                (lid, float(s.get("boost", 1.0)), int(s.get("ups", 0)), int(s.get("downs", 0)), 1 if s.get("blocked") else 0),
            )
            merged += 1
        for key, t in (state.get("thompson") or {}).items():
            lid, _, ctx = key.partition("|")
            row = conn.execute(
                "SELECT last_updated FROM lesson_thompson WHERE lesson_id = ? AND context_key = ?", (lid, ctx or "_global")
            ).fetchone()
            if row is not None and row["last_updated"] >= t.get("last_updated", 0):
                continue
            conn.execute(
                "INSERT INTO lesson_thompson(lesson_id, context_key, alpha, beta, last_updated, injection_count)"
                " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(lesson_id, context_key) DO UPDATE SET alpha = excluded.alpha,"
                " beta = excluded.beta, last_updated = excluded.last_updated, injection_count = excluded.injection_count",
                (lid, ctx or "_global", float(t.get("alpha", 1.0)), float(t.get("beta", 1.0)),
                 float(t.get("last_updated", time.time())), int(t.get("injection_count", 0))),
            )
            merged += 1
        for cat, c in (state.get("reliability") or {}).items():
            row = conn.execute(
                "SELECT total_samples FROM category_reliability WHERE category_key = ?", (cat,)
            ).fetchone()
            if row is not None and row["total_samples"] >= c.get("total_samples", 0):
                continue
            conn.execute(
                "INSERT INTO category_reliability(category_key, alpha, beta, last_updated, total_samples)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(category_key) DO UPDATE SET alpha = excluded.alpha,"
                " beta = excluded.beta, last_updated = excluded.last_updated, total_samples = excluded.total_samples",
                (cat, float(c.get("alpha", 1.0)), float(c.get("beta", 1.0)),
                 float(c.get("last_updated", time.time())), int(c.get("total_samples", 0))),
            )
            merged += 1
        _rebuild_search_projection(conn)
        export_scores(conn, storage)
        export_reliability(conn, storage)
        conn.commit()
    return merged


def sync(storage: Path, jsonl_path: Path, state_path: Path | None = None) -> dict[str, Any]:
    """Import lessons, merge saved feedback state, then write the merged state back."""
    counts = import_jsonl(storage, jsonl_path)
    state_path = Path(state_path) if state_path else Path(jsonl_path).with_suffix(".smartassist-state.json")
    merged = 0
    if state_path.exists():
        merged = merge_state(storage, json.loads(state_path.read_text() or "{}"))
    atomic_write_json(state_path, export_state(storage))
    return {**counts, "state_merged": merged, "state_path": str(state_path)}

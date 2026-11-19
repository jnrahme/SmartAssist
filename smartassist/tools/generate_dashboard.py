#!/usr/bin/env python3
"""
Generate a live HTML dashboard from current SmartAssist data.
Opens in the default browser when run.

Usage:
    smartassist dashboard [--output PATH]
"""

import html
import json
import os
import webbrowser
import sys
from pathlib import Path
from datetime import datetime, timedelta
from collections import Counter
from urllib.parse import parse_qs, urlsplit

from smartassist.claude_config import get_mcp_status as get_shared_mcp_status
from smartassist.codex_activity import sync_codex_activity
from smartassist.config import get_storage_path
from smartassist.store import list_lessons, list_feedback_events, load_reliabilities_dict
from smartassist.ui import REPORT_NAV, REPORT_STYLES


def _sync_external_activity():
    try:
        sync_codex_activity()
    except Exception:
        pass


from smartassist.dashboard_runtime import (
    DASHBOARD_PORT_ATTEMPTS,
    DEFAULT_DASHBOARD_PORT,
    clear_dashboard_state,
    dashboard_lock,
    dashboard_url,
    ensure_dashboard_running,
    get_running_dashboard,
    stop_dashboard,
    write_dashboard_state,
)


def get_db_stats():
    """Read active project lessons from SQLite, independently of optional caches."""
    try:
        lessons = list_lessons(get_storage_path())
        categories = Counter(lesson.get("category", "unknown") for lesson in lessons)
        return {
            "count": len(lessons),
            "categories": dict(categories.most_common()),
            "correction_pct": 0,
            "healthy": True,
            "lessons": [dict(item, context="") for item in lessons],
        }
    except Exception as exc:
        return {"count": 0, "categories": {}, "correction_pct": 0,
                "healthy": False, "error": str(exc), "lessons": []}


def get_feedback_stats():
    """Count the canonical correction history; empty history is a normal state."""
    try:
        events = list_feedback_events(get_storage_path())
    except Exception as exc:
        return {"total": 0, "clean": 0, "dupes": 0, "by_cat": {}, "by_sig": {}, "error": str(exc)}
    return {
        "total": len(events), "clean": len(events), "dupes": 0,
        "by_cat": dict(Counter(item.get("category", "unknown") for item in events)),
        "by_sig": dict(Counter(item.get("signal", "unknown") for item in events)),
    }


def get_reliability_scores():
    """Read category reliability, distinct from per-lesson retrieval ranking."""
    scores = {}
    try:
        categories = load_reliabilities_dict(get_storage_path())
    except Exception:
        return scores
    for name, row in categories.items():
        alpha, beta = row.get("alpha", 1), row.get("beta", 1)
        scores[name] = alpha / (alpha + beta) if alpha + beta else 0.5
    return dict(sorted(scores.items(), key=lambda item: -item[1]))


def get_usage_stats():
    """Get usage evidence stats."""
    _sync_external_activity()
    storage_path = get_storage_path()
    usage_log = storage_path / "usage_log.jsonl"

    if not usage_log.exists():
        return {
            "total": 0,
            "searches": 0,
            "dashboards": 0,
            "hit_rate": 0,
            "avg_latency": 0,
            "recent": [],
            "last_7d": 0,
            "last_24h": 0,
            "avg_lessons": 0,
            "enriched_count": 0,
        }

    events = []
    with open(usage_log, "r") as f:
        for line in f:
            if line.strip():
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    searches = [e for e in events if e.get("tool") == "rag_search"]
    dashboards = [e for e in events if e.get("tool") == "rag_dashboard"]
    with_results = sum(1 for s in searches if s.get("results_count", 0) > 0)
    hit_rate = with_results / len(searches) * 100 if searches else 0
    latencies = [s.get("latency_ms", 0) for s in searches if s.get("latency_ms")]
    avg_lat = sum(latencies) / len(latencies) if latencies else 0

    now = datetime.now().timestamp()

    def event_datetime(event):
        try:
            raw = event.get("timestamp", "")
            return (datetime.fromtimestamp(raw) if isinstance(raw, (int, float)) else
                    datetime.fromisoformat(str(raw).replace("Z", "+00:00")))
        except (ValueError, TypeError, OverflowError, OSError):
            return None

    def within_days(event, days):
        event_time = event_datetime(event)
        return event_time is not None and now - timedelta(days=days).total_seconds() <= event_time.timestamp() <= now

    last_7d = sum(within_days(event, 7) for event in events)
    last_24h = sum(within_days(event, 1) for event in events)

    recent = []
    for s in searches[-10:]:
        event_time = event_datetime(s)
        entry = {
            "time": event_time.astimezone().strftime("%H:%M:%S") if event_time else "Unknown",
            "query": s.get("query", "?")[:60],
            "results": s.get("results_count", 0),
            "latency": s.get("latency_ms", 0),
        }
        if "lessons" in s:
            entry["lessons"] = s["lessons"]
        if "search_meta" in s:
            entry["search_meta"] = s["search_meta"]
        recent.append(entry)

    enriched = [e for e in events if "search_meta" in e]
    avg_lessons = 0
    if enriched:
        avg_lessons = sum(len(e.get("lessons", [])) for e in enriched) / len(enriched)

    return {
        "total": len(events),
        "searches": len(searches),
        "dashboards": len(dashboards),
        "hit_rate": hit_rate,
        "avg_latency": avg_lat,
        "recent": recent,
        "last_7d": last_7d,
        "last_24h": last_24h,
        "avg_lessons": avg_lessons,
        "enriched_count": len(enriched),
    }


def get_sync_status():
    """Get vectorization sync status."""
    storage_path = get_storage_path()
    vectorization_log = storage_path / "vectorization_log.json"
    feedback_log = storage_path / "feedback_log.jsonl"

    if not vectorization_log.exists():
        return {
            "synced": False,
            "last_time": "never",
            "vectorized": 0,
            "in_db": 0,
            "pending": 0,
        }

    with open(vectorization_log) as f:
        vlog = json.load(f)

    last_time = vlog.get("last_vectorization", "unknown")
    total_vectorized = vlog.get("total_vectorized", 0)
    total_in_db = vlog.get("total_documents_in_rag", 0)

    current_count = 0
    if feedback_log.exists():
        current_count = sum(1 for line in open(feedback_log) if line.strip())

    return {
        "synced": current_count <= total_vectorized,
        "last_time": last_time[:19] if len(last_time) > 19 else last_time,
        "vectorized": total_vectorized,
        "in_db": total_in_db,
        "pending": max(0, current_count - total_vectorized),
    }


def get_mcp_status():
    """Check MCP registration."""
    status = get_shared_mcp_status()
    if not status["registered"]:
        return {"registered": False}
    return {
        "registered": True,
        "entry": status.get("entry", "?"),
        "source": status.get("source_label", "?"),
        "duplicates": status.get("duplicate_sources", []),
    }


def generate_html(db_stats, feedback, scores, usage, sync, mcp):
    """Generate the full HTML dashboard."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Determine project path from storage path
    project_path = html.escape(str(get_storage_path().parent.parent.parent))

    # Build score rows with progress bars
    score_rows = ""
    for cat, score in scores.items():
        safe_cat = html.escape(str(cat))
        pct = score * 100
        color = "#16694d" if score >= 0.7 else "#87550b" if score >= 0.5 else "#ad3041"
        status = "WEAK" if score < 0.7 else "OK"
        score_rows += (
            f"<tr>"
            f"<td><strong>{safe_cat}</strong></td>"
            f'<td><div class="progress-track"><div class="progress-fill" style="width:{pct:.1f}%;background:{color};"></div></div></td>'
            f'<td style="color:{color};font-weight:600;white-space:nowrap;">{pct:.1f}%&nbsp;&nbsp;<span style="font-size:12px;">({status})</span></td>'
            f"</tr>"
        )

    search_rate = f"{usage['hit_rate']:.0f}%" if usage.get("searches", 0) else "—"
    search_latency = f"{usage['avg_latency']:.0f} ms" if usage.get("avg_latency", 0) > 0 else "—"
    feedback_count = "—" if feedback.get("error") else f"{feedback['total']:,}"
    memory_error = ""
    if not db_stats["healthy"]:
        memory_error = (
            '<div class="report-guide" role="alert"><h2>Project memory could not be read</h2>'
            '<p>Run <code>smartassist doctor</code> to check the project path and permissions. '
            'Keep your memory files before attempting repairs.</p>'
            f'<details><summary>Error details</summary><p>{html.escape(db_stats.get("error", "Memory unavailable"))}</p></details></div>'
        )

    # Empty activity and an optional cache are not failed setup checks.
    checks = [
        ("Project memory (SQLite)", "Available" if db_stats["healthy"] else "Needs attention", "pass" if db_stats["healthy"] else "fail"),
        ("Claude Code MCP registration", "Registered" if mcp["registered"] else "Not registered here", "pass" if mcp["registered"] else "wait"),
        ("Feedback history", "Unavailable" if feedback.get("error") else "Recorded" if feedback["total"] else "Waiting for your first correction", "pass" if feedback["total"] else "wait"),
        ("Category reliability", "Unavailable while memory needs attention" if not db_stats["healthy"] else "Learning from feedback" if scores else "Waiting for feedback", "pass" if scores else "wait"),
        ("Search activity", "Recorded" if usage["total"] else "No searches recorded yet", "pass" if usage["total"] else "wait"),
        ("Optional vector cache", "Last rebuild in sync" if sync["synced"] else "Optional; lexical search works without it", "wait"),
    ]
    checks_passed = int(db_stats["healthy"])
    checks_total = 1
    check_rows = "".join(
        f'<tr><td><strong>{html.escape(name)}</strong></td>'
        f'<td><span class="status-badge status-{status}">{html.escape(label)}</span></td></tr>'
        for name, label, status in checks
    )
    if not score_rows:
        message = "Category scores are unavailable until project memory can be read." if not db_stats["healthy"] else "No category scores yet. Give feedback after an agent suggestion to start learning."
        score_rows = f'<tr><td colspan="3">{message}</td></tr>'
    lessons_json = json.dumps(db_stats.get("lessons", [])).replace("<", r"\u003c").replace("&", r"\u0026")

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SmartAssist Dashboard</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
  :root {{
    --bg: #f9fbff;
    --bg-card: #ffffff;
    --bg-alt: #edf2ff;
    --border: #d5deed;
    --border-subtle: #e8edf6;
    --text: #16253a;
    --dim: #57667c;
    --muted: #57667c;
    --blue: #2549ed;
    --green: #16694d;
    --orange: #9a5318;
    --red: #ad3041;
    --purple: #6445ac;
    --yellow: #87550b;
    --cyan: #126e88;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: var(--bg);
    color: var(--text);
    font-family: 'Manrope', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    font-size: 14px;
    line-height: 1.6;
    max-width: 1140px;
    margin: 0 auto;
    padding: 40px 28px 80px;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
  }}

  /* Header */
  .header {{
    margin-bottom: 36px;
  }}
  .header h1 {{
    font-size: 28px;
    font-weight: 800;
    color: var(--text);
    letter-spacing: -0.5px;
  }}
  .header .project-path {{
    color: var(--muted);
    font-size: 13px;
    margin-top: 4px;
    font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', monospace;
    font-weight: 400;
  }}
  .header-meta {{
    display: flex;
    align-items: center;
    gap: 16px;
    margin-top: 8px;
  }}
  .header-meta .timestamp {{
    color: var(--muted);
    font-size: 12px;
  }}
  .header-meta .health-pill {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
  }}
  .health-pass {{
    background: rgba(52, 211, 153, 0.1);
    color: var(--green);
    border: 1px solid rgba(52, 211, 153, 0.2);
  }}
  .health-warn {{
    background: rgba(251, 146, 60, 0.1);
    color: var(--orange);
    border: 1px solid rgba(251, 146, 60, 0.2);
  }}
  .health-dot {{
    width: 6px;
    height: 6px;
    border-radius: 50%;
    display: inline-block;
  }}
  .health-pass .health-dot {{ background: var(--green); }}
  .health-warn .health-dot {{ background: var(--orange); }}

  /* Metrics bar */
  .metrics {{
    display: grid;
    grid-template-columns: repeat(6, 1fr);
    gap: 12px;
    margin: 0 0 32px;
  }}
  @media (max-width: 768px) {{
    .metrics {{ grid-template-columns: repeat(3, 1fr); }}
  }}
  .metric {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 20px 16px;
    text-align: center;
    transition: border-color 0.15s ease;
  }}
  .metric:hover {{
    border-color: rgba(56, 189, 248, 0.3);
  }}
  .metric-val {{
    font-size: 26px;
    font-weight: 800;
    letter-spacing: -0.5px;
    line-height: 1.2;
  }}
  .metric-lbl {{
    font-size: 11px;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-top: 4px;
    font-weight: 500;
  }}

  /* Section headers */
  .section-title {{
    font-size: 16px;
    font-weight: 700;
    color: var(--text);
    margin: 32px 0 12px;
    display: flex;
    align-items: center;
    gap: 8px;
    letter-spacing: -0.2px;
  }}
  .section-title::after {{
    content: '';
    flex: 1;
    height: 1px;
    background: var(--border);
  }}

  /* Cards */
  .card {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 0;
    margin: 0 0 12px;
    overflow: hidden;
  }}
  .card-body {{
    padding: 20px;
  }}

  /* Tables */
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }}
  th {{
    background: var(--bg-alt);
    color: var(--muted);
    padding: 10px 16px;
    text-align: left;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    border-bottom: 1px solid var(--border);
  }}
  td {{
    padding: 10px 16px;
    border-bottom: 1px solid var(--border-subtle);
    color: var(--dim);
  }}
  tr:last-child td {{
    border-bottom: none;
  }}
  td strong {{
    color: var(--text);
    font-weight: 600;
  }}

  /* Status badges */
  .status-badge {{
    display: inline-block;
    padding: 3px 10px;
    border-radius: 20px;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.3px;
  }}
  .status-pass {{
    background: rgba(52, 211, 153, 0.12);
    color: #16694d;
  }}
  .status-fail {{
    background: rgba(248, 113, 113, 0.12);
    color: #ad3041;
  }}

  /* Progress bars */
  .progress-track {{
    background: #edf2ff;
    border-radius: 6px;
    overflow: hidden;
    height: 8px;
  }}
  .progress-fill {{
    height: 100%;
    border-radius: 6px;
    transition: width 0.3s ease;
  }}

  /* Live activity feed */
  .feed-container {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
    margin: 0 0 12px;
  }}
  .feed-header {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 20px;
    border-bottom: 1px solid var(--border);
  }}
  .feed-header-left {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .feed-title {{
    font-size: 13px;
    font-weight: 600;
    color: var(--text);
  }}
  .feed-live-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--green);
    animation: pulse 2s ease-in-out infinite;
  }}
  @keyframes pulse {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.4; }}
  }}
  .feed-count {{
    font-size: 12px;
    color: var(--muted);
  }}
  .feed-body {{
    max-height: 420px;
    overflow-y: auto;
    scrollbar-width: thin;
    scrollbar-color: var(--border) transparent;
  }}
  .feed-body::-webkit-scrollbar {{
    width: 6px;
  }}
  .feed-body::-webkit-scrollbar-track {{
    background: transparent;
  }}
  .feed-body::-webkit-scrollbar-thumb {{
    background: var(--border);
    border-radius: 3px;
  }}
  .feed-empty {{
    padding: 48px 20px;
    text-align: center;
    color: var(--muted);
    font-size: 13px;
  }}
  .event {{
    display: flex;
    align-items: flex-start;
    gap: 10px;
    padding: 10px 20px;
    border-bottom: 1px solid var(--border-subtle);
    transition: background 0.1s ease;
  }}
  .event:last-child {{
    border-bottom: none;
  }}
  .event:hover {{
    background: rgba(255, 255, 255, 0.02);
  }}
  .event-time {{
    font-size: 12px;
    color: var(--muted);
    font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', monospace;
    white-space: nowrap;
    padding-top: 1px;
    min-width: 62px;
  }}
  .event-badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.5px;
    white-space: nowrap;
    min-width: 64px;
    text-align: center;
  }}
  .event-inject {{
    background: rgba(52, 211, 153, 0.12);
    color: #16694d;
  }}
  .event-create {{
    background: rgba(56, 189, 248, 0.12);
    color: #2549ed;
  }}
  .event-feedback {{
    background: rgba(167, 139, 250, 0.12);
    color: #6445ac;
  }}
  .event-search {{
    background: rgba(34, 211, 238, 0.12);
    color: #126e88;
  }}
  .event-tool {{
    background: rgba(167, 139, 250, 0.12);
    color: #6445ac;
  }}
  .event-prompt {{
    background: rgba(251, 191, 36, 0.12);
    color: #87550b;
  }}
  .event-text {{
    font-size: 13px;
    color: var(--dim);
    line-height: 1.5;
    flex: 1;
    min-width: 0;
  }}

  /* Search */
  .search-wrap {{
    position: relative;
    margin: 0 0 8px;
  }}
  .search-input {{
    width: 100%;
    padding: 12px 16px 12px 42px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 10px;
    color: var(--text);
    font-size: 14px;
    outline: none;
    font-family: inherit;
    transition: border-color 0.15s ease;
  }}
  .search-input:focus {{
    border-color: rgba(56, 189, 248, 0.5);
  }}
  .search-input::placeholder {{
    color: var(--muted);
  }}
  .search-icon {{
    position: absolute;
    left: 14px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--muted);
    font-size: 14px;
    pointer-events: none;
  }}
  .lesson-card {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 18px;
    margin: 8px 0;
    transition: border-color 0.15s ease;
  }}
  .lesson-card:hover {{
    border-color: rgba(56, 189, 248, 0.35);
  }}
  .lesson-cat {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.3px;
    margin-bottom: 6px;
    text-transform: uppercase;
  }}
  .lesson-text {{
    font-size: 13px;
    line-height: 1.55;
    color: var(--dim);
  }}
  .lesson-text mark {{
    background: rgba(56, 189, 248, 0.15);
    color: var(--blue);
    border-radius: 2px;
    padding: 0 2px;
  }}
  .lesson-context {{
    font-size: 12px;
    color: var(--muted);
    margin-top: 6px;
  }}
  #search-results {{
    max-height: 600px;
    overflow-y: auto;
    scrollbar-width: thin;
    scrollbar-color: var(--border) transparent;
  }}
  #search-results::-webkit-scrollbar {{
    width: 6px;
  }}
  #search-results::-webkit-scrollbar-track {{
    background: transparent;
  }}
  #search-results::-webkit-scrollbar-thumb {{
    background: var(--border);
    border-radius: 3px;
  }}
  .no-results {{
    text-align: center;
    padding: 40px;
    color: var(--muted);
    font-size: 13px;
  }}

  /* Two-column layout for lower sections */
  .grid-2 {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }}
  @media (max-width: 768px) {{
    .grid-2 {{ grid-template-columns: 1fr; }}
  }}

  /* Footer */
  .footer {{
    margin-top: 48px;
    text-align: center;
    color: var(--muted);
    font-size: 12px;
    padding-top: 20px;
    border-top: 1px solid var(--border);
  }}
{REPORT_STYLES}
</style>
</head>
<body>
<a href="#memory-main" class="skip-link">Skip to project memory</a>
{REPORT_NAV}
<main id="memory-main">

<!-- Header -->
<div class="header">
  <h1>Your project memory</h1>
  <p class="report-intro">See what your agent has learned, find a project rule, and check the activity behind it. This view is local to the current project.</p>
  <div class="project-path">{project_path}</div>
  <div class="header-meta">
    <span class="timestamp">{now}</span>
    <span class="health-pill {"health-pass" if checks_passed == checks_total else "health-warn"}">
      <span class="health-dot"></span>
      {"Memory available" if db_stats["healthy"] else "Memory needs attention"}
    </span>
  </div>
</div>

{memory_error}
<details class="report-guide" {"open" if not db_stats["count"] else ""}>
<summary>Start with one useful correction</summary>
<p>After your agent makes a suggestion, tell it what should change: <code>:( Use our existing theme tokens instead of hardcoded colors.</code></p>
<p>Claude Code can capture feedback through its hooks. With other agents, ask them to use <code>apply_feedback_protocol</code>. Come back here to inspect the lesson.</p>
<p class="report-detail">Need setup help? Run <code>smartassist doctor</code> for Claude Code, or <code>smartassist setup-agent codex</code> for Codex. Registration alone does not prove a live connection.</p>
</details>
<!-- Metrics bar -->
<div class="metrics">
  <div class="metric">
    <div class="metric-val" style="color:var(--green);">{db_stats["count"]:,}</div>
    <div class="metric-lbl">Lessons</div>
  </div>
  <div class="metric">
    <div class="metric-val" style="color:var(--blue);">{feedback_count}</div>
    <div class="metric-lbl">Corrections recorded</div>
  </div>
  <div class="metric">
    <div class="metric-val" style="color:var(--purple);">{len(scores)}</div>
    <div class="metric-lbl">Learning categories</div>
  </div>
  <div class="metric">
    <div class="metric-val" style="color:var(--cyan);">{usage["total"]}</div>
    <div class="metric-lbl">Recorded tool calls</div>
  </div>
  <div class="metric">
    <div class="metric-val" style="color:var(--yellow);">{search_rate}</div>
    <div class="metric-lbl">Searches with results</div>
  </div>
  <div class="metric">
    <div class="metric-val" style="color:var(--orange);">{search_latency}</div>
    <div class="metric-lbl">Average search time</div>
  </div>
</div>

<!-- Search Lessons -->
<h2 class="section-title"><label for="searchInput">Find a project rule</label></h2>
<p class="report-detail">Browse active lessons or filter them by words. This page filters the displayed rules; use the agent’s <code>rag_search</code> tool for ranked rules and past corrections.</p>
<div class="search-wrap">
  <span class="search-icon">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
  </span>
  <input type="text" class="search-input" id="searchInput" placeholder="Filter {db_stats["count"]:,} active lessons…" autocomplete="off">
</div>
<div style="font-size:12px;color:var(--muted);margin:4px 4px 8px;" id="searchCount" role="status" aria-live="polite"></div>
<div id="search-results"></div>

<!-- Health Checks + Reliability Scores side by side -->
<div class="grid-2">
  <div>
    <h2 class="section-title">Setup and activity</h2>
    <div class="card">
      <table>
        <thead><tr><th>Check</th><th>Status</th></tr></thead>
        <tbody>{check_rows}</tbody>
      </table>
    </div>
  </div>
  <div>
    <h2 class="section-title">Category reliability</h2>
<p class="report-detail">Feedback-based category scores are separate from the per-lesson ranking used in retrieval. A low score indicates an area to improve, not a broken installation.</p>
    <div class="card">
      <table>
        <thead><tr><th>Category</th><th>Score</th><th>Value</th></tr></thead>
        <tbody>{score_rows}</tbody>
      </table>
    </div>
  </div>
</div>

<!-- Live Activity Feed -->
<h2 class="section-title">Recent activity</h2>
<p class="report-detail">Searches, feedback, and lesson updates recorded by your agent. This is an activity log, not a record of every action the agent performs.</p>
<div class="feed-container">
  <div class="feed-header">
    <div class="feed-header-left">
      <div class="feed-live-dot"></div>
      <span class="feed-title">Agent activity</span>
    </div>
    <span class="feed-count" id="feed-count"></span>
  </div>
  <div class="feed-body" id="live-feed">
    <div class="feed-empty">Loading recorded activity…</div>
  </div>
</div>


</main>
<div class="footer">SmartAssist &middot; {datetime.now().strftime("%B %Y")}</div>

<script>
/* ---------- Live Activity Feed ---------- */
const BADGE_MAP = {{
  inject:   {{ cls: "event-inject",   label: "INJECT" }},
  create:   {{ cls: "event-create",   label: "CREATE" }},
  feedback: {{ cls: "event-feedback", label: "FEEDBACK" }},
  search:   {{ cls: "event-search",   label: "SEARCH" }},
  tool:     {{ cls: "event-tool",     label: "TOOL" }},
  prompt:   {{ cls: "event-prompt",   label: "PROMPT" }},
}};

function escapeHtml(s) {{
  return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}}

function renderEvents(events) {{
  const feed = document.getElementById("live-feed");
  const countEl = document.getElementById("feed-count");

  if (!events || events.length === 0) {{
    feed.innerHTML = '<div class="feed-empty">No activity yet. Use your coding agent in this project, then search memory or give a correction.</div>';
    countEl.textContent = "";
    return;
  }}

  countEl.textContent = events.length + " events";
  feed.innerHTML = events.slice(0, 50).map(ev => {{
    const badge = BADGE_MAP[ev.type] || {{ cls: "event-prompt", label: ev.type.toUpperCase() }};
    return '<div class="event">'
      + '<span class="event-time">' + escapeHtml(ev.time || "") + '</span>'
      + '<span class="event-badge ' + badge.cls + '">' + badge.label + '</span>'
      + '<span class="event-text">' + escapeHtml(ev.description || "") + '</span>'
      + '</div>';
  }}).join("");
}}

async function fetchLive() {{
  try {{
    const res = await fetch(withClient('/api/live'));
    if (!res.ok) throw new Error(res.statusText);
    const events = await res.json();
    renderEvents(events);
  }} catch (e) {{
    const feed = document.getElementById("live-feed");
    if (feed.querySelector(".feed-empty")) {{
      feed.innerHTML = '<div class="feed-empty">Activity is unavailable in this view. Open the live dashboard with smartassist dashboard and refresh to reconnect.</div>';
    }}
  }}
}}

const CLIENT_ID_KEY = "smartassist.dashboard.clientId";

function makeClientId() {{
  if (window.crypto && typeof window.crypto.randomUUID === "function") {{
    return window.crypto.randomUUID();
  }}
  return "dash-" + Date.now() + "-" + Math.random().toString(16).slice(2);
}}

const CLIENT_ID = (() => {{
  try {{
    const existing = window.sessionStorage.getItem(CLIENT_ID_KEY);
    if (existing) return existing;
    const created = makeClientId();
    window.sessionStorage.setItem(CLIENT_ID_KEY, created);
    return created;
  }} catch (e) {{
    return makeClientId();
  }}
}})();

function withClient(path) {{
  const sep = path.includes("?") ? "&" : "?";
  return path + sep + "client_id=" + encodeURIComponent(CLIENT_ID);
}}

async function sendHeartbeat() {{
  try {{
    await fetch(withClient("/api/heartbeat"), {{ cache: "no-store" }});
  }} catch (e) {{}}
}}

window.addEventListener("focus", () => {{
  fetchLive();
  sendHeartbeat();
}});

document.addEventListener("visibilitychange", () => {{
  if (!document.hidden) {{
    fetchLive();
    sendHeartbeat();
  }}
}});

window.addEventListener("beforeunload", () => {{
  const path = withClient("/api/disconnect");
  if (navigator.sendBeacon) {{
    navigator.sendBeacon(path, "bye");
    return;
  }}
  fetch(path, {{ method: "POST", keepalive: true }}).catch(() => {{}});
}});

setInterval(sendHeartbeat, 15000);
sendHeartbeat();

/* ---------- Lesson Search ---------- */
const LESSONS = {lessons_json};
const CAT_COLORS = {{
  code_edit:     {{ bg: "rgba(56,189,248,0.12)",  fg: "#2549ed" }},
  pr_review:     {{ bg: "rgba(167,139,250,0.12)", fg: "#6445ac" }},
  testing:       {{ bg: "rgba(52,211,153,0.12)",  fg: "#16694d" }},
  architecture:  {{ bg: "rgba(251,146,60,0.12)",  fg: "#9a5318" }},
  git:           {{ bg: "rgba(251,191,36,0.12)",  fg: "#87550b" }},
  security:      {{ bg: "rgba(248,113,113,0.12)", fg: "#ad3041" }},
  debugging:     {{ bg: "rgba(34,211,238,0.12)",  fg: "#126e88" }},
  documentation: {{ bg: "rgba(148,163,184,0.12)", fg: "#57667c" }},
}};

function highlight(text, terms) {{
  if (!terms.length) return escapeHtml(text);
  let result = escapeHtml(text);
  terms.forEach(t => {{
    const re = new RegExp("(" + t.replace(/[.*+?^${{}}()|[\\]\\\\]/g, "\\\\$&") + ")", "gi");
    result = result.replace(re, "<mark>$1</mark>");
  }});
  return result;
}}

function doSearch() {{
  const q = document.getElementById("searchInput").value.trim().toLowerCase();
  const terms = q.split(/\\s+/).filter(t => t.length > 1);
  const container = document.getElementById("search-results");
  const countEl = document.getElementById("searchCount");


  const scored = LESSONS.map(l => {{
    const hay = (l.lesson + " " + l.context + " " + l.category).toLowerCase();
    let score = 0;
    terms.forEach(t => {{
      if (hay.includes(t)) score++;
      if (l.lesson.toLowerCase().includes(t)) score += 2;
    }});
    return {{ ...l, score }};
  }}).filter(l => !q || l.score > 0).sort((a, b) => b.score - a.score).slice(0, 50);

  countEl.textContent = scored.length + (q ? " matching rule" : " active rule") + (scored.length !== 1 ? "s" : "") + (LESSONS.length > 50 && !q ? " shown (first 50)" : "");
  if (scored.length === 0) {{
    container.innerHTML = LESSONS.length ? '<div class="no-results">No matching rules. Try a shorter phrase or another project term.</div>' : '<div class="no-results">No lessons yet. Give your agent a useful correction, or run smartassist seed to import project guidance.</div>';
    return;
  }}

  container.innerHTML = scored.map(l => {{
    const c = CAT_COLORS[l.category] || {{ bg: "rgba(148,163,184,0.12)", fg: "#57667c" }};
    let h = '<div class="lesson-card">';
    h += '<span class="lesson-cat" style="background:' + c.bg + ';color:' + c.fg + ';">' + escapeHtml(l.category) + '</span>';
    h += '<div class="lesson-text">' + highlight(l.lesson, terms) + '</div>';
    if (l.context) h += '<div class="lesson-context">' + highlight(l.context, terms) + '</div>';
    h += '</div>';
    return h;
  }}).join("");
}}

document.getElementById("searchInput").addEventListener("input", doSearch);
doSearch();
setInterval(fetchLive, 3000);
fetchLive();
</script>
</body>
</html>"""
    return page


def _collect_and_generate():
    """Collect all data and generate HTML."""
    _sync_external_activity()
    db_stats = get_db_stats()
    feedback = get_feedback_stats()
    scores = get_reliability_scores()
    usage = get_usage_stats()
    sync = get_sync_status()
    mcp = get_mcp_status()
    return generate_html(db_stats, feedback, scores, usage, sync, mcp)


def _parse_live_log():
    """Parse rag_live.log into structured events for the live activity feed.

    Reads the last 100 lines of the log and returns a list of event dicts
    with keys: time, type, description.  Events are returned newest-first.
    """
    import re

    _sync_external_activity()

    log_path = get_storage_path() / "rag_live.log"
    if not log_path.exists():
        return []

    try:
        with open(log_path, "r", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []

    # Keep only the last 100 lines
    lines = lines[-100:]

    # Strip ANSI escape codes from log output
    ansi_re = re.compile(r"\x1b\[[0-9;]*m")

    events = []
    current_time = None
    current_block = []

    def _flush_block(ts, block):
        """Convert an accumulated block of lines into zero or more events."""
        if not block:
            return

        # Filter out Stats summary lines before classification — they
        # contain words like "injected" that would cause false positives.
        content_lines = [ln for ln in block if not ln.strip().startswith("Stats:")]
        content_lines = [ln for ln in content_lines if set(ln.strip()) != {"="}]
        if not content_lines:
            return

        text = "\n".join(content_lines)
        text_lower = text.lower()

        # Determine event type from content (order matters — most specific first)
        if re.search(r"injected?\s+\d+\s+lesson", text_lower):
            events.append(
                {
                    "time": ts,
                    "type": "inject",
                    "description": _clean_description(text),
                }
            )
        elif "no relevant lessons" in text_lower:
            events.append(
                {
                    "time": ts,
                    "type": "search",
                    "description": _clean_description(text),
                }
            )
        elif "lesson" in text_lower and "creat" in text_lower:
            events.append(
                {
                    "time": ts,
                    "type": "create",
                    "description": _clean_description(text),
                }
            )
        elif any(
            token in text_lower
            for token in ["mcp dashboard", "dashboard:", "rag_dashboard"]
        ):
            events.append(
                {
                    "time": ts,
                    "type": "tool",
                    "description": _clean_description(text),
                }
            )
        elif any(
            token in text_lower for token in ["mcp search", "search:", "rag_search"]
        ):
            events.append(
                {
                    "time": ts,
                    "type": "search",
                    "description": _clean_description(text),
                }
            )
        elif (
            any(
                token in text_lower
                for token in [
                    "boost:",
                    "demote:",
                    "retire:",
                    "merge:",
                    "feedback protocol",
                    "rag_feedback",
                    "mcp feedback",
                ]
            )
            or "feedback" in text_lower
        ):
            events.append(
                {
                    "time": ts,
                    "type": "feedback",
                    "description": _clean_description(text),
                }
            )
        elif "PROMPT" in text or re.search(r"Prompt\s+#\d+", text):
            events.append(
                {
                    "time": ts,
                    "type": "prompt",
                    "description": _clean_description(text),
                }
            )
        elif text.strip():
            # Default: treat as prompt activity
            events.append(
                {
                    "time": ts,
                    "type": "prompt",
                    "description": _clean_description(text),
                }
            )

    def _clean_description(text):
        """Produce a single-line readable description from a log block."""
        # Strip ANSI codes and whitespace
        text = ansi_re.sub("", text)
        parts = [ln.strip() for ln in text.split("\n") if ln.strip()]
        # Remove standalone "PROMPT" lines (type is captured in badge)
        parts = [p for p in parts if p != "PROMPT"]
        # Remove quoted prompt lines (the raw question) — keep if short
        cleaned = []
        for p in parts:
            # Skip stats summary lines
            if p.startswith("Stats:"):
                continue
            if p and set(p) == {"="}:
                continue
            # Clean up leading pipe separators
            p = re.sub(r"^\|\s*", "", p)
            if p:
                cleaned.append(p)
        desc = " | ".join(cleaned[:3])  # Join at most 3 meaningful parts
        if len(desc) > 200:
            desc = desc[:197] + "..."
        return desc

    for raw_line in lines:
        line = ansi_re.sub("", raw_line.rstrip("\n")).strip()
        # Detect timestamp header lines like "22:07:39  |  Prompt #718"
        ts_match = re.match(r"(\d{2}:\d{2}:\d{2})\s*\|\s*(.*)", line)
        if ts_match:
            # Flush previous block
            if current_time is not None:
                _flush_block(current_time, current_block)
            current_time = ts_match.group(1)
            remainder = ts_match.group(2).strip()
            current_block = [remainder] if remainder else []
        elif line.strip():
            # Continuation line
            if current_time is not None:
                current_block.append(line)
            else:
                # Orphan line without timestamp — try to extract timestamp
                orphan_ts_match = re.match(r"^(\d{2}:\d{2}:\d{2})\s+(.*)", line)
                if orphan_ts_match:
                    if current_time is not None:
                        _flush_block(current_time, current_block)
                    current_time = orphan_ts_match.group(1)
                    current_block = [orphan_ts_match.group(2)]
                else:
                    current_block.append(line)

    # Flush last block
    if current_time is not None:
        _flush_block(current_time, current_block)

    # Return newest first, capped at 50
    events.reverse()
    return events[:50]


def main():
    import http.server
    import threading

    preferred_port = DEFAULT_DASHBOARD_PORT
    serve = False
    output_path = None
    no_browser = False

    args = sys.argv[1:]
    for i, arg in enumerate(args):
        if arg == "--output" and i + 1 < len(args):
            output_path = Path(args[i + 1])
            serve = False
        elif arg == "--port" and i + 1 < len(args):
            preferred_port = int(args[i + 1])
        elif arg == "--serve":
            serve = True
        elif arg == "--no-browser":
            no_browser = True
        elif arg == "--no-serve":
            serve = False
        elif arg == "--stop":
            _, message = stop_dashboard()
            print(message)
            return 0

    if not serve and output_path is None:
        dashboard = ensure_dashboard_running(
            preferred_port=preferred_port,
            open_browser=not no_browser,
        )
        if dashboard is None:
            print("Error: Dashboard failed to start.")
            return 1
        print(f"Dashboard ready at: {dashboard['url']}")
        return 0

    if not serve:
        print("Collecting data...")

        db_stats = get_db_stats()
        print(f"  Project memory: {db_stats['count']:,} active lessons (SQLite)")

        feedback = get_feedback_stats()
        print(f"  Feedback: {feedback['total']:,} events")

        scores = get_reliability_scores()
        print(f"  Scores: {len(scores)} categories")

        usage = get_usage_stats()
        print(f"  Usage: {usage['total']} tool calls logged")

        sync = get_sync_status()
        print(f"  Optional cache: {'in sync' if sync['synced'] else 'not rebuilt; lexical search remains available'}")

        mcp = get_mcp_status()
        print(f"  MCP: {'registered' if mcp['registered'] else 'NOT registered'}")

        print("Generating HTML dashboard...")
        page = generate_html(db_stats, feedback, scores, usage, sync, mcp)

        if output_path is None:
            output_path = Path.home() / "Desktop" / "SmartAssist Dashboard.html"
        output_path.write_text(page, encoding="utf-8")
        print(f"  Written to: {output_path}")
        if not no_browser:
            webbrowser.open(f"file://{output_path}")
        return 0

    import time as _time

    port = preferred_port
    url = dashboard_url(port)
    state_started_at = datetime.now().isoformat(timespec="seconds")
    heartbeat_timeout = max(
        60,
        int(os.environ.get("SMARTASSIST_DASHBOARD_HEARTBEAT_TIMEOUT", "180")),
    )
    last_activity = [_time.time()]
    client_heartbeats = {}
    client_lock = threading.Lock()

    def _prune_clients(now: float) -> None:
        stale = [
            client_id
            for client_id, seen_at in client_heartbeats.items()
            if now - seen_at > heartbeat_timeout
        ]
        for client_id in stale:
            client_heartbeats.pop(client_id, None)

    def _touch_client(client_id: str | None) -> None:
        now = _time.time()
        last_activity[0] = now
        if not client_id:
            return
        with client_lock:
            client_heartbeats[client_id] = now
            _prune_clients(now)

    def _remove_client(client_id: str | None) -> None:
        if not client_id:
            return
        last_activity[0] = _time.time()
        with client_lock:
            client_heartbeats.pop(client_id, None)

    def _active_client_count() -> int:
        now = _time.time()
        with client_lock:
            _prune_clients(now)
            return len(client_heartbeats)

    class DashboardHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlsplit(self.path)
            client_id = (parse_qs(parsed.query).get("client_id") or [None])[0]
            _touch_client(client_id)

            if parsed.path == "/" or parsed.path == "/index.html":
                fresh_page = _collect_and_generate()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.end_headers()
                self.wfile.write(fresh_page.encode("utf-8"))
            elif parsed.path == "/api/live":
                events = _parse_live_log()
                payload = json.dumps(events)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.end_headers()
                self.wfile.write(payload.encode("utf-8"))
            elif parsed.path == "/api/heartbeat":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"ok")
            elif parsed.path == "/api/status":
                payload = json.dumps(
                    {
                        "pid": os.getpid(),
                        "port": port,
                        "url": url,
                        "status": "running",
                        "started_at": state_started_at,
                        "active_clients": _active_client_count(),
                        "heartbeat_timeout": heartbeat_timeout,
                    }
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.end_headers()
                self.wfile.write(payload.encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            parsed = urlsplit(self.path)
            if parsed.path != "/api/disconnect":
                self.send_response(404)
                self.end_headers()
                return

            client_id = (parse_qs(parsed.query).get("client_id") or [None])[0]
            _remove_client(client_id)
            self.send_response(204)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    class DashboardServer(http.server.ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    def _watchdog(srv):
        while True:
            _time.sleep(10)
            if _active_client_count() > 0:
                continue
            if _time.time() - last_activity[0] > heartbeat_timeout:
                srv.shutdown()
                return

    server = None
    with dashboard_lock():
        existing = get_running_dashboard()
        if existing is not None:
            if not no_browser:
                webbrowser.open(existing["url"])
            print(f"Dashboard already running at: {existing['url']}")
            return 0

        for try_port in range(preferred_port, preferred_port + DASHBOARD_PORT_ATTEMPTS):
            try:
                server = DashboardServer(("127.0.0.1", try_port), DashboardHandler)
                port = try_port
                url = dashboard_url(port)
                break
            except OSError:
                continue

        if server is None:
            print("Error: Could not find an available port.")
            return 1

        write_dashboard_state(
            {
                "pid": os.getpid(),
                "port": port,
                "url": url,
                "status": "running",
                "started_at": state_started_at,
            }
        )

    print(f"\n  Dashboard running at: {url}")
    print(f"  Data refreshes on each page load")
    print(f"  Stop with: smartassist dashboard --stop\n")

    if not no_browser:
        webbrowser.open(url)

    watchdog = threading.Thread(target=_watchdog, args=(server,), daemon=True)
    watchdog.start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        clear_dashboard_state()
        print("\nDashboard stopped.")

    return 0


if __name__ == "__main__":
    sys.exit(main())

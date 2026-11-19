"""Static HTML demo generation for SmartAssist QA runs."""

from __future__ import annotations

import html
import json
import os
import webbrowser
from pathlib import Path

from smartassist.ui import REPORT_NAV, REPORT_STYLES


def _rel_link(destination: Path, target: Path) -> str:
    return html.escape(os.path.relpath(target, destination.parent))


def _json_script(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _render_search_playground(playground: dict[str, object] | None) -> str:
    if not playground:
        return ""

    samples = playground.get("samples")
    if not isinstance(samples, list) or not samples:
        return ""

    corpus = playground.get("corpus")
    corpus_cards = ""
    if isinstance(corpus, list):
        corpus_cards = "".join(
            f"""
            <article class="corpus-card">
              <div class="result-meta">
                <span class="pill">{html.escape(str(item.get('category', 'unknown')))}</span>
                <span class="muted">{html.escape(str(item.get('id', '')))}</span>
              </div>
              <p>{html.escape(str(item.get('lesson', '')))}</p>
            </article>
            """
            for item in corpus
        )

    sample_buttons = "".join(
        f"""
        <button type="button" class="sample-button" aria-pressed="false" data-playground-sample="{html.escape(str(sample.get('id', '')))}">
          <strong>{html.escape(str(sample.get('label', 'Sample')))}</strong>
          <span>{html.escape(str(sample.get('focus', '')))}</span>
        </button>
        """
        for sample in samples
    )

    script = """
<script>
(() => {
  const dataEl = document.getElementById("search-playground-data");
  const input = document.getElementById("search-playground-input");
  const hookRoot = document.getElementById("search-playground-hook");
  const mcpRoot = document.getElementById("search-playground-mcp");
  const hookSummary = document.getElementById("search-playground-hook-summary");
  const mcpSummary = document.getElementById("search-playground-mcp-summary");
  const status = document.getElementById("search-playground-status");
  const activeLabel = document.getElementById("search-playground-active");
  const buttons = Array.from(document.querySelectorAll("[data-playground-sample]"));
  if (!dataEl || !input || !hookRoot || !mcpRoot || !hookSummary || !mcpSummary || !status || !activeLabel) {
    return;
  }

  const playground = JSON.parse(dataEl.textContent);
  const samples = Array.isArray(playground.samples) ? playground.samples : [];
  if (!samples.length) {
    return;
  }

  let selectedSampleId = playground.default_sample_id || samples[0].id;

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>\"']/g, (char) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[char] || char));
  }

  function sampleById(sampleId) {
    return samples.find((sample) => sample.id === sampleId) || null;
  }

  function updateButtonState() {
    buttons.forEach((button) => {
      const selected = button.dataset.playgroundSample === selectedSampleId;
      button.classList.toggle("active", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
  }

  function resolveSample(normalizedInput) {
    const selected = sampleById(selectedSampleId) || samples[0];
    if (!normalizedInput) {
      return selected;
    }
    if (selected && String(selected.query_lower || "").startsWith(normalizedInput)) {
      return selected;
    }
    return samples.find((sample) => String(sample.query_lower || "").startsWith(normalizedInput)) || selected;
  }

  function resolveTrace(sample, normalizedInput) {
    const traces = Array.isArray(sample.traces) ? sample.traces : [];
    if (!normalizedInput) {
      return traces.find((trace) => trace.prefix_lower === "") || traces[0] || null;
    }
    if (!String(sample.query_lower || "").startsWith(normalizedInput)) {
      return null;
    }
    return traces.find((trace) => trace.prefix_lower === normalizedInput) || null;
  }

  function renderCards(items, emptyMessage) {
    if (!items.length) {
      return `<p class="muted empty-card">${escapeHtml(emptyMessage)}</p>`;
    }
    return items.map((item) => {
      const lesson = item.lesson || item.text || "";
      const context = item.context ? `<p class="result-context">Context: ${escapeHtml(item.context)}</p>` : "";
      const idMeta = item.id ? `<span class="muted">${escapeHtml(item.id)}</span>` : "";
      const relevance = Number.isFinite(item.relevance_pct) ? `<span class="muted">${item.relevance_pct}%</span>` : "";
      return `
        <article class="result-card">
          <div class="result-meta">
            <span class="pill">${escapeHtml(item.category || "unknown")}</span>
            ${idMeta}
            ${relevance}
          </div>
          <p>${escapeHtml(lesson)}</p>
          ${context}
        </article>
      `;
    }).join("");
  }

  function renderLane(root, summaryEl, lane, labels) {
    const semantic = Array.isArray(lane.semantic) ? lane.semantic : [];
    const episodic = Array.isArray(lane.episodic) ? lane.episodic : [];
    const total = semantic.length + episodic.length;
    summaryEl.textContent = total ? `${total} picked up` : "No matches yet";
    root.innerHTML = `
      <section class="memory-group">
        <h4>${escapeHtml(labels.semantic)}</h4>
        ${renderCards(semantic, `No ${labels.semantic.toLowerCase()} for this prefix.`)}
      </section>
      <section class="memory-group">
        <h4>${escapeHtml(labels.episodic)}</h4>
        ${renderCards(episodic, `No ${labels.episodic.toLowerCase()} for this prefix.`)}
      </section>
    `;
  }

  function render() {
    const rawValue = input.value || "";
    const normalized = rawValue.trim().toLowerCase();
    const sample = resolveSample(normalized);
    selectedSampleId = sample.id;
    updateButtonState();

    activeLabel.textContent = sample.label || "Sample";
    const trace = resolveTrace(sample, normalized);
    if (!normalized) {
      status.textContent = playground.instructions || "Pick a sample query, then type through it.";
    } else if (trace) {
      status.textContent = `Replay: ${sample.focus || sample.query}`;
    } else {
      status.textContent = "This demo only replays prefixes of the sample queries shown on the left.";
    }

    if (!trace) {
      hookSummary.textContent = "No replay";
      mcpSummary.textContent = "No replay";
      hookRoot.innerHTML = '<p class="muted empty-card">Type a prefix from one of the sample queries to see the Hook lane update.</p>';
      mcpRoot.innerHTML = '<p class="muted empty-card">Type a prefix from one of the sample queries to see the MCP lane update.</p>';
      return;
    }

    renderLane(hookRoot, hookSummary, trace.hook || {}, {
      semantic: "Project rules",
      episodic: "Past corrections",
    });
    renderLane(mcpRoot, mcpSummary, trace.mcp || {}, {
      semantic: "Project rules",
      episodic: "Past corrections",
    });
  }

  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      const sample = sampleById(button.dataset.playgroundSample);
      if (!sample) {
        return;
      }
      selectedSampleId = sample.id;
      input.value = sample.query || "";
      render();
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    });
  });

  input.addEventListener("input", render);
  updateButtonState();
  render();
})();
</script>
"""

    return (
        f"""
        <section class="hero playground">
          <div class="scenario-header">
            <div>
              <h2>{html.escape(str(playground.get('title', 'Search Playground')))}</h2>
              <p class="scenario-description">{html.escape(str(playground.get('description', '')))}</p>
              <p class="report-detail" id="search-playground-scope">Recorded sample replay. This preview reads saved QA results, not your project's live memory. Choose a sample, then type part of its query to compare the two retrieval paths.</p>
            </div>
            <span class="badge pending">Interactive Replay</span>
          </div>
          <div class="playground-grid">
            <aside class="playground-sidebar">
              <div class="playground-box">
                <span class="label">Sample Queries</span>
                <div class="sample-list">{sample_buttons}</div>
              </div>
              <div class="playground-box">
                <span class="label">Demo Corpus</span>
                <div class="corpus-list">{corpus_cards or '<p class="muted empty-card">No active lessons captured for this run.</p>'}</div>
              </div>
            </aside>
            <div class="playground-main">
              <div class="playground-box">
                <label class="label" for="search-playground-input">Type a sample query prefix</label>
                <input id="search-playground-input" class="playground-input" type="text" aria-describedby="search-playground-scope search-playground-status" autocomplete="off" placeholder="semantic ocean tokens for dashboard button styles">
                <p class="meta" id="search-playground-status" role="status" aria-live="polite">{html.escape(str(playground.get('instructions', '')))}</p>
                <p class="meta">Active sample: <strong id="search-playground-active"></strong></p>
              </div>
              <div class="columns playground-columns">
                <section class="playground-panel">
                  <div class="scenario-header">
                    <h3>Hook Retrieval</h3>
                    <span class="badge pending" id="search-playground-hook-summary">No matches yet</span>
                  </div>
                  <div id="search-playground-hook"></div>
                  <p class="report-detail">Context the Claude Code prompt hook recorded for this sample.</p>
                </section>
                <section class="playground-panel">
                  <div class="scenario-header">
                    <h3>MCP Retrieval</h3>
                    <span class="badge pending" id="search-playground-mcp-summary">No matches yet</span>
                  </div>
                  <div id="search-playground-mcp"></div>
                  <p class="report-detail">Results the MCP search tool recorded for this sample.</p>
                </section>
              </div>
            </div>
          </div>
          <script id="search-playground-data" type="application/json">{_json_script(playground)}</script>
          {script}
        </section>
        """
    )


def render_demo_site(
    run_dir: Path | str,
    *,
    output_path: Path | str | None = None,
    open_browser: bool = False,
    auto_refresh_seconds: int | None = None,
) -> Path:
    run_path = Path(run_dir)
    summary_path = run_path / "summary.json"
    manifest_path = run_path / "manifest.json"
    if not summary_path.exists() or not manifest_path.exists():
        raise FileNotFoundError("Run directory is missing summary.json or manifest.json")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    destination = Path(output_path) if output_path is not None else run_path / "demo" / "index.html"
    destination.parent.mkdir(parents=True, exist_ok=True)

    pass_count = sum(1 for item in summary.get("scenarios", []) if item.get("status") == "pass")
    fail_count = sum(1 for item in summary.get("scenarios", []) if item.get("status") == "fail")
    pending_count = sum(1 for item in summary.get("scenarios", []) if item.get("status") == "pending")

    scenario_sections = []
    playground_payload: dict[str, object] | None = None
    for scenario in manifest.get("scenarios", []):
        scenario_name = str(scenario["name"])
        scenario_dir = run_path / "scenarios" / scenario_name
        scenario_path = scenario_dir / "scenario.json"
        payload = json.loads(scenario_path.read_text(encoding="utf-8")) if scenario_path.exists() else {}
        extras = payload.get("extras", {})
        if playground_payload is None and isinstance(extras, dict):
            candidate = extras.get("search_playground")
            if isinstance(candidate, dict):
                playground_payload = candidate
        assertions = payload.get("assertions", [])
        steps = payload.get("steps", [])
        status_value = scenario.get("success")
        if status_value is True:
            status_label = "PASS"
            status_class = "pass"
        elif status_value is False:
            status_label = "FAIL"
            status_class = "fail"
        else:
            status_label = "PENDING"
            status_class = "pending"

        before_active = len(payload.get("before_state", {}).get("canonical", {}).get("active_lessons", []))
        after_active = len(payload.get("after_state", {}).get("canonical", {}).get("active_lessons", []))
        before_events = len(payload.get("before_state", {}).get("canonical", {}).get("feedback_events", []))
        after_events = len(payload.get("after_state", {}).get("canonical", {}).get("feedback_events", []))

        assertion_rows = "".join(
            f"<li class=\"{'pass' if item.get('passed') else 'fail'}\">"
            f"<strong>{html.escape(str(item.get('name', 'assertion')))}</strong>: "
            f"{html.escape(str(item.get('detail', '')))}</li>"
            for item in assertions
        )
        step_rows = "".join(
            f"<li><strong>{html.escape(str(step.get('title', 'step')))}</strong>: "
            f"{html.escape(str(step.get('detail', '')))}</li>"
            for step in steps
        )
        artifact_links = []
        for file_name in (
            "scenario.json",
            "assertions.json",
            "steps.jsonl",
            "before_state.json",
            "after_state.json",
            "sqlite_snapshot.json",
            "export_snapshot.json",
            "rag_live.log",
            "usage_log.jsonl",
        ):
            target = scenario_dir / file_name
            if target.exists():
                artifact_links.append(
                    f"<a href=\"{_rel_link(destination, target)}\">{html.escape(file_name)}</a>"
                )
        artifact_html = "".join(artifact_links) if artifact_links else "<span class=\"muted\">No artifacts yet.</span>"

        scenario_sections.append(
            f"""
            <section class="scenario {status_class}">
              <div class="scenario-header">
                <div>
                  <h2>{html.escape(scenario_name)}</h2>
                  <p class="scenario-description">{html.escape(str(scenario.get('description', '')))}</p>
                </div>
                <span class="badge {status_class}">{status_label}</span>
              </div>
              <div class="stats-grid">
                <div><span class="label">Active lessons</span><strong>{before_active} → {after_active}</strong></div>
                <div><span class="label">Feedback events</span><strong>{before_events} → {after_events}</strong></div>
                <div><span class="label">Assertions</span><strong>{len(assertions)}</strong></div>
                <div><span class="label">Artifacts</span><strong>{len(artifact_links)}</strong></div>
              </div>
              <div class="artifact-row">{artifact_html}</div>
              <div class="columns">
                <div>
                  <h3>Assertions</h3>
                  <ul>{assertion_rows or '<li class="muted">No assertions recorded yet.</li>'}</ul>
                </div>
                <div>
                  <h3>Steps</h3>
                  <ul>{step_rows or '<li class="muted">Scenario has not run yet.</li>'}</ul>
                </div>
              </div>
            </section>
            """
        )

    head_refresh = (
        f'<meta http-equiv="refresh" content="{int(auto_refresh_seconds)}">'
        if auto_refresh_seconds and auto_refresh_seconds > 0
        else ""
    )
    playground_html = _render_search_playground(playground_payload)

    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  {head_refresh}
  <title>SmartAssist QA Demo</title>
  <style>
    :root {{
      --bg: #f9fbff;
      --panel: #ffffff;
      --panel-strong: #f0f5ff;
      --text: #16253a;
      --muted: #57667c;
      --border: #d5deed;
      --pass: #16694d;
      --fail: #ad3041;
      --pending: #87550b;
      --accent: #2549ed;
      --shadow: none;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: var(--text);
      font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      min-height: 100vh;
    }}
    main {{
      max-width: 1180px;
      margin: 0 auto;
      padding: 32px 20px 56px;
    }}
    .hero, .scenario {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 18px;
      box-shadow: var(--shadow);
    }}
    .hero {{
      padding: 28px;
      margin-bottom: 20px;
    }}
    h1 {{
      margin: 0 0 10px;
      font-size: 32px;
      line-height: 1.1;
    }}
    .hero p {{
      margin: 0 0 14px;
      color: var(--muted);
      max-width: 760px;
      line-height: 1.55;
    }}
    .hero-links {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-top: 16px;
    }}
    .hero-links a {{
      color: var(--text);
      text-decoration: none;
      padding: 8px 12px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--panel-strong);
    }}
    .meta, .muted {{
      color: var(--muted);
    }}
    .hero-stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 12px;
      margin-top: 18px;
    }}
    .hero-stats .card {{
      padding: 14px 16px;
      border-radius: 14px;
      border: 1px solid var(--border);
      background: var(--panel-strong);
    }}
    .label {{
      display: block;
      color: var(--muted);
      font-size: 12px;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin-bottom: 6px;
    }}
    .card strong {{
      font-size: 20px;
    }}
    .scenario {{
      padding: 22px;
      margin-bottom: 18px;
    }}
    .scenario-header {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
      align-items: flex-start;
      margin-bottom: 14px;
    }}
    .scenario-description {{
      margin: 6px 0 0;
      color: var(--muted);
      line-height: 1.45;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 90px;
      padding: 8px 12px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
    }}
    .badge.pass {{
      color: var(--pass);
      background: #edf8f2;
      border: 1px solid #badccb;
    }}
    .badge.fail {{
      color: var(--fail);
      background: #fff0f2;
      border: 1px solid #e8bac2;
    }}
    .badge.pending {{
      color: var(--pending);
      background: #fff5e3;
      border: 1px solid #e3c99e;
    }}
    .stats-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }}
    .stats-grid > div {{
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--panel-strong);
      border: 1px solid var(--border);
    }}
    .stats-grid strong {{
      display: block;
      font-size: 18px;
      margin-top: 4px;
    }}
    .artifact-row {{
      color: var(--muted);
      margin-bottom: 16px;
      font-size: 14px;
    }}
    .artifact-row a {{
      color: var(--accent);
      text-decoration: none;
    }}
    .playground {{
      padding: 28px;
      margin-bottom: 20px;
    }}
    .playground-grid {{
      display: grid;
      grid-template-columns: minmax(250px, 320px) minmax(0, 1fr);
      gap: 20px;
      align-items: start;
    }}
    .playground-sidebar,
    .playground-main {{
      display: grid;
      gap: 16px;
    }}
    .playground-box,
    .playground-panel {{
      padding: 18px;
      border-radius: 16px;
      border: 1px solid var(--border);
      background: var(--panel);
    }}
    .playground-input {{
      width: 100%;
      margin-top: 10px;
      padding: 13px 14px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: var(--panel);
      color: var(--text);
      font: inherit;
    }}
    .playground-input:focus {{
      outline: 2px solid var(--accent);
      border-color: var(--accent);
    }}
    .sample-list,
    .corpus-list {{
      display: grid;
      gap: 10px;
      margin-top: 12px;
    }}
    .sample-button {{
      display: grid;
      gap: 4px;
      width: 100%;
      padding: 14px;
      text-align: left;
      color: var(--text);
      border-radius: 14px;
      border: 1px solid var(--border);
      background: var(--panel);
      cursor: pointer;
      transition: border-color 140ms ease, transform 140ms ease, background 140ms ease;
    }}
    .sample-button strong {{
      font-size: 15px;
    }}
    .sample-button span {{
      color: var(--muted);
      line-height: 1.35;
      font-size: 13px;
    }}
    .sample-button:hover,
    .sample-button.active {{
      border-color: var(--accent);
      background: var(--panel-strong);
      transform: translateY(-1px);
    }}
    .corpus-card,
    .result-card {{
      padding: 12px 14px;
      border-radius: 14px;
      border: 1px solid var(--border);
      background: var(--panel);
    }}
    .result-card p,
    .corpus-card p {{
      margin: 8px 0 0;
      line-height: 1.45;
    }}
    .result-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--accent);
      background: var(--panel-strong);
      border: 1px solid var(--border);
    }}
    .memory-group + .memory-group {{
      margin-top: 16px;
    }}
    .memory-group h4 {{
      margin: 0 0 10px;
      font-size: 14px;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}
    .empty-card {{
      margin: 0;
      padding: 14px;
      border-radius: 12px;
      border: 1px dashed var(--border);
      background: var(--panel-strong);
    }}
    .result-context {{
      color: var(--muted);
      font-size: 14px;
    }}
    .playground-columns {{
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    }}
    .columns {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 20px;
    }}
    ul {{
      margin: 0;
      padding-left: 20px;
    }}
    li {{
      margin: 8px 0;
      line-height: 1.45;
    }}
    li.pass strong {{ color: var(--pass); }}
    li.fail strong {{ color: var(--fail); }}
    @media (max-width: 720px) {{
      .scenario-header {{
        flex-direction: column;
      }}
      .badge {{
        min-width: 0;
      }}
    }}
    @media (max-width: 960px) {{
      .playground-grid {{
        grid-template-columns: 1fr;
      }}
    }}
    {REPORT_STYLES}
    .scenario-header > div {{ min-width: 0; }}
    .scenario h2, .meta, .artifact-row {{ overflow-wrap: anywhere; }}
    .artifact-row {{ display: flex; flex-wrap: wrap; gap: 8px 16px; }}
    .artifact-row a {{ display: inline-flex; align-items: center; min-height: 44px; text-decoration: underline; }}
    .hero-links a {{ display: inline-flex; align-items: center; min-height: 44px; color: var(--accent); }}
    .sample-button:hover, .sample-button.active {{ transform: none; }}
    .playground-input:focus {{ outline: 3px solid var(--accent); outline-offset: 3px; }}
    .pill, .memory-group h4 {{ text-transform: none; letter-spacing: normal; }}
    .hero-stats .card, .stats-grid > div {{ min-width: 0; }}
    .hero-stats strong, .stats-grid strong {{ overflow-wrap: anywhere; }}
    @media (max-width: 640px) {{
      main {{ padding: 20px 0 40px; }}
      .hero, .scenario, .playground {{ padding: 20px 16px; }}
      .columns, .playground-columns {{ grid-template-columns: minmax(0, 1fr); }}
      .hero-stats, .stats-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      h1 {{ font-size: 28px; line-height: 1.2; }}
    }}
  </style>
</head>
<body>
  <main>
    {REPORT_NAV}
    <section class="hero">
      <h1>Runtime check report</h1>
      <p>Inspect a saved SmartAssist QA run: scenario results, checks, and before-and-after memory snapshots. These are real test artifacts from the run below. The Search Playground, when available, replays recorded samples.</p>
      <p class="meta">
        Run ID: {html.escape(str(summary.get('run_id', '?')))} |
        Status: {html.escape(str(summary.get('final_status', '?')))} |
        Completed: {html.escape(str(summary.get('completed_count', '?')))} / {html.escape(str(summary.get('scenario_count', '?')))}
      </p>
      <div class="hero-stats">
        <div class="card"><span class="label">Passed</span><strong>{pass_count}</strong></div>
        <div class="card"><span class="label">Failed</span><strong>{fail_count}</strong></div>
        <div class="card"><span class="label">Pending</span><strong>{pending_count}</strong></div>
        <div class="card"><span class="label">Run Directory</span><strong style="font-size:14px">{html.escape(str(run_path))}</strong></div>
      </div>
      <div class="hero-links">
        <a href="{_rel_link(destination, summary_path)}">summary.json</a>
        <a href="{_rel_link(destination, manifest_path)}">manifest.json</a>
        <a href="{_rel_link(destination, run_path / 'summary.txt')}">summary.txt</a>
      </div>
      {"<p class='meta' style='margin-top:14px'>Live watch mode is active. This page refreshes automatically while scenarios complete.</p>" if auto_refresh_seconds else ""}
    </section>
    <section class="report-guide" aria-labelledby="qa-guide-title">
      <h2 id="qa-guide-title">Review this run</h2>
      <p>Start with failed or pending scenarios. Read each assertion, then open the linked snapshots to see what changed. A passing run covers the scenarios listed here; it does not verify every agent or every project.</p>
      <p>Create a fresh run with <code>smartassist qa run</code>. To inspect your own project memory instead, use <code>smartassist dashboard</code>.</p>
    </section>
    {playground_html}
    {''.join(scenario_sections)}
  </main>
</body>
</html>
"""

    destination.write_text(html_text, encoding="utf-8")
    if open_browser:
        webbrowser.open(destination.as_uri())
    return destination

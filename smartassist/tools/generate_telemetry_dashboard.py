from __future__ import annotations

import html
import shlex
import webbrowser
from pathlib import Path

from smartassist.telemetry import get_aggregate_db_path, get_aggregate_summary
from smartassist.ui import REPORT_NAV, REPORT_STYLES


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _render_pairs(pairs: list[tuple[str, int]], empty_label: str) -> str:
    if not pairs:
        return f'<tr><td colspan="2" class="empty">{html.escape(empty_label)}</td></tr>'
    items = []
    for name, count in pairs:
        items.append(
            f"<tr><td><strong>{html.escape(str(name))}</strong></td><td>{int(count)}</td></tr>"
        )
    return "".join(items)


def _render_versions(rows: list[dict]) -> str:
    if not rows:
        return '<div class="empty">No version rollups yet</div>'
    items = []
    for row in rows:
        items.append(
            "<tr>"
            f"<td><strong>{html.escape(row['version'])}</strong></td>"
            f"<td>{row['installs']}</td>"
            f"<td>{_pct(row['setup_conversion']) if row['setup_conversion'] else 'No completions reported'}</td>"
            f"<td>{_pct(row['ready_rate']) if row['ready_rate'] else 'No ready checks reported'}</td>"
            f"<td>{_pct(row['search_success_rate']) if row['search_success_rate'] else 'No hits reported'}</td>"
            f"<td>{_pct(row['satisfaction_ratio']) if row['satisfaction_ratio'] else 'No positive feedback'}</td>"
            f"<td>{row['uninstall_requested']}</td>"
            f"<td>{html.escape(row['latest_period'])}</td>"
            "</tr>"
        )
    return (
        '<table aria-label="Reported activity by SmartAssist version"><thead><tr>'
        '<th scope="col">Version</th><th scope="col">Installs</th><th scope="col">Setup</th><th scope="col">Ready</th>'
        '<th scope="col">Searches with results</th><th scope="col">Positive feedback</th><th scope="col">Uninstall requests</th><th scope="col">Latest period</th>'
        "</tr></thead><tbody>" + "".join(items) + "</tbody></table>"
    )


def generate_html(summary: dict) -> str:
    funnel = summary["funnel"]
    agent_rows = _render_pairs(
        summary["agent_activation"], "No agent activation events yet"
    )
    weak_rows = _render_pairs(summary["weak_categories"], "No weak categories reported")
    failure_rows = _render_pairs(
        summary["failure_clusters"], "No churn or failure clusters yet"
    )
    version_table = _render_versions(summary["versions"])
    title = "SmartAssist Aggregate KPI Dashboard"
    setup_rate = _pct(summary["setup_conversion"]) if funnel["install_started"] else "Not measured"
    ready_rate = _pct(summary["ready_rate"]) if funnel["setup_completed"] else "Not measured"
    search_rate = _pct(summary["search_success_rate"]) if summary["search_success_rate"] else "No hits reported"
    feedback_rate = _pct(summary["satisfaction_ratio"]) if summary["satisfaction_ratio"] else "No positive feedback"
    db_argument = html.escape(shlex.quote(str(summary["db_path"])))
    empty_guide = ""
    if not summary["installs_total"] and not summary["raw_events"]:
        empty_guide = f"""
        <section class="report-guide" aria-labelledby="collect-title">
          <h2 id="collect-title">No telemetry has been imported</h2>
          <p>This report is for operators reviewing adoption across consenting installations. Project lessons appear in <code>smartassist dashboard</code>.</p>
          <p>To collect your own installation's activity, opt in with <code>smartassist telemetry enable</code>, then use SmartAssist.</p>
          <ol>
            <li>Export locally: <code>smartassist telemetry export --output telemetry-bundle.json</code></li>
            <li>Import the bundle: <code>smartassist telemetry ingest --input telemetry-bundle.json --db {db_argument}</code></li>
            <li>Refresh this report: <code>smartassist telemetry dashboard --db {db_argument} --open</code></li>
          </ol>
          <p>Enabling telemetry alone does not upload activity to this report.</p>
        </section>"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  :root {{
    --bg: #f9fbff;
    --card: #ffffff;
    --card-alt: #f0f5ff;
    --border: #d5deed;
    --text: #16253a;
    --muted: #57667c;
    --blue: #2549ed;
    --green: #16694d;
    --amber: #87550b;
    --red: #ad3041;
    --purple: #6445ac;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 40px 24px 80px;
  }}
  .wrap {{ max-width: 1180px; margin: 0 auto; }}
  h1 {{ margin: 0; font-size: 34px; letter-spacing: -1px; }}
  .sub {{ margin-top: 10px; color: var(--muted); font-size: 14px; }}
  .hero {{ margin-bottom: 28px; }}
  .metrics {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 14px; margin-bottom: 28px; }}
  .metric {{ background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px; }}
  .metric .label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .08em; }}
  .metric .value {{ font-size: 24px; font-weight: 800; margin-top: 6px; line-height: 1.3; }}
  .metric .value.text-value {{ font-size: 18px; }}
  .grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 16px; overflow: hidden; }}
  .panel h2 {{ margin: 0; font-size: 16px; padding: 18px 20px; background: var(--card-alt); border-bottom: 1px solid var(--border); }}
  .panel .body {{ padding: 18px 20px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ padding: 12px 10px 12px 0; border-bottom: 1px solid var(--border); text-align: left; font-size: 14px; }}
  th {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .08em; }}
  tr:last-child td {{ border-bottom: none; }}
  strong {{ color: var(--text); }}
  .badge {{ display: inline-flex; padding: 6px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }}
  .badge.blue {{ background: var(--card-alt); color: var(--blue); }}
  .badge.green {{ background: #edf8f2; color: var(--green); }}
  .badge.amber {{ background: #fff5e3; color: var(--amber); }}
  .badge.red {{ background: #fff0f2; color: var(--red); }}
  .badge.purple {{ background: var(--card-alt); color: var(--purple); }}
  .funnel {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
  .step {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px; }}
  .step-label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .08em; }}
  .step-value {{ font-size: 24px; font-weight: 800; margin-top: 8px; }}
  .empty {{ color: var(--muted); font-size: 14px; }}
  @media (max-width: 980px) {{
    .metrics {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .grid {{ grid-template-columns: 1fr; }}
    .funnel {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 640px) {{
    .metrics {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .funnel {{ grid-template-columns: 1fr; }}
  }}
  {REPORT_STYLES}
</style>
</head>
<body>
  <main class="wrap">
    {REPORT_NAV}
    <section class="hero">
      <span class="badge purple">Latest reported week: {html.escape(summary["latest_week"])}</span>
      <h1>Product adoption</h1>
      <p class="report-intro">Operator report for opt-in adoption, setup friction, and reported activity across installations. Use the project memory dashboard to inspect lessons and feedback in one project.</p>
      <details class="sub"><summary>Report source and generation time</summary><p>Generated {html.escape(summary["generated_at"])}</p><p>Source database: {html.escape(summary["db_path"])}</p></details>
    </section>
    {empty_guide}

    <section class="metrics" aria-label="Adoption and latest reported week metrics">
      <div class="metric"><div class="label">Installs in weekly reports</div><div class="value">{summary["installs_total"]}</div></div>
      <div class="metric"><div class="label">Reporting in latest week</div><div class="value">{summary["active_installs_latest_week"]}</div></div>
      <div class="metric"><div class="label">Setup conversion</div><div class="value text-value">{setup_rate}</div></div>
      <div class="metric"><div class="label">Ready checks</div><div class="value text-value">{ready_rate}</div></div>
      <div class="metric"><div class="label">Searches with results</div><div class="value text-value">{search_rate}</div></div>
      <div class="metric"><div class="label">Positive feedback</div><div class="value text-value">{feedback_rate}</div></div>
    </section>

    <section class="panel" style="margin-bottom: 16px;">
      <h2>Current Week Funnel</h2>
      <div class="body">
        <p class="report-detail">Counts for the latest reported week, which may differ from this calendar week. These are events, so repeated setup runs can exceed the number of installations.</p>
        <div class="funnel">
          <div class="step"><div class="step-label">Install Started</div><div class="step-value">{funnel["install_started"]}</div></div>
          <div class="step"><div class="step-label">Setup Completed</div><div class="step-value">{funnel["setup_completed"]}</div></div>
          <div class="step"><div class="step-label">Doctor Ready</div><div class="step-value">{funnel["doctor_ready"]}</div></div>
          <div class="step"><div class="step-label">Seed Completed</div><div class="step-value">{funnel["seed_completed"]}</div></div>
        </div>
      </div>
    </section>

    <section class="grid">
      <div class="panel">
        <h2>Activation by Agent</h2>
        <div class="body"><table aria-label="Activation by agent"><thead><tr><th scope="col">Agent</th><th scope="col">Reported activations</th></tr></thead><tbody>{agent_rows}</tbody></table></div>
      </div>
      <div class="panel">
        <h2>Activity over time</h2>
        <div class="body">
          <div class="funnel">
            <div class="step"><div class="step-label">7+ day span</div><div class="step-value">{summary["retention"]["d7"]}</div></div>
            <div class="step"><div class="step-label">30+ day span</div><div class="step-value">{summary["retention"]["d30"]}</div></div>
            <div class="step"><div class="step-label">Uninstall requests</div><div class="step-value">{funnel["uninstall_requested"]}</div></div>
            <div class="step"><div class="step-label">Raw events</div><div class="step-value">{summary["raw_events"]}</div></div>
          </div>
          <p class="report-detail">The 7-day and 30-day counts include installations whose first and last reported active days are at least 7 or 30 days apart. They are activity-span counts, not cohort retention rates. Uninstall requests are from the latest reported week; raw events include all imported periods.</p>
        </div>
      </div>
      <div class="panel">
        <h2>Top Weak Categories</h2>
        <div class="body"><p class="report-detail">Categories marked weak in the latest reported week.</p><table aria-label="Reported weak categories"><thead><tr><th scope="col">Category</th><th scope="col">Reports</th></tr></thead><tbody>{weak_rows}</tbody></table></div>
      </div>
      <div class="panel">
        <h2>Failure Clusters</h2>
        <div class="body"><p class="report-detail">Setup failures, doctor warnings, and uninstall requests across all imported periods.</p><table aria-label="Reported failures"><thead><tr><th scope="col">Event and stage</th><th scope="col">Events</th></tr></thead><tbody>{failure_rows}</tbody></table></div>
      </div>
    </section>

    <section class="panel" style="margin-top: 16px;">
      <h2>Version Comparison</h2>
      <div class="body"><p class="report-detail">All imported weekly reports grouped by version. Zero-valued rates without a reported denominator are described as having no successes reported.</p><div class="table-scroll" role="region" aria-label="Version comparison table" tabindex="0">{version_table}</div></div>
    </section>
    <section class="report-guide" aria-labelledby="definitions-title">
      <h2 id="definitions-title">Read the rates</h2>
      <p>Setup conversion is setup completions divided by install starts. Ready checks are successful doctor checks divided by setup completions. Both use the latest reported week.</p>
      <p>Searches with results is the share of searches returning at least one lesson. Positive feedback is positive signals divided by all feedback signals. A search hit does not prove that an answer was correct.</p>
      <p>Without a denominator, a rate is not measured. Search and feedback rates with no recorded successes show a description instead of a measured zero percentage. Repeated events can make event-based setup rates exceed 100%.</p>
    </section>
  </main>
</body>
</html>"""


def generate_dashboard(
    db_path: Path | str | None = None,
    *,
    output_path: Path | str | None = None,
    open_browser: bool = False,
) -> Path:
    aggregate_db = Path(db_path or get_aggregate_db_path()).expanduser().resolve()
    summary = get_aggregate_summary(aggregate_db)
    destination = (
        Path(output_path).expanduser().resolve()
        if output_path is not None
        else Path.cwd().resolve() / "smartassist-aggregate-dashboard.html"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(generate_html(summary), encoding="utf-8")
    if open_browser:
        webbrowser.open(destination.as_uri())
    return destination

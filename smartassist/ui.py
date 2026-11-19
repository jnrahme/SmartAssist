"""Shared presentation for standalone SmartAssist reports (no network required)."""

REPORT_STYLES = """
:root {
  color-scheme: light;
  --bg: #f9fbff; --bg-card: #fff; --bg-alt: #edf2ff;
  --card: #fff; --card-alt: #f0f5ff;
  --panel: #fff; --panel-strong: #f0f5ff;
  --text: #16253a; --dim: #43546d; --muted: #57667c;
  --border: #d5deed; --border-subtle: #e8edf6;
  --blue: #2549ed; --accent: #2549ed; --green: #16694d;
  --pass: #16694d; --fail: #ad3041; --pending: #87550b;
  --red: #ad3041; --amber: #87550b; --yellow: #87550b;
  --orange: #9a5318; --purple: #6445ac; --cyan: #126e88;
  --shadow: 0 8px 24px rgba(22,37,58,.04);
}
html { scroll-padding-top: 1.5rem; overflow-wrap: break-word; }
body {
  background: var(--bg); color: var(--text); font-size: 16px;
  font-family: 'Manrope', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  line-height: 1.65;
}
h1, h2, h3 { text-wrap: balance; letter-spacing: -.035em; }
a { color: var(--blue); text-underline-offset: 3px; }
button, input, select, summary, a { touch-action: manipulation; }
button, summary { min-height: 44px; }
button, input, select { font: inherit; }
:focus-visible { outline: 3px solid var(--blue); outline-offset: 4px; }
input { min-height: 48px; }
table { font-variant-numeric: tabular-nums; }
th { text-transform: none; letter-spacing: normal; font-size: 14px; }
th, td { overflow-wrap: anywhere; }
pre, code { overflow-wrap: anywhere; }
.metric .label, .metric-lbl, .step-label, .label {
  font-size: 14px; text-transform: none; letter-spacing: normal;
}
.metric .value, .metric-val, .step-value { font-variant-numeric: tabular-nums; }
.metric-val[style] { color: var(--ink, #16253a) !important; }
.report-nav { display: flex; flex-wrap: wrap; gap: 12px 24px; margin-bottom: 28px; font-size: 14px; }
.report-nav a { display: inline-flex; align-items: center; min-height: 44px; }
.skip-link { position: fixed; top: 12px; left: 12px; padding: 12px 20px; z-index: 20; background: var(--text); color: #fff; transform: translateY(-160%); }
.skip-link:focus { transform: translateY(0); }
.report-intro { color: var(--dim); max-width: 72ch; margin: 12px 0 20px; }
.report-guide { background: var(--bg-alt); border: 1px solid var(--border); border-radius: 12px; padding: 20px; margin: 24px 0; }
.report-guide h2 { font-size: 20px; margin: 0 0 8px; }
.report-guide p { margin: 8px 0; }
.report-guide code { color: var(--blue); }
.report-detail { color: var(--muted); font-size: 14px; margin: 8px 0 16px; }
.table-scroll { overflow-x: auto; max-width: 100%; }
.table-scroll table { min-width: 680px; }
.empty { padding: 16px 0; color: var(--muted); }
.status-wait { background: var(--bg-alt); color: var(--dim); }
.feed-live-dot { animation: none; }
.event-badge, .lesson-cat, .badge, .status-badge { font-size: 12px; text-transform: none; letter-spacing: normal; }
.event-text, .lesson-text, .feed-title, .lesson-context { font-size: 14px; }
.event-text, .lesson-text, .lesson-context { overflow-wrap: anywhere; }
.project-path, .sub, .meta { overflow-wrap: anywhere; }
@media (max-width: 640px) {
  body { padding: 24px 16px 48px; }
  .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .metric { min-width: 0; padding: 16px 12px; }
  .metric-val { font-size: 24px; }
  .header-meta, .event { flex-wrap: wrap; }
  .grid-2, .grid { grid-template-columns: minmax(0, 1fr); }
  .event-text { flex-basis: 100%; }
  .report-nav { gap: 8px 16px; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
}
"""

REPORT_NAV = """
<nav class="report-nav" aria-label="SmartAssist help">
  <a href="https://smartassist-memory.com/">SmartAssist</a>
  <a href="https://smartassist-memory.com/architecture.html">How memory works</a>
  <a href="https://github.com/jnrahme/SmartAssist#install">Setup guide</a>
  <a href="https://github.com/jnrahme/SmartAssist/discussions">Get help</a>
</nav>
"""

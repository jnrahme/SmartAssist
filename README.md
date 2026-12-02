<p align="center">
  <img src="https://img.shields.io/badge/python-3.10+-blue?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT License">
  <img src="https://img.shields.io/badge/agents-Claude%20%7C%20Codex%20%7C%20Gemini%20%7C%20ChatGPT%20%7C%20Amp%20%7C%20OpenCode-violet?style=flat-square" alt="Multi-Agent">
</p>

<h1 align="center">SmartAssist Memory</h1>

<p align="center">
  <strong>Local project memory for coding agents.</strong><br>
  <em>Teach a repository once. SmartAssist keeps the rule and the correction behind it, then brings the relevant context back on a later task. Best validated today on Claude Code.</em>
</p>

<p align="center">
  <a href="https://smartassist-memory.com">Website</a> ·
  <a href="https://smartassist-memory.com/architecture.html">How memory works</a> ·
  <a href="smartassist-overview.html">Architecture Overview</a> ·
  <a href="https://github.com/jnrahme/SmartAssist/discussions">Discussions</a> ·
  <a href="https://github.com/jnrahme/SmartAssist/issues/new/choose">Feedback</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="SECURITY.md">Security</a>
</p>

---

## Install

```bash
pipx install git+https://github.com/jnrahme/SmartAssist.git
smartassist setup
```

This is the supported install path today.

Run `smartassist setup` **inside the project** you want to teach. It configures
Claude Code for that project. For Codex, use `smartassist setup-agent codex`
after installing the package.

### Your first useful lesson

1. Open your coding agent in the configured project and work on a real task.
2. When something needs correcting, give a specific project preference. For
   example: `:( Use the existing theme tokens instead of hardcoded colors in this project.`
3. Ask your agent to search memory for that convention on a later task. Open
   `smartassist dashboard` to inspect the stored rules and recorded activity.

Claude Code can capture feedback through its hooks. Other agents use their
instructions and the `apply_feedback_protocol` tool. SmartAssist supplies context;
it does not retrain the AI model. Each project keeps its own local memory.

If setup is unclear, `smartassist --help` shows the first steps and
`smartassist doctor` checks Claude Code setup in the current project. The
[visual architecture guide](https://smartassist-memory.com/architecture.html)
walks through an example without requiring knowledge of retrieval or machine learning.

Local checkout for development:

```bash
git clone https://github.com/jnrahme/SmartAssist.git
cd SmartAssist
pipx install .
```

Not live yet:

- `pipx install smartassist`
- `npm install -g smartassist-memory`
- `brew install smartassist-memory/tap/smartassist`
- `curl -fsSL https://smartassist-memory.com/install | sh`

Prerequisites: Python 3.10+

The default install is light (about 60 MB) and searches with SmartAssist's
lexical ranking plus SQLite FTS5. Optional semantic retrieval needs the
`semantic` extra (sentence-transformers and LanceDB, about 2 GB with the model):
`pipx install "smartassist[semantic] @ git+https://github.com/jnrahme/SmartAssist.git"`.

### Keep memory in git (`sync-jsonl`)

If your lessons live in a git-tracked JSONL file (one `{"id", "title" or "lesson",
"prevention_rule", "category"}` object per line), `smartassist sync-jsonl lessons.jsonl`
imports them under their own ids, retires ones removed from the file, and writes
the learned feedback (boosts, ups/downs, Thompson state) to
`lessons.smartassist-state.json` next to it. Commit both files and a fresh machine
can rebuild the same memory with one command.

---

## Agent Setup Surfaces

```bash
# First install SmartAssist from this repo
pipx install git+https://github.com/jnrahme/SmartAssist.git

# Claude Code
smartassist setup

# Codex
smartassist setup-agent codex

# Register everything SmartAssist currently supports
smartassist setup-agent all
```

| Agent | MCP Tools | Auto-Injection | Hooks | Setup |
|---|---|---|---|---|
| **Claude Code** | Yes | Yes (every prompt) | Yes (5 hooks) | `smartassist setup` |
| **Codex** | Yes | Via global Codex AGENTS | No | `smartassist setup-agent codex` |
| **Gemini** | Via HTTP | Via generated system instructions | No | Function declarations + system instructions |
| **ChatGPT** | Via HTTP | Via GPT instructions | No | OpenAPI custom action + GPT instructions |
| **Amp** | Via CLI | Via workspace skill | No | `smartassist setup-agent amp` |
| **OpenCode** | Yes | Via `opencode.json` instructions | No | `smartassist setup-agent opencode` |
| **Grok Bot** | Via CLI (`smartassist tool`) | Via generated instructions | No | `smartassist setup-agent grok` |

Claude Code gets the richest experience with automatic hook injection on every prompt. Codex has setup plus targeted validation in this repo. The other agents rely on their native instruction surfaces and the same SmartAssist feedback workflow through `apply_feedback_protocol`, but they still need broader end-to-end runtime validation before the whole matrix should be treated as equally production-ready.

OpenCode setup writes a project-local `opencode.json` that includes the SmartAssist MCP
server, the generated `.smartassist/opencode-instructions.md` file, and recommended model
defaults: `anthropic/claude-sonnet-4-5` for the main model and
`anthropic/claude-haiku-4-5` for `small_model`. If your team uses another provider, edit the
top-level `model` and `small_model` strings after setup.

---

## What it’s for

SmartAssist is made for coding agents working in a real repository. You correct
the work once — `:)` , `:(`, or a thumbs up or down — and the project keeps a
reusable lesson instead of losing that preference when the chat ends.

It does four jobs:

1. **Remember** a project rule (semantic memory) and the correction behind it (episodic memory).
2. **Rank** lessons with per-lesson Thompson sampling, and track category reliability separately.
3. **Deliver** a small working-memory mix on a later prompt. Claude Code hooks do this automatically. Other agents use their instruction surface and tools such as `rag_search` and `apply_feedback_protocol`.
4. **Guard Claude Code actions** before a shell command or file edit runs. See [Guards](#guards-on-claude-code).

Search is lexical by default, in the project’s own SQLite store. Optional local
semantic retrieval uses `BAAI/bge-small-en-v1.5`. LanceDB, when enabled, is a
derived cache, not a second source of truth. SmartAssist does not retrain the
model.

## How It Works

1. **You give feedback** — `:)` or `:(` with context
2. **Your AI stores reusable feedback** — Claude hooks can auto-create lessons from live feedback, while non-hook agents use `apply_feedback_protocol` to dedupe, boost, merge, or create the right lesson
3. **Thompson Sampling learns** — per-lesson Beta-Bernoulli bandits rank lessons by proven impact
4. **Best lessons injected** — dual-memory: project rules (semantic) + past corrections (episodic)
5. **Your AI gets it right** — the system improves with every interaction

### The RLHF Reinforcement Loop

Every feedback signal makes the system smarter:

- Positive feedback (`:)`) → `alpha += fractional credit` → lesson ranks higher
- Negative feedback (`:(`) → `beta += fractional credit` → lesson ranks lower
- New lessons get fair exploration (Beta(1,1) = uniform prior)
- Stale lessons gradually re-enter exploration (30-day decay)
- The system never stops learning

---

## Semantic Retrieval (opt-in)

Lexical retrieval is the default: fast and precise, but it misses paraphrased
prompts. Semantic retrieval adds a warm local embedding service
(`BAAI/bge-small-en-v1.5`) and fuses its similarity with the lexical score
([ADR 0002](docs/adr/0002-semantic-retrieval-service.md)).

Enable it per project:

```bash
echo '{"semantic_retrieval": true}' > .claude/smartassist/data/settings.json
# or for every project: export SMARTASSIST_SEMANTIC=1
```

The first prompt starts the service in the background and uses lexical
retrieval; later prompts use the hybrid ranking (~30 ms per query). The
service listens on a user-only Unix socket and exits after 30 minutes idle.
If it is unavailable, prompts fall back to lexical retrieval instead of
waiting.

Measure retrieval on your own store with
[`benchmarks/retrieval_eval.py`](benchmarks/retrieval_eval.py).

## MCP Tools

| Tool | What it does |
|---|---|
| `rag_search` | Search lessons and past corrections with the same ranking the prompt hook uses |
| `rag_dashboard` | View Thompson reliability scores, corpus stats, feedback metrics |
| `rag_feedback` | Record whether a suggestion was helpful or not |
| `apply_feedback_protocol` | Normalize feedback, dedupe against existing lessons, boost overlaps, and create only when needed |
| `create_lesson` | Store a new lesson with quality gates and Thompson update |
| `compare_lesson` | Draft a lesson for A/B comparison without storing |
| `boost_lesson` | Increase a lesson's Thompson priority |
| `demote_lesson` | Reduce a lesson's priority or retire it |
| `merge_lessons` | Consolidate overlapping lessons into one principle |

---

## Architecture

### Retrieval Stack

- **One retrieval path** for the prompt hook and `rag_search`, measured by `benchmarks/retrieval_eval.py`
- **Keyword search**: IDF-coverage matching with stemming and weighted synonyms (<50ms)
- **Semantic search (opt-in)**: bge-small-en-v1.5 through a shared local embedding service (ADR 0002)
- **Reranking**: Thompson Sampling on user feedback
- **Quality filters**: retired, stale (contradicts the repo) and synthetic entries never reach the agent
- **Dual-memory**: MemAlign pattern — project rules (lessons) + past corrections (episodes)
- **Storage**: SQLite canonical store (smartassist.db) with FTS5 search projection

### Guards on Claude Code

The PreToolUse hook (`smartassist-commit-hook`) runs before Bash, Edit, and Write actions:

| Behavior | What it does |
|---|---|
| Catastrophic commands | Denies force-push, `git reset --hard`, forced `git clean`, recursive deletion of `/` or the home directory, `DROP TABLE` from a shell client, and cloud or cluster wipes |
| Credential files | Asks before credential files and real `.env` edits. Refuses private key material in the tool call |
| Thumbs-down hold | Asks again before the same command after a thumbs-down, until you say “go ahead” or run `smartassist holds release` |
| Learned boundaries | Repeated corrections that name a prohibited command can become ask-before rules |
| Secret redaction | Secret-shaped strings are redacted before lessons, feedback text, and logs are stored |
| Doctor warnings | `smartassist doctor` reports ready, ready with warnings, or needs attention. It warns when a later PreToolUse hook could rewrite a Bash command the gate already allowed |

Quoted text that only mentions one of those commands is not treated as running it. These guards are part of the Claude Code hook path. Other agents use the memory and feedback tools without this automatic gate.

### Hook Lifecycle (Claude Code)

| Event | Command | Purpose |
|---|---|---|
| `UserPromptSubmit` | `smartassist-prompt-inject` | Inject lessons + detect feedback + Thompson rerank |
| `SessionStart` | `smartassist-session-start` | Inject boundary pack for weak categories |
| `PreToolUse` | `smartassist-commit-hook` | Gate enforcement + commit analysis |
| `PostToolUse` | `smartassist-show-lessons` | Display retrieved lessons after search |
| `SessionEnd` | `smartassist-session-end` | Save session analytics + refresh boundary pack |

### Data Layout

| Path | Purpose |
|---|---|
| `<project>/.claude/smartassist/data/smartassist.db` | Canonical SQLite store (lessons, scores, events, Thompson, search projection) |
| `<project>/.claude/smartassist/data/` | Compatibility exports (curated_lessons.json, feedback_log.jsonl) |
| `<project>/.claude/smartassist/lancedb/` | Optional LanceDB vector cache (off by default, ADR 0003) |
| `<project>/.mcp.json` | Project-scoped MCP registration |

---

## Deep Seed — LLM-Powered Codebase Analysis

```bash
smartassist seed --deep              # auto-detects Claude/Codex/Ollama
smartassist seed --deep --llm claude # use Claude Code CLI (zero config)
smartassist seed --deep --llm codex  # use Codex CLI (zero config)
smartassist seed --deep --llm ollama # use local Ollama (free)
smartassist seed --deep --llm anthropic --model claude-opus-4-20250514
smartassist seed --deep --llm custom --model meta-llama/Llama-3-70b
```

Analyzes your codebase (git history, PR reviews, configs, test utilities, CI pipelines, code structure) and dynamically calculates how many lessons to create based on project complexity:

- 973 source files → 46 lessons
- 50 source files → 20 lessons
- Monorepo with CI + custom test utils → more testing and build lessons
- Simple project → fewer, more focused lessons

Works with any LLM: Claude, Codex, Anthropic API, OpenAI API, Ollama (local), or any OpenAI-compatible endpoint (Together, Groq, Mistral, Fireworks, LM Studio).

---

## Commands

```bash
smartassist setup              # Full Claude Code setup (MCP + hooks + init)
smartassist setup-agent <agent> # Register with: claude, codex, gemini, chatgpt, amp, opencode, grok, all
smartassist doctor             # Audit Claude Code setup, including warnings
smartassist holds              # List commands paused after a thumbs-down
smartassist holds release      # Clear those pauses
smartassist init               # Initialize current project
smartassist serve              # Start MCP server (stdio)
smartassist health             # Run health checks
smartassist seed               # Seed lessons from CLAUDE.md
smartassist seed --deep        # LLM-powered codebase analysis (architect-level lessons)
smartassist vectorize          # Rebuild the optional vector cache
smartassist maintenance        # Run staleness + compaction
smartassist analyze            # Show usage analytics
smartassist dashboard          # Generate HTML dashboard
smartassist uninstall          # Remove from Claude config
smartassist version            # Show version
claude-sa                      # Launch Claude Code with SmartAssist monitor
```

---

## Feedback, Support, and Contributing

| Need | Best path |
|---|---|
| Setup friction | [Open the setup issue form](https://github.com/jnrahme/SmartAssist/issues/new/choose) |
| Product feedback | [Use the feedback chooser](https://github.com/jnrahme/SmartAssist/issues/new/choose) |
| Bugs | [File a bug report](https://github.com/jnrahme/SmartAssist/issues/new/choose) |
| Questions and discussion | [Use GitHub Discussions](https://github.com/jnrahme/SmartAssist/discussions) |
| Contributing | [Read CONTRIBUTING.md](CONTRIBUTING.md) |
| Community expectations | [Read CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |
| Security issues | [Follow SECURITY.md](SECURITY.md) |

Good places to start contributing:

- issues labeled `good first issue`
- issues labeled `help wanted`
- onboarding, docs, and QA workflow improvements

Maintainers planning outreach or contributor follow-up can use the runbook at
[`docs/runbooks/growth-engine.md`](docs/runbooks/growth-engine.md).

Exact launch copy for X, Reddit, and Show HN lives in
[`docs/runbooks/launch-pack.md`](docs/runbooks/launch-pack.md).

---

## Troubleshooting

### `smartassist` not found

```bash
pipx ensurepath
# Open a new terminal, then:
smartassist setup
```

### Doctor says MCP registration missing

```bash
smartassist setup          # For first project
smartassist init           # For additional projects
```

### Remove SmartAssist

```bash
smartassist uninstall      # Remove from Claude config
pipx uninstall smartassist # Remove the package
```

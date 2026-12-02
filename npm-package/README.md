# SmartAssist Memory

> Draft package README for the upcoming npm release. `smartassist-memory` is not published to npm yet, so this is not the current supported public install path.

Local project memory for coding agents. A correction becomes a project rule and the history behind it, then the relevant context can return on a later task. This package does not retrain the model. Planned package support targets Claude Code first. Claude Code is also the path with command guards. Other agents are setup surfaces.

## Planned npm install (not live today)

```bash
# Future command after the npm package is published
npx smartassist-memory init
```

This section describes the intended npm flow after publish. Today, use the supported repo install from the main README: `pipx install git+https://github.com/jnrahme/SmartAssist.git`.

## Planned Agent Setup Surfaces (after npm publish)

```bash
# Future examples after npm publish

# Claude Code
smartassist-memory init --agent claude

# Codex
smartassist-memory init --agent codex

# Any agent — auto-detect
npx smartassist-memory init

# Specific agent
npx smartassist-memory init --agent codex
npx smartassist-memory init --agent gemini
npx smartassist-memory init --agent all
```

| Agent | MCP Tools | Auto-Injection | Hooks | Setup |
|---|---|---|---|---|
| Claude Code | Yes | Yes (every prompt) | Yes | `smartassist setup` |
| Codex | Yes | Via global Codex AGENTS | No | `setup-agent codex` |
| Gemini | Via HTTP | Via generated system instructions | No | Function declarations |
| ChatGPT | Via HTTP | Via GPT instructions | No | OpenAPI custom action |
| Amp | Via CLI | Via workspace skill | No | `setup-agent amp` |
| OpenCode | Yes | Via `opencode.json` instructions | No | `setup-agent opencode` |

## How It Works

1. You give feedback (`:)`, `:(`, or a thumbs up or down) with context
2. Claude Code hooks can store a lesson. Other agents use `apply_feedback_protocol` to dedupe, boost, merge, or create one
3. Per-lesson Thompson sampling learns which lessons help. A separate loop tracks category reliability
4. A later prompt can receive a small mix of the project rule and the past correction
5. On Claude Code, a PreToolUse gate can deny, ask, or allow before the tool runs

## Features

- **Project memory** — semantic rules, episodic corrections, and a working-memory mix for the current prompt
- **Per-lesson reinforcement** — Thompson sampling with Beta-Bernoulli bandits, separate from category reliability
- **Search** — lexical ranking by default. Optional local semantic retrieval uses `BAAI/bge-small-en-v1.5`. LanceDB, when enabled, is a derived cache
- **Claude Code guards** — denies catastrophic shell commands, asks before credential files, refuses private key material, pauses a command after a thumbs-down, can learn ask-before rules from repeated corrections, and redacts secret-shaped text before storage
- **Doctor** — reports ready, ready with warnings, or needs attention, including a warning when a later hook could rewrite an allowed command
- **Agents** — Claude Code is the validated hook path. Codex, Gemini, ChatGPT, Amp, OpenCode, and Grok Bot have setup surfaces
- **Project-scoped** — each repository has its own SQLite store
- **Planned npm flow** — not the supported install path until this package is published

## Links

- Website: https://smartassist-memory.com

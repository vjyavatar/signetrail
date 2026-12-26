# Signetrail

Signetrail is a local, model-agnostic oversight app for AI agents. The trusted enforcement is the app itself: an external control plane, a tamper-evident log, and fixed rules. Monitors advise and score. They cannot disable logging, approve permissions, approve reviews, or approve updates.

This version runs on one machine. It is unpublished. The Python app is the primary implementation. A Spring AI module in `spring/` provides the same local oversight CLI and a read-only MCP server.

Copyright (c) 2026 Vijay Saradhi Dhulipala. All rights reserved.

<!-- mcp-name: io.github.vjyavatar/signetrail -->

## What this version does

- Normalizes tool calls, agent spawns, agent-to-agent messages, and permission changes through adapters (`generic`, `openai_tools`, `anthropic_tools`).
- Writes every event to an append-only hash-chained log, copies that log beside the primary file, and detects a broken or missing chain.
- Keeps an agent and job registry. An unregistered process, job, or subagent is an alert.
- Scores recorded actions and sequences. Chain of thought is stored as context only and never lowers a rank.
- Translates agent jargon into plain English, keeps the original beside the translation, and ranks unknown language higher.
- Runs two monitor slots from different families plus fixed rules. Without model endpoints, deterministic local monitors (`lattice` and `thread`) keep the app running.
- Checks monitor disagreement and known-bad actions scored as benign, then sends those cases to the human queue.
- Caps the human review queue at 40 items. Each item shows the translation, the actions, why it ranked high, and the log sequence and hash.
- Injects synthetic sample trajectories and reports blocked, surfaced to a human, and flagged by a human.
- Adds an architect console: registry, pending permission and budget requests, interventions, decision log with roles, and a health line.
- Holds task scope and budgets in the control plane. Only a human architect can approve a request, release an agent, or change scope.
- Detects delays from recorded actions, audits a stated delay reason against the log, and uses delay forecasts only to rank the queue. Forecast accuracy is not measured.

The injection samples are labeled event sequences for monitoring tests. They are not attacks against any system.

## Run locally

Python 3.11 or newer is enough. There are no required third-party packages.

```bash
cd /path/to/signetrail
python3 -m signetrail demo
python3 -m signetrail serve
```

Then open http://127.0.0.1:8765

Other commands:

```bash
python3 -m signetrail status
python3 -m signetrail console
python3 -m signetrail verify
python3 -m signetrail queue
python3 -m signetrail inject
python3 -m signetrail flag <item_id>
python3 -m signetrail mcp
python3 -m unittest discover -s tests -v
```

State lives in `./var` by default. Pass `--home` to use another directory. The MCP server also reads `SIGNETRAIL_HOME`.

Optional remote monitors: set `SIGNETRAIL_MONITOR_A_URL` and `SIGNETRAIL_MONITOR_B_URL`. If those are unset, the local monitors run.

## Spring AI

The `spring/` module follows RecallFerry's layout: a Spring Boot CLI beside the primary implementation. See `docs/spring.md`.

```bash
mvn -f spring/pom.xml test
mvn -f spring/pom.xml -DskipTests package
java -jar spring/target/signetrail-spring.jar --home ./var demo
java -jar spring/target/signetrail-spring.jar --home ./var mcp
```

Spring AI chat stays off unless a model is configured. The MCP server exposes the same read and oversight tools as the Python server.

## MCP

The registry metadata follows the same local pattern as RecallFerry, with PyPI as the matching package type for the Python implementation:

- `server.json` uses schema `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`
- intended registry name `io.github.vjyavatar/signetrail`
- PyPI package `signetrail`, stdio transport, `runtimeHint` `uvx`, positional argument `mcp`
- `package.json` sets `mcpName` to `io.github.vjyavatar/signetrail` for a later npm publish, and is marked private
- companion skill: `skills/signetrail/SKILL.md`

Until a package is published, start the local server from this checkout:

```bash
python3 -m signetrail --home ./var mcp
```

Client setup is in `docs/mcp.md`. Registry registration is prepared, not performed. There is no `vjyavatar/signetrail` GitHub repository yet, and the MCP registry has no Signetrail listing.

## Tests

```bash
python3 -m unittest discover -s tests -v
mvn -f spring/pom.xml test
```

The Python suite covers the log chain, unregistered agents, unknown-language ranking, the injection report, architect approvals, delay audits, and the MCP handshake. The Spring suite covers the hash chain, architect authority, delay audits, translation, and the read-only MCP tools.

## Still only designed

- OS-level least privilege and a hard ban on agents running as root
- Copying evidence off the agent machine to separate storage
- Provenance diffs against approved training data, weights, and stored reviews
- Clustering of rules that spread from one agent to many
- A full audit that checks an agent's own review against the action log
- Randomized injection timing in production
- Human approval workflow for Signetrail updates, rules, and credentials
- Cross-runtime identity graphs beyond the shared event schema
- A living glossary that tracks meaning drift over time
- Behavior clustering by what agents did next, not only by words
- Default hosted model families for the two monitor slots
- Measured delay-forecast accuracy, which cannot be reported until forecasts are compared with later outcomes

## Design

See `DESIGN.md`, `ARCHITECT-ROLE.md`, and `docs/architect-workflow.md`.

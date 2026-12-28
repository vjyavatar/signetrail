# Signetrail

Signetrail is a local, model-agnostic oversight app for AI agents. The trusted enforcement is the app itself: an external control plane, a tamper-evident log, and fixed rules. Monitors advise and score. They cannot disable logging, approve permissions, approve reviews, or approve updates.

This version runs on one machine, with a read-only hosted demo for remote MCP. The source and the 0.3.2 release are public on GitHub, and both the local MCP bundle and the remote demo endpoint are listed in the MCP registry. The Python app is the primary implementation. A Spring AI module in `spring/` provides the same local oversight CLI and a read-only MCP server.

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

### How the local architect is identified

- Each `serve` start creates a random local token. It is placed only in the review page served from this machine.
- The review page sends that token as the `X-Signetrail-Token` header on every decision.
- A decision is accepted only when all of these hold:
  - the token matches
  - the body names `role: architect`
  - `Origin`, if sent, is the local review UI (`http://127.0.0.1:<port>` or `http://localhost:<port>`)
  - `Content-Type` is `application/json`
  - `Host` is this local server
- A missing role is refused. It is no longer treated as the architect.
- Every refusal is written to the hash-chained log as an intervention with action `refused`, recorded as `control_plane`.
- There is no separate login. Anyone or any program on this machine that can open the review page can read the token. The token stops other websites and callers that never loaded the page.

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

Signetrail supports both a local MCP server and a remote MCP address. The remote address is a public demo that uses built-in example data only.

The public listing is [io.github.vjyavatar/signetrail](https://registry.modelcontextprotocol.io/v0/servers/io.github.vjyavatar%2Fsignetrail/versions/latest), version 0.3.2. It lists both the local MCP bundle on the [v0.3.2 release](https://github.com/vjyavatar/signetrail/releases/tag/v0.3.2) (stdio transport) and the remote Streamable HTTP demo at `https://signetrail-mcp.onrender.com/mcp`.

### Local

Download `signetrail-0.3.2.mcpb` from the release and open it with an MCP client that supports MCP bundles. The bundle starts the read-only MCP server on your computer.

From a source checkout, start the same local server with:

```bash
python3 -m signetrail --home ./var mcp
```

The Spring AI module can start the same local read-only server:

```bash
java -jar spring/target/signetrail-spring.jar --home ./var mcp
```

Local state stays in `./var` unless you pass `--home` or set `SIGNETRAIL_HOME`. Client setup is in `docs/mcp.md`. The companion skill is `skills/signetrail/SKILL.md`.

### Remote

Paste this URL into an MCP client as a Streamable HTTP server:

```text
https://signetrail-mcp.onrender.com/mcp
```

No sign-in and no API key are needed. The remote demo uses built-in synthetic Signetrail example data only. It does not accept uploads, real logs, or free text. Its tools are read-only:

- `list_registry`
- `read_events`
- `check_log_integrity`
- `view_human_queue`
- `translate_message`, which translates one built-in example message chosen by name
- `read_delay_audits`
- `health_line`

The demo source is in `hosted/`. A remote server for real agent logs would need a login, and it would need a decision about where those logs are stored. The local server remains the place for logs that should stay on one machine.

The MCP registry listing for version 0.3.2 includes both the local bundle and this remote Streamable HTTP URL.

The MCP tools stay read-only in both modes. They do not approve permissions, edit the log, release an agent, or change policy.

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

### Log anchor (local change, not released)

- After every append, Signetrail writes a signed checkpoint of the latest sequence number and hash to `anchor/checkpoint.json`, with its key in `anchor/checkpoint.key`. Both are outside `log.jsonl` and `evidence/log.jsonl`.
- `verify` fails if the newest entries were cut from both copies, if the checkpoint is missing, or if its signature is wrong.
- Limit: the anchor is on the same machine. Someone who can read the key and rewrite the checkpoint, or who restores an older signed checkpoint together with the matching older logs, can still cut the tail without detection. Copying the checkpoint off the machine is still only designed.
- A log written before this change has no checkpoint, so `verify` reports it as unconfirmed until it is reset or migrated.

### Who can pause (local change, not released)

- The control plane can pause an agent on its own only when that job's preset budget limit is actually exceeded. The reason text is not trusted.
- Any other pause, and every release, needs the human architect.
- Agents and monitors still cannot pause, approve, or release.

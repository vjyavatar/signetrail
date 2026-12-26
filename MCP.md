# Signetrail MCP server

This is the local MCP package for Signetrail. It is unpublished. Do not submit it to the MCP Registry until the repository and package are public and reviewed.

Signetrail is implemented in Python, with a Spring AI module in `spring/`. The matching registry package type for the primary implementation is PyPI, not npm. RecallFerry's npm pattern is followed for the manifest shape: schema, `io.github.vjyavatar/...` name, stdio transport, and a positional `mcp` argument. `package.json` still records `mcpName` for a later npm publish. The Spring jar is a local CLI and is not published to Maven.

## What the server exposes

Read and oversight tools only:

- `list_registry`
- `read_events`
- `check_log_integrity`
- `view_human_queue`
- `translate_message`
- `read_delay_audits`
- `health_line`
- `list_pending_requests`
- `read_decision_log`

The server does not expose tools that approve permissions, edit the log, release an agent, or change policy.

## Run locally

```bash
python3 -m signetrail --home ./var mcp
java -jar spring/target/signetrail-spring.jar --home ./var mcp
```

The server speaks MCP over stdio. Point a local MCP client at that command. See `docs/mcp.md`.

## Registry metadata prepared locally

`server.json` uses the current official schema:

- schema: `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`
- intended name: `io.github.vjyavatar/signetrail`
- intended package: PyPI `signetrail` `0.3.0`
- stdio transport, `runtimeHint` `uvx`, positional argument `mcp`
- description is under the 100-character registry limit
- README contains `mcp-name: io.github.vjyavatar/signetrail` for later PyPI ownership verification
- `package.json` sets `mcpName` to the same registry name and is private

## What publishing would still need

These steps have not been done:

1. Review this private draft.
2. Create the public GitHub repository `vjyavatar/signetrail`. It does not exist yet.
3. Push the reviewed source to that public repository.
4. Add the repository URL to `server.json` after the public repo exists.
5. Publish the `signetrail` package to PyPI. The registry hosts metadata only. PyPI ownership is checked by the README `mcp-name` line.
6. If npm is chosen later instead of or in addition to PyPI, publish the npm package and keep `package.json` `mcpName` equal to `io.github.vjyavatar/signetrail`.
7. Authenticate with `mcp-publisher login github` as `vjyavatar`.
8. Run `mcp-publisher publish` only after that review.

Do not run those publish steps from this draft.

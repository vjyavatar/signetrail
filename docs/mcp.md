# MCP server

Signetrail can run as a local MCP server over stdio. An MCP client such as Claude Desktop, Cursor, or Claude Code starts the process and talks to it on standard input and output. The server reads local Signetrail state only.

The Python package is the distribution that matches this implementation. `server.json` therefore points at PyPI, with `runtimeHint` `uvx`, stdio transport, and the positional argument `mcp`. That is the Python equivalent of RecallFerry's npm `npx` entry.

`package.json` records `mcpName` as `io.github.vjyavatar/signetrail` in case an npm publish is chosen later. This draft does not publish npm, PyPI, or the MCP registry.

## Start the server

From a checkout:

```bash
python3 -m signetrail --home ./var mcp
```

The Spring AI jar can start the same read-only tools:

```bash
java -jar spring/target/signetrail-spring.jar --home ./var mcp
```

After a future PyPI publish, the intended command is:

```bash
uvx signetrail mcp
```

## Tools

The server exposes read and oversight tools only: `list_registry`, `read_events`, `check_log_integrity`, `view_human_queue`, `translate_message`, `read_delay_audits`, `health_line`, `list_pending_requests`, and `read_decision_log`. Queue items and decisions include the recorded actions, log sequence, and hash.

It does not expose tools that approve permissions, edit the log, release an agent, or change policy.

## Cursor

Until a package is published, point the client at the local checkout:

```json
{
  "mcpServers": {
    "signetrail": {
      "type": "stdio",
      "command": "python3",
      "args": ["-m", "signetrail", "--home", "/absolute/path/to/signetrail/var", "mcp"]
    }
  }
}
```

## Claude Desktop

```json
{
  "mcpServers": {
    "signetrail": {
      "command": "python3",
      "args": ["-m", "signetrail", "--home", "/absolute/path/to/signetrail/var", "mcp"]
    }
  }
}
```

## Claude Code

```bash
claude mcp add --transport stdio signetrail -- python3 -m signetrail --home /absolute/path/to/signetrail/var mcp
```

## Registry manifest

`server.json` is prepared for a future MCP registry publish. It uses:

- schema `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`
- name `io.github.vjyavatar/signetrail`
- PyPI package `signetrail`
- stdio transport
- positional argument `mcp`

The intended public repository, after review, is `https://github.com/vjyavatar/signetrail`. That repository does not exist yet. This draft does not create it.

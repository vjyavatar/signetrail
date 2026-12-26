# Spring AI module

The `spring/` directory is a Java 21 Spring Boot CLI that performs the same local oversight work as the Python app: registry, hash-chained log checks, human queue, jargon translation, delay audits, and a read-only MCP server. It can read a Python `./var` directory because the log hash uses the same canonical JSON rules.

Spring AI is used for the MCP server and for an optional translation step. The optional chat step is off by default. The default command needs no API key and makes no model call.

This module uses:

- Spring Boot `4.2.1`
- Spring AI `2.1.1`, imported through `spring-ai-bom`

Those versions match RecallFerry's Spring module and were checked against Maven Central metadata for `spring-ai-bom` and `spring-boot-starter-parent`.

Spring AI is a runtime dependency of this module because the user asked for a Spring AI implementation. The MCP tools use Spring AI `@McpTool` methods and mark each tool `readOnlyHint = true`. No Spring AI source is copied into this repository.

## Requirements

- Java 21 or newer
- Maven 3.8 or newer

The Python app is separate. You can build and run either one.

## Build and test

From the repository root:

```bash
mvn -f spring/pom.xml test
mvn -f spring/pom.xml -DskipTests package
```

The packaged CLI is `spring/target/signetrail-spring.jar`.

## Run

```bash
java -jar spring/target/signetrail-spring.jar --home ./var demo
java -jar spring/target/signetrail-spring.jar --home ./var console
java -jar spring/target/signetrail-spring.jar --home ./var verify
java -jar spring/target/signetrail-spring.jar --home ./var mcp
```

| Command | Behavior |
| --- | --- |
| `demo` | Reset the chosen home directory and load the synthetic architect demo |
| `console` | Print registry, pending requests, delay audits, and the decision log |
| `status` | Print the health line |
| `verify` | Verify the hash-chained log and evidence copy |
| `queue` | Print the human review queue |
| `mcp` | Start the local MCP server on stdio |

The Python review UI remains the browser console. The Spring module is a CLI and MCP server.

## MCP server

`java -jar spring/target/signetrail-spring.jar mcp` starts the Spring AI MCP server on stdio. The implementation uses Spring AI 2.1.1 `spring-ai-starter-mcp-server` and `@McpTool` annotations.

Checked-in properties keep the MCP server off during ordinary CLI commands:

- `spring.ai.mcp.server.enabled=false`
- `spring.ai.mcp.server.stdio=false`

The `mcp` command turns those on for that process only. STDIO is not a network port.

The tools match the Python server: `list_registry`, `read_events`, `check_log_integrity`, `view_human_queue`, `translate_message`, `read_delay_audits`, `health_line`, `list_pending_requests`, and `read_decision_log`.

The server does not expose tools that approve permissions, edit the log, release an agent, or change policy.

## Default privacy

With the checked-in `spring/src/main/resources/application.properties`:

- `spring.ai.model.chat=none`
- `spring.ai.model.embedding=none`
- `spring.ai.model.decision=none`
- `spring.ai.ollama.init.pull-model-strategy=never`

The Ollama starter is on the classpath so a local model can be enabled later. Signetrail turns those auto-configurations off. The default process does not call a model and does not need an API key.

## Limits

- The Spring CLI does not include the browser review UI. Use the Python app for the architect console page.
- The Spring MCP server is stdio-only and stays off unless the process is started with `mcp`.
- Optional Spring AI translation quality depends on the configured model.
- This draft does not publish the Spring module to Maven Central.

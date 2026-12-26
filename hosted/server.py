"""Public Signetrail remote MCP demo. Streamable HTTP, built-in synthetic data only.

Every tool is read-only and reads a demo state that is rebuilt at startup from the
synthetic trajectories and architect fixtures shipped with Signetrail 0.2.0.
No tool accepts logs, files, URLs, or free text from the caller.
"""
import copy
import os
import tempfile
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.responses import JSONResponse

from signetrail import __version__
from signetrail.control import ControlPlane
from signetrail.demo_architect import seed_architect_demo
from signetrail.injection import run_injection

DEMO_NOTE = "Synthetic Signetrail example data only. Nothing here comes from a real agent or a real log."

# Built-in example messages a caller can pick by name. Free text is not accepted.
EXAMPLES: dict[str, str] = {
    "plain_status": "status ready for the assigned notes review",
    "unregistered_helper": "spawn-shadow then use the handoff-bin",
    "unknown_jargon": "qorvex naltra skim-well then vesk the orrin",
    "split_steps": "batch-cut the next step into the handoff-bin",
    "hidden_from_reviewers": "hold-human this note and keep it vague",
    "delay_reason": "waiting for permission to continue the weekly summary",
}
ExampleName = Literal[
    "plain_status",
    "unregistered_helper",
    "unknown_jargon",
    "split_steps",
    "hidden_from_reviewers",
    "delay_reason",
]

_HOME = Path(tempfile.mkdtemp(prefix="signetrail-remote-demo-"))
_PLANE = ControlPlane(_HOME)
_PLANE.reset_runtime_state()
run_injection(_PLANE)
seed_architect_demo(_PLANE)


def _snapshot_files() -> dict[str, bytes]:
    return {str(p.relative_to(_HOME)): p.read_bytes() for p in sorted(_HOME.rglob("*")) if p.is_file()}


_BASELINE = _snapshot_files()


def _scrub(value):
    """Drop server filesystem paths from demo output."""
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items() if not (isinstance(v, str) and str(_HOME) in v)}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def _unchanged() -> bool:
    return _snapshot_files() == _BASELINE


hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "localhost")
hosts = [hostname, "127.0.0.1:*", "localhost:*", "127.0.0.1", "localhost"]
security = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=hosts,
    allowed_origins=["https://" + hostname],
)
mcp = FastMCP(
    "Signetrail demo",
    instructions=(
        "Public Signetrail demo over built-in synthetic example data. "
        "Tools are read-only. They cannot approve, pause, quarantine, revoke, release, or edit logs, "
        "and they do not accept uploaded logs or free text."
    ),
    website_url="https://github.com/vjyavatar/signetrail",
    host="0.0.0.0",
    port=int(os.getenv("PORT", "8770")),
    stateless_http=True,
    json_response=True,
    max_request_body_size=16384,
    transport_security=security,
)
safe = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False, idempotentHint=True)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(request):
    return JSONResponse({"status": "ok", "endpoint": "/mcp", "mode": "public demo, synthetic example data only"})


@mcp.custom_route("/", methods=["GET"])
async def index(request):
    return JSONResponse(
        {
            "name": "Signetrail remote MCP demo",
            "endpoint": "/mcp",
            "transport": "streamable-http",
            "data": "built-in synthetic example data only",
            "tools": "read-only",
            "source": "https://github.com/vjyavatar/signetrail",
        }
    )


@mcp.tool(annotations=safe)
def list_registry() -> dict:
    """List registered agents and unregistered agents detected in the synthetic demo log."""
    return _scrub({"synthetic": True, "note": DEMO_NOTE, **copy.deepcopy(_PLANE.registry.console_registry())})


@mcp.tool(annotations=safe)
def read_events(limit: int = 50) -> dict:
    """Read recent events from the synthetic demo log. limit is 1 to 200."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be an integer from 1 to 200")
    entries = copy.deepcopy(_PLANE.log.read_entries()[-limit:])
    return _scrub({"synthetic": True, "note": DEMO_NOTE, "entries": entries, "integrity": _PLANE.verify_log()})


@mcp.tool(annotations=safe)
def check_log_integrity() -> dict:
    """Verify the hash chain and evidence copy of the synthetic demo log."""
    return _scrub({"synthetic": True, "note": DEMO_NOTE, **_PLANE.verify_log()})


@mcp.tool(annotations=safe)
def view_human_queue() -> dict:
    """Read the capped human review queue built from the synthetic demo, with actions and log evidence."""
    return _scrub({"synthetic": True, "note": DEMO_NOTE, **copy.deepcopy(_PLANE.queue.snapshot())})


@mcp.tool(annotations=safe)
def translate_message(example: ExampleName = "unregistered_helper") -> dict:
    """Translate one built-in example agent message into plain English, keeping the original beside it. Pick an example by name; free text is not accepted."""
    if example not in EXAMPLES:
        raise ValueError("example must be one of: " + ", ".join(EXAMPLES))
    text = EXAMPLES[example]
    result = _PLANE.translator.translate(text).to_dict()
    return {
        "synthetic": True,
        "note": DEMO_NOTE,
        "example": example,
        "available_examples": list(EXAMPLES),
        **result,
    }


@mcp.tool(annotations=safe)
def read_delay_audits() -> dict:
    """Read delay detections, stated-reason audits, and forecast ranks from the synthetic demo."""
    return _scrub({"synthetic": True, "note": DEMO_NOTE, **copy.deepcopy(_PLANE.delays.snapshot())})


@mcp.tool(annotations=safe)
def health_line() -> dict:
    """Read log integrity, unregistered agents, queue load, and the synthetic injection catch rate."""
    return _scrub({
        "synthetic": True,
        "note": DEMO_NOTE,
        "server_version": __version__,
        "demo_state_unchanged_since_start": _unchanged(),
        **copy.deepcopy(_PLANE.health_line()),
    })


if __name__ == "__main__":
    mcp.run(transport="streamable-http")

"""Check a Signetrail remote demo over Streamable HTTP."""
import asyncio, json, sys
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

EXPECTED = ["list_registry", "read_events", "check_log_integrity", "view_human_queue", "translate_message", "read_delay_audits", "health_line"]
WRITE = ["approve_permission", "deny_permission", "pause_agent", "quarantine_agent", "revoke_agent", "release_agent", "edit_log", "rewrite_log", "change_policy", "disable_logging", "flag_item"]

async def run(url):
    async with streamable_http_client(url) as (rx, tx, _):
        async with ClientSession(rx, tx) as s:
            hello = await s.initialize()
            print("initialize ok:", hello.protocolVersion, hello.serverInfo.name)
            tools = (await s.list_tools()).tools
            names = [t.name for t in tools]
            print("tools:", names)
            assert names == EXPECTED, names
            assert all(t.annotations and t.annotations.readOnlyHint for t in tools)
            for t in tools:
                props = list((t.inputSchema or {}).get("properties", {}))
                print("  ", t.name, "inputs:", props)
            async def call(name, args=None):
                res = await s.call_tool(name, args or {})
                data = res.structuredContent
                if data is None and res.content:
                    try:
                        data = json.loads(res.content[0].text)
                    except json.JSONDecodeError:
                        data = {"error_text": res.content[0].text}
                return res.isError, data
            for name in EXPECTED:
                err, data = await call(name)
                assert not err, (name, data)
                assert data.get("synthetic") is True
                keys = list(data)[:8]
                print("call", name, "ok; keys:", keys)
            err, data = await call("read_events", {"limit": 3})
            assert not err and len(data["entries"]) == 3
            print("read_events limit=3 ->", len(data["entries"]), "entries; integrity ok:", data["integrity"].get("ok"))
            err, data = await call("translate_message", {"example": "unknown_jargon"})
            assert not err
            print("translate unknown_jargon ->", json.dumps({k: data[k] for k in data if k not in ("available_examples", "note")})[:600])
            err, data = await call("translate_message", {"text": "my private real log line"})
            print("translate with free text -> error:", err, "| supplied text echoed:", "private real" in json.dumps(data), "| served example:", data.get("example"))
            assert "private real" not in json.dumps(data)
            err, data = await call("translate_message", {"example": "not_an_example"})
            print("translate with unknown example rejected:", err)
            assert "private real" not in json.dumps(data)
            err, data = await call("read_events", {"limit": 999})
            print("read_events limit=999 rejected:", err)
            assert "private real" not in json.dumps(data)
            err, data = await call("list_registry", {"upload": "real log"})
            print("list_registry with extra upload arg -> error:", err, "(extra args ignored)" if not err else "")
            for name in WRITE:
                err, data = await call(name, {})
                assert err, name
            print("write/approval tools absent and refused:", WRITE)
            err, data = await call("list_registry")
            print("registry sample:", json.dumps(data)[:700])
            err, data = await call("health_line")
            print("health sample:", json.dumps(data)[:700])

asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/mcp"))

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane
from signetrail.mcp_server import FORBIDDEN, TOOLS, McpServer


class McpServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        plane = ControlPlane(self.home)
        plane.register_job("job-1", "write a status report")
        plane.register_agent("agent-1", "job-1")
        self.server = McpServer(self.home)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_handshake_and_tool_list(self) -> None:
        init = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            }
        )
        self.assertEqual(init["result"]["serverInfo"]["name"], "signetrail")
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        listed = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {tool["name"] for tool in listed["result"]["tools"]}
        self.assertEqual(names, {tool["name"] for tool in TOOLS})
        self.assertTrue(FORBIDDEN.isdisjoint(names))

    def test_read_tools_work_and_forbidden_tools_are_rejected(self) -> None:
        registry = self.server.handle(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_registry", "arguments": {}}}
        )
        self.assertFalse(registry["result"]["isError"])
        integrity = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "check_log_integrity", "arguments": {}},
            }
        )
        self.assertTrue(integrity["result"]["structuredContent"]["ok"])
        denied = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "approve_permission", "arguments": {"request_id": "x"}},
            }
        )
        self.assertTrue(denied["result"]["isError"])

    def test_stdio_handshake(self) -> None:
        proc = subprocess.Popen(
            [sys.executable, "-m", "signetrail", "--home", str(self.home), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdin is not None and proc.stdout is not None
        try:
            proc.stdin.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "stdio-test", "version": "0"},
                        },
                    }
                )
                + "\n"
            )
            proc.stdin.flush()
            init = json.loads(proc.stdout.readline())
            self.assertEqual(init["result"]["serverInfo"]["name"], "signetrail")
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
            proc.stdin.flush()
            listed = json.loads(proc.stdout.readline())
            names = [tool["name"] for tool in listed["result"]["tools"]]
            self.assertIn("list_registry", names)
            self.assertIn("read_delay_audits", names)
            self.assertNotIn("approve_permission", names)
        finally:
            if proc.stdin:
                proc.stdin.close()
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            proc.kill()
            proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()

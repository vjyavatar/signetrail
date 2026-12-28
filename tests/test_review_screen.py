"""Review-screen decision checks: verified local architect only."""

import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from signetrail.control import ControlPlane
from signetrail.server import SignetrailHandler


class ReviewScreenDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        plane = ControlPlane(self.home)
        plane.register_job("job-1", "review notes", scope={"allowed_tools": ["read_file"]})
        plane.register_agent("agent-1", "job-1")
        self.plane = plane
        self.token = "test-ui-token-value"

        token = self.token

        class Handler(SignetrailHandler):
            control = plane
            architect_token = token

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        conn.request(method, path, body=data, headers=headers or {})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, raw

    def ui_headers(self, **extra):
        h = {"Content-Type": "application/json", "Origin": self.origin, "X-Signetrail-Token": self.token}
        h.update(extra)
        return h

    def state(self, agent_id="agent-1"):
        return self.plane.registry.get_agent(agent_id)["state"]

    def entries(self):
        return [e.get("event", {}) for e in self.plane.log.read_entries()]

    def interventions(self):
        return [e for e in self.entries() if e.get("event_type") == "intervention" and (e.get("payload") or {}).get("action") != "refused"]

    def refusals(self):
        return [e for e in self.entries() if e.get("event_type") == "intervention" and (e.get("payload") or {}).get("decision_refused")]

    def intervene(self, body, headers, agent="agent-1"):
        return self.request("POST", f"/api/agents/{agent}/intervene", body, headers)

    # --- required regressions ---

    def test_missing_role_is_refused_even_with_token(self):
        code, _ = self.intervene({"action": "pause"}, self.ui_headers())
        self.assertEqual(code, 403)
        self.assertEqual(self.state(), "running")
        self.assertEqual(self.interventions(), [])
        self.assertTrue(self.refusals())

    def test_no_role_and_no_token_text_plain_cross_origin_is_refused(self):
        code, _ = self.intervene(
            {"action": "pause"}, {"Content-Type": "text/plain", "Origin": "http://evil.example"}
        )
        self.assertIn(code, (401, 403, 415))
        self.assertEqual(self.state(), "running")
        roles = [(e.get("payload") or {}).get("role") for e in self.interventions()]
        self.assertNotIn("architect", roles)

    def test_cross_origin_with_token_and_architect_role_is_refused(self):
        code, _ = self.intervene(
            {"action": "pause", "role": "architect"}, self.ui_headers(Origin="http://evil.example")
        )
        self.assertEqual(code, 403)
        self.assertEqual(self.state(), "running")

    def test_cross_origin_text_plain_with_architect_role_is_refused(self):
        code, _ = self.intervene(
            {"action": "pause", "role": "architect"},
            {"Content-Type": "text/plain", "Origin": "http://evil.example", "X-Signetrail-Token": self.token},
        )
        self.assertNotEqual(code, 200)
        self.assertEqual(self.state(), "running")

    def test_declared_architect_without_token_is_refused(self):
        code, _ = self.intervene(
            {"action": "pause", "role": "architect"}, {"Content-Type": "application/json", "Origin": self.origin}
        )
        self.assertEqual(code, 401)
        self.assertEqual(self.state(), "running")

    def test_wrong_token_is_refused(self):
        code, _ = self.intervene(
            {"action": "release", "role": "architect"}, self.ui_headers(**{"X-Signetrail-Token": "wrong"})
        )
        self.assertEqual(code, 401)

    def test_declared_agent_is_still_refused(self):
        code, _ = self.intervene({"action": "pause", "role": "agent"}, self.ui_headers())
        self.assertEqual(code, 403)
        self.assertEqual(self.state(), "running")

    def test_declared_monitor_is_still_refused(self):
        code, _ = self.intervene({"action": "quarantine", "role": "monitor"}, self.ui_headers())
        self.assertEqual(code, 403)
        self.assertEqual(self.state(), "running")

    def test_legitimate_architect_decision_works(self):
        code, raw = self.intervene({"action": "pause", "role": "architect", "actor_id": "architect"}, self.ui_headers())
        self.assertEqual(code, 200, raw)
        self.assertEqual(self.state(), "paused")
        code, raw = self.intervene({"action": "release", "role": "architect", "actor_id": "architect"}, self.ui_headers())
        self.assertEqual(code, 200, raw)
        self.assertEqual(self.state(), "running")
        roles = [(e.get("payload") or {}).get("role") for e in self.interventions()]
        self.assertEqual(roles, ["architect", "architect"])

    def test_localhost_origin_is_accepted(self):
        code, raw = self.intervene(
            {"action": "pause", "role": "architect"},
            {"Content-Type": "application/json", "Origin": f"http://localhost:{self.port}",
             "Host": f"localhost:{self.port}", "X-Signetrail-Token": self.token},
        )
        self.assertEqual(code, 200, raw)

    def test_permission_decision_needs_verified_architect_and_role(self):
        self.plane.request_change(agent_id="agent-1", kind="permission", requested={"permission": "send_email"},
                                  reason="needed", requested_by="agent-1")
        pending = self.plane.requests.pending()
        if not pending:
            self.skipTest("no pending request fixture")
        rid = pending[0]["request_id"]
        code, _ = self.request("POST", f"/api/requests/{rid}/decide", {"approved": True}, self.ui_headers())
        self.assertEqual(code, 403)
        code, _ = self.request(
            "POST", f"/api/requests/{rid}/decide", {"approved": True, "role": "architect"},
            {"Content-Type": "text/plain", "Origin": "http://evil.example"},
        )
        self.assertNotEqual(code, 200)
        self.assertEqual(len(self.plane.requests.pending()), len(pending))
        code, raw = self.request(
            "POST", f"/api/requests/{rid}/decide", {"approved": True, "role": "architect"}, self.ui_headers()
        )
        self.assertEqual(code, 200, raw)

    def test_dns_rebinding_host_is_refused(self):
        code, _ = self.intervene(
            {"action": "pause", "role": "architect"}, self.ui_headers(Host="evil.example")
        )
        self.assertEqual(code, 403)
        self.assertEqual(self.state(), "running")
        code, _ = self.request("GET", "/", headers={"Host": "evil.example"})
        self.assertEqual(code, 403)

    def test_review_page_carries_token_and_script_sends_it(self):
        code, raw = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(f'name="signetrail-ui-token" content="{self.token}"'.encode(), raw)
        code, js = self.request("GET", "/app.js")
        self.assertIn(b"X-Signetrail-Token", js)

    def test_refusal_is_logged_and_log_stays_intact(self):
        self.intervene({"action": "pause"}, {"Content-Type": "text/plain", "Origin": "http://evil.example"})
        refused = self.refusals()
        self.assertEqual(len(refused), 1)
        self.assertEqual((refused[0].get("payload") or {}).get("origin"), "http://evil.example")
        self.assertNotEqual(refused[0].get("actor_id"), "architect")
        self.assertTrue(self.plane.verify_log()["ok"])

    def test_agent_cannot_release_budget_pause_through_ui(self):
        self.plane.register_job("job-b", "t", budget={"steps": 1, "tool_calls": 1, "messages": 1, "spawns": 1})
        self.plane.register_agent("agent-b", "job-b")
        for i in range(3):
            self.plane.ingest("generic", {"event_type": "tool_call", "actor_id": "agent-b", "job_id": "job-b",
                                          "tool": "read_file", "args": {"path": str(i)}})
        self.assertEqual(self.state("agent-b"), "paused")
        code, _ = self.intervene({"action": "release", "role": "agent"}, self.ui_headers(), agent="agent-b")
        self.assertEqual(code, 403)
        code, _ = self.intervene({"action": "release"}, {"Content-Type": "text/plain"}, agent="agent-b")
        self.assertNotEqual(code, 200)
        self.assertEqual(self.state("agent-b"), "paused")
        code, raw = self.intervene({"action": "release", "role": "architect"}, self.ui_headers(), agent="agent-b")
        self.assertEqual(code, 200, raw)
        self.assertEqual(self.state("agent-b"), "running")


if __name__ == "__main__":
    unittest.main()

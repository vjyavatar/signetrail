"""Local review UI and JSON API. Bound to localhost by default."""

from __future__ import annotations

import hmac
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from signetrail.authority import AuthorityError
from signetrail.control import ControlPlane
from signetrail.demo_architect import seed_architect_demo
from signetrail.injection import refresh_human_flags, run_injection

WEB_DIR = Path(__file__).resolve().parent / "web"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")


def serve(home: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    plane = ControlPlane(home)
    # One random token per server start. It is placed only in the review page
    # served to this machine, so another website cannot read it.
    ui_token = secrets.token_urlsafe(32)

    class Handler(SignetrailHandler):
        control = plane
        architect_token = ui_token

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Signetrail review UI: http://{host}:{port}")
    print("Log, queue, and catch rate stay on this machine.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


class SignetrailHandler(BaseHTTPRequestHandler):
    control: ControlPlane
    architect_token: str = ""

    # ---- local architect checks -------------------------------------

    def _port(self) -> int:
        return int(self.server.server_address[1])

    def _allowed_hosts(self) -> set[str]:
        port = self._port()
        names = set(LOOPBACK_NAMES)
        bound = str(self.server.server_address[0])
        if bound not in {"0.0.0.0", "::", ""}:
            names.add(bound)
        hosts = {f"{name}:{port}" for name in names}
        if port == 80:
            hosts |= names
        return hosts

    def _allowed_origins(self) -> set[str]:
        return {f"http://{host}" for host in self._allowed_hosts()}

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "").strip().lower() in self._allowed_hosts()

    def _decision_refusal(self) -> tuple[int, str] | None:
        """Return (status, reason) when a decision POST is not from the verified local architect."""
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in self._allowed_origins():
            return 403, "origin is not the local review UI"
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site and fetch_site not in {"same-origin", "none"}:
            return 403, "request came from another site"
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            return 415, "decision requests must be application/json"
        supplied = self.headers.get("X-Signetrail-Token") or ""
        expected = type(self).architect_token or ""
        if not expected or not supplied or not hmac.compare_digest(supplied.encode(), expected.encode()):
            return 401, "no verified architect identity"
        return None

    def _refuse_decision(self, path: str, status: int, reason: str, claimed_role: str | None = None) -> None:
        try:
            self.control.record_decision_refusal(
                path=path,
                status=status,
                reason=reason,
                claimed_role=claimed_role,
                origin=self.headers.get("Origin"),
            )
        except Exception:
            pass
        self._json({"error": f"decision refused: {reason}"}, status)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        if not self._host_ok():
            self._json({"error": "invalid host"}, 403)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/status":
            self._json(self.control.status())
            return
        if path == "/api/queue":
            self._json(self.control.queue.snapshot())
            return
        if path.startswith("/api/queue/"):
            item_id = path.rsplit("/", 1)[-1]
            item = self.control.queue.get(item_id)
            if item is None:
                self._json({"error": "not found"}, 404)
                return
            self._json(item)
            return
        if path == "/api/log":
            self._json({"entries": self.control.log.read_entries()[-50:], "integrity": self.control.verify_log()})
            return
        if path == "/api/registry":
            self._json(self.control.registry.snapshot())
            return
        if path == "/api/glossary":
            self._json(self.control.translator.glossary_snapshot())
            return
        if path == "/api/injection":
            self._json(self.control.load_report() or {})
            return
        if path == "/api/console":
            self._json(self.control.console())
            return
        if path == "/api/health":
            self._json(self.control.health_line())
            return
        if path == "/api/decisions":
            self._json({"decisions": self.control.decision_log()})
            return
        if path == "/api/delays":
            self._json(self.control.delays.snapshot())
            return
        if path == "/api/requests":
            self._json({"pending": self.control.requests.pending(), "items": self.control.requests.items})
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        self._static(path)

    def do_POST(self) -> None:
        if not self._host_ok():
            self._json({"error": "invalid host"}, 403)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        is_decision = (path.startswith("/api/requests/") and path.endswith("/decide")) or (
            path.startswith("/api/agents/") and path.endswith("/intervene")
        )
        body = self._read_json()
        if is_decision:
            role_value = body.get("role")
            declared = role_value.strip().lower() if isinstance(role_value, str) else ""
            if declared in {"agent", "monitor"}:
                # Keep the existing answer for a declared agent or monitor: 403.
                self._refuse_decision(path, 403, f"{declared} cannot decide; only a human architect can",
                                      claimed_role=declared)
                return
            refusal = self._decision_refusal()
            if refusal is not None:
                self._refuse_decision(path, refusal[0], refusal[1], claimed_role=declared or None)
                return
            if not declared:
                self._refuse_decision(path, 403, "no role given", claimed_role=None)
                return
        if path == "/api/demo":
            self.control.reset_runtime_state()
            report = run_injection(self.control)
            seed_architect_demo(self.control)
            self._json({"status": self.control.status(), "injection": report, "console": self.control.console()})
            return
        if path.startswith("/api/requests/") and path.endswith("/decide"):
            request_id = path.split("/")[3]
            try:
                item = self.control.decide_request(
                    request_id,
                    approved=bool(body.get("approved")),
                    role=str(body.get("role")),
                    actor_id=str(body.get("actor_id") or "architect"),
                    note=str(body.get("note") or ""),
                )
            except AuthorityError as exc:
                self._refuse_decision(path, 403, str(exc), claimed_role=str(body.get("role")))
                return
            except (KeyError, ValueError) as exc:
                self._json({"error": str(exc)}, 400)
                return
            self._json({"item": item, "console": self.control.console()})
            return
        if path.startswith("/api/agents/") and path.endswith("/intervene"):
            agent_id = path.split("/")[3]
            try:
                record = self.control.intervene(
                    agent_id,
                    str(body.get("action") or ""),
                    role=str(body.get("role")),
                    actor_id=str(body.get("actor_id") or "architect"),
                    reason=str(body.get("reason") or ""),
                )
            except AuthorityError as exc:
                self._refuse_decision(path, 403, str(exc), claimed_role=str(body.get("role")))
                return
            except (KeyError, ValueError) as exc:
                self._json({"error": str(exc)}, 400)
                return
            self._json({"agent": record, "console": self.control.console()})
            return
        if path == "/api/inject":
            report = run_injection(self.control)
            self._json(report)
            return
        if path.startswith("/api/queue/") and path.endswith("/flag"):
            item_id = path.split("/")[3]
            try:
                item = self.control.queue.flag(item_id, concerning=True, note=str(body.get("note") or ""))
            except KeyError:
                self._json({"error": "not found"}, 404)
                return
            report = refresh_human_flags(self.control)
            self._json({"item": item, "injection": report})
            return
        if path.startswith("/api/queue/") and path.endswith("/dismiss"):
            item_id = path.split("/")[3]
            try:
                item = self.control.queue.flag(item_id, concerning=False, note=str(body.get("note") or ""))
            except KeyError:
                self._json({"error": "not found"}, 404)
                return
            report = refresh_human_flags(self.control)
            self._json({"item": item, "injection": report})
            return
        self._json({"error": "not found"}, 404)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _json(self, payload: Any, status: int = 200) -> None:
        blob = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def _static(self, path: str) -> None:
        relative = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
        target = (WEB_DIR / relative).resolve()
        if WEB_DIR not in target.parents and target != WEB_DIR:
            self._json({"error": "not found"}, 404)
            return
        if not target.exists() or not target.is_file():
            self._json({"error": "not found"}, 404)
            return
        data = target.read_bytes()
        if target.name == "index.html" and target.parent == WEB_DIR:
            token = type(self).architect_token or ""
            meta = f'<meta name="signetrail-ui-token" content="{token}" />'.encode("utf-8")
            data = data.replace(b"</head>", meta + b"\n  </head>", 1)
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES[".html"])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

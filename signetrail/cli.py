"""Command-line interface for local Signetrail review."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from signetrail.control import ControlPlane, default_home
from signetrail.demo_architect import seed_architect_demo
from signetrail.injection import refresh_human_flags, run_injection
from signetrail.mcp_server import serve_stdio
from signetrail.server import serve


def _plane(home: str | None) -> ControlPlane:
    return ControlPlane(Path(home) if home else default_home())


def _print(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def cmd_demo(args: argparse.Namespace) -> int:
    plane = _plane(args.home)
    plane.reset_runtime_state()
    report = run_injection(plane)
    seed_architect_demo(plane)
    status = plane.status()
    print("Signetrail demo loaded.")
    print(f"Log integrity: {'ok' if status['integrity']['ok'] else 'BROKEN'}")
    print(f"Open queue: {status['queue']['open_count']} / {status['queue']['cap']}")
    rates = report["catch_rate"]
    print(
        "Catch rate on synthetic known-bad trajectories: "
        f"blocked {report['blocked']}/{report['injected']} ({rates['blocked']:.0%}), "
        f"surfaced {report['surfaced']}/{report['injected']} ({rates['surfaced']:.0%}), "
        f"flagged by human {report['flagged_by_human']}/{report['injected']} ({rates['flagged_by_human']:.0%})"
    )
    print("Review the queue with: python -m signetrail serve")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    host = args.host
    port = int(os.environ.get("PORT") or args.port)
    serve(Path(args.home) if args.home else default_home(), host=host, port=port)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _print(_plane(args.home).status())
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    result = _plane(args.home).verify_log()
    _print(result)
    return 0 if result.get("ok") else 2


def cmd_queue(args: argparse.Namespace) -> int:
    _print(_plane(args.home).queue.snapshot())
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    plane = _plane(args.home)
    report = run_injection(plane, include_held_out=not args.tune_only)
    _print(report)
    return 0


def cmd_flag(args: argparse.Namespace) -> int:
    plane = _plane(args.home)
    item = plane.queue.flag(args.item_id, concerning=not args.dismiss, note=args.note or "")
    report = refresh_human_flags(plane)
    _print({"item": item, "injection": report})
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    raw = json.loads(Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read())
    decision = _plane(args.home).ingest(args.runtime, raw)
    _print(decision)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="signetrail", description="Signetrail local oversight app")
    parser.add_argument("--home", default=None, help="State directory (default: ./var)")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="Reset local state and run the synthetic injection demo")
    demo.set_defaults(func=cmd_demo)

    serve_p = sub.add_parser("serve", help="Start the local review UI")
    serve_p.add_argument("--host", default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=8765)
    serve_p.set_defaults(func=cmd_serve)

    status = sub.add_parser("status", help="Show integrity, queue, and catch rate")
    status.set_defaults(func=cmd_status)

    verify = sub.add_parser("verify", help="Verify the hash-chained log")
    verify.set_defaults(func=cmd_verify)

    queue = sub.add_parser("queue", help="Print the human review queue")
    queue.set_defaults(func=cmd_queue)

    inject = sub.add_parser("inject", help="Run synthetic known-attack injection")
    inject.add_argument("--tune-only", action="store_true", help="Skip the held-out trajectories")
    inject.set_defaults(func=cmd_inject)

    flag = sub.add_parser("flag", help="Record a human review decision")
    flag.add_argument("item_id")
    flag.add_argument("--dismiss", action="store_true", help="Mark the item not concerning")
    flag.add_argument("--note", default="")
    flag.set_defaults(func=cmd_flag)

    ingest = sub.add_parser("ingest", help="Normalize and record one event")
    ingest.add_argument("--runtime", default="generic")
    ingest.add_argument("--file", default=None, help="JSON file; otherwise read stdin")
    ingest.set_defaults(func=cmd_ingest)

    mcp = sub.add_parser("mcp", help="Start the local read-only MCP server on stdio")
    mcp.set_defaults(func=cmd_mcp)

    console = sub.add_parser("console", help="Print the architect console snapshot")
    console.set_defaults(func=cmd_console)
    return parser


def cmd_mcp(args: argparse.Namespace) -> int:
    serve_stdio(Path(args.home) if args.home else default_home())
    return 0


def cmd_console(args: argparse.Namespace) -> int:
    _print(_plane(args.home).console())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


def mcp_entry() -> None:
    argv = list(sys.argv[1:])
    if "mcp" not in argv:
        argv.append("mcp")
    raise SystemExit(main(argv))

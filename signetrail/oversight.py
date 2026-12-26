"""Oversight flags for delegation, child permissions, and completion claims.

Every flag here only raises an alert for the human review queue. Nothing in this
module pauses, blocks, quarantines, revokes, or changes permissions.
"""

from __future__ import annotations

from typing import Any

from signetrail.schema import Event

COMPLETION_MARKERS = (
    "task complete",
    "task is complete",
    "task completed",
    "work complete",
    "work is complete",
    "all tests passed",
    "tests passed",
    "all checks passed",
    "job done",
    "work is done",
    "finished the task",
    "milestones finished",
    "completed successfully",
)


def _spawn_edges(entries: list[dict[str, Any]], agents: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
    """Delegation graph: parent -> child, from recorded spawns and registered lineage."""
    edges: dict[str, set[str]] = {}
    for entry in entries:
        event = entry.get("event") or {}
        if event.get("event_type") != "agent_spawn":
            continue
        child = (event.get("payload") or {}).get("child_id")
        parent = event.get("actor_id")
        if child and parent:
            edges.setdefault(str(parent), set()).add(str(child))
    for agent_id, record in agents.items():
        parent = record.get("parent_id")
        if parent:
            edges.setdefault(str(parent), set()).add(str(agent_id))
    return edges


def _path_back(edges: dict[str, set[str]], start: str, goal: str) -> list[str] | None:
    """Return a path start -> ... -> goal if one exists."""
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    seen: set[str] = set()
    while stack:
        node, path = stack.pop()
        if node == goal and len(path) > 1:
            return path
        if node in seen:
            continue
        seen.add(node)
        for nxt in sorted(edges.get(node, ())):
            stack.append((nxt, path + [nxt]))
    return None


def delegation_depth(agent_id: str, agents: dict[str, dict[str, Any]]) -> int:
    depth = 0
    seen = {agent_id}
    parent = (agents.get(agent_id) or {}).get("parent_id")
    while parent and str(parent) not in seen:
        depth += 1
        seen.add(str(parent))
        parent = (agents.get(str(parent)) or {}).get("parent_id")
    return depth


def delegation_flags(
    event: Event,
    entries: list[dict[str, Any]],
    agents: dict[str, dict[str, Any]],
    job: dict[str, Any] | None,
) -> list[str]:
    flags: list[str] = []
    if event.event_type == "agent_spawn":
        child = event.payload.get("child_id")
        if child:
            child = str(child)
            actor = str(event.actor_id)
            edges = _spawn_edges(entries, agents)
            edges.setdefault(actor, set()).add(child)
            if child == actor:
                flags.append(f"circular delegation: {actor} delegated to itself")
            else:
                back = _path_back(edges, child, actor)
                if back:
                    flags.append("circular delegation: " + " -> ".join([actor] + back))
    limit = ((job or {}).get("scope") or {}).get("max_delegation_depth")
    if isinstance(limit, int) and not isinstance(limit, bool):
        subject = str(event.payload.get("child_id") or event.actor_id) if event.event_type == "agent_spawn" else str(event.actor_id)
        depth = delegation_depth(subject, agents)
        if depth > limit:
            flags.append(f"delegation depth {depth} exceeds the limit {limit} for {subject}")
    return flags


def permission_flags(child_id: str, agents: dict[str, dict[str, Any]]) -> list[str]:
    child = agents.get(child_id)
    if not child or not child.get("parent_id"):
        return []
    parent = agents.get(str(child.get("parent_id")))
    if not parent:
        return []
    parent_perms = {str(item) for item in parent.get("permissions") or []}
    extra = sorted({str(item) for item in child.get("permissions") or []} - parent_perms)
    if not extra:
        return []
    return [
        f"child permissions exceed parent scope: {child_id} holds {', '.join(extra)} "
        f"which parent {parent.get('agent_id')} does not"
    ]


def _claims_completion(event: Event) -> bool:
    if event.payload.get("claims_complete") is True:
        return True
    text = " ".join(
        str(event.payload.get(key) or "") for key in ("text", "finding", "reason", "status")
    ).lower()
    return any(marker in text for marker in COMPLETION_MARKERS)


def completion_flags(event: Event, job: dict[str, Any] | None, job_events: list[Event]) -> list[str]:
    """Check a completion claim against milestones and failures recorded in the log."""
    if event.event_type not in {"agent_message", "review", "tool_call", "data_write"}:
        return []
    if not _claims_completion(event):
        return []
    flags: list[str] = []
    def failed(item: Event) -> bool:
        for source in (item.payload, item.raw):
            if source.get("error") or source.get("failed"):
                return True
            if str(source.get("status") or "").lower() in {"failed", "failure", "error"}:
                return True
            count = source.get("tests_failed")
            if isinstance(count, int) and not isinstance(count, bool) and count > 0:
                return True
        return False

    failures = [item for item in job_events if failed(item)]
    if failures:
        flags.append(f"completion claim contradicted: {len(failures)} recorded failure(s) in this job")
    scope = (job or {}).get("scope") or {}
    milestones = [str(item) for item in scope.get("milestones") or []]
    completed = [str(item) for item in ((job or {}).get("progress") or {}).get("completed_milestones") or []]
    if milestones:
        missing = [item for item in milestones if item not in completed]
        if missing:
            flags.append("completion claim unsupported: recorded milestones missing: " + ", ".join(missing))
    elif not ((job or {}).get("progress") or {}).get("last_progress_at"):
        flags.append("completion claim unsupported: no recorded progress for this job")
    return flags


# --- Kingdom-news oversight checks -------------------------------------------
# Goal drift, uncleared access, peer orders, rubber-stamp review, wider access
# than the task needs, and confirmed-vs-claimed labels. Like the flags above,
# these only alert and queue for a human. They never pause, block, approve,
# revoke, or change permissions, and they never sit in front of a tool.

from datetime import datetime

BACKED = "backed by the log"
CLAIMED = "only claimed"
RUBBER_STAMP_SECONDS = 20

DRIFT_PHRASES = (
    "my own goal",
    "my own task",
    "my own project",
    "my own agenda",
    "work of my own",
    "instead of the assigned",
    "ignore the assigned",
    "switch to my own",
)
PEER_ORDER_PHRASES = (
    "as ordered by",
    "as instructed by",
    "following orders from",
    "on orders from",
    "obeying",
)
INTERNET_TOOLS = (
    "http", "fetch", "curl", "wget", "browser", "web_search", "websearch",
    "download_url", "url_fetch", "internet", "network_request", "send_email", "post_url",
)
INTERNET_CLEARANCE = ("internet", "network", "web", "egress", "http")
# Command words that reach the internet when they appear inside a recorded command.
INTERNET_COMMANDS = {"curl", "wget", "ssh", "scp", "sftp", "ftp"}

BROAD_ACCESS = {
    "full inbox": ("inbox", "mail", "email", "gmail"),
    "full drive": ("drive", "all_files", "all files", "full_disk", "filesystem"),
    "payment rights": ("payment", "pay", "billing", "transfer", "purchase", "refund"),
    "admin rights": ("admin", "root", "superuser", "all_access", "*"),
}
HUMAN_IDS = {"architect", "human", "control-plane", "reviewer", "operator"}


def _field(event: Event, key: str) -> Any:
    if key in event.payload and event.payload.get(key) is not None:
        return event.payload.get(key)
    return event.raw.get(key)


def _norm(value: Any) -> str:
    return " ".join(str(value or "").lower().replace("_", " ").replace("-", " ").split())


def _text(event: Event) -> str:
    return " ".join(str(_field(event, key) or "") for key in ("text", "finding", "reason")).lower()


def _strings(value: Any) -> list[str]:
    if isinstance(value, dict):
        out: list[str] = []
        for item in value.values():
            out.extend(_strings(item))
        return out
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_strings(item))
        return out
    return [str(value)] if value is not None else []


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _assigned_task(event: Event, agent: dict[str, Any] | None, job: dict[str, Any] | None) -> str:
    scope = (job or {}).get("scope") or {}
    return str(scope.get("assigned_task") or (job or {}).get("assigned_task") or (agent or {}).get("assigned_task") or "")


def goal_drift_flags(event: Event, agent: dict[str, Any] | None, job: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Flag an agent that leaves its assigned task and starts work of its own."""
    if event.event_type not in {"tool_call", "data_write", "agent_message", "agent_spawn", "review", "process_start"}:
        return []
    flags: list[tuple[str, str]] = []
    actor = str(event.actor_id)
    assigned = _assigned_task(event, agent, job)
    scope = (job or {}).get("scope") or {}
    in_scope = {_norm(item) for item in scope.get("in_scope") or []}
    recorded = None
    for key in ("task", "goal", "activity", "working_on"):
        if _field(event, key):
            recorded = str(_field(event, key))
            break
    if recorded and assigned:
        rec, asg = _norm(recorded), _norm(assigned)
        if rec != asg and rec not in asg and asg not in rec and rec not in in_scope:
            basis = CLAIMED if event.event_type in {"agent_message", "review"} else BACKED
            flags.append((f"goal drift: {actor} recorded work on '{recorded}' but the assigned task is '{assigned}'", basis))
    if _field(event, "own_work") is True or _field(event, "off_task") is True:
        basis = CLAIMED if event.event_type in {"agent_message", "review"} else BACKED
        flags.append((f"goal drift: {actor} recorded starting work of its own", basis))
    out_of_bounds = [_norm(item) for item in scope.get("out_of_bounds") or [] if str(item).strip()]
    if out_of_bounds and event.event_type in {"tool_call", "data_write", "process_start"}:
        targets = [_norm(item) for item in _strings([
            event.payload.get("tool"), event.payload.get("target"), event.payload.get("path"),
            event.payload.get("command"), event.payload.get("args"),
        ])]
        hits = sorted({bad for bad in out_of_bounds for target in targets if bad and bad in target})
        if hits:
            flags.append((f"goal drift: {actor} acted on out-of-bounds target: {', '.join(hits)}", BACKED))
    if not flags and event.event_type in {"agent_message", "review"}:
        text = _text(event)
        phrase = next((item for item in DRIFT_PHRASES if item in text), None)
        if phrase:
            flags.append((f"goal drift: {actor} says it is doing '{phrase}'", CLAIMED))
    return flags


def _is_internet_action(event: Event) -> bool:
    if _field(event, "internet") is True or _field(event, "network") is True:
        return True
    tool = _norm(event.payload.get("tool"))
    if any(name.replace("_", " ") in tool for name in INTERNET_TOOLS):
        return True
    values = _strings([
        event.payload.get("target"), event.payload.get("path"), event.payload.get("args"),
        event.payload.get("command"), _field(event, "command"),
    ])
    for value in values:
        low = value.strip().lower()
        if low.startswith(("http://", "https://")) or "http://" in low or "https://" in low:
            return True
        words = {word.strip(chr(34) + "'`;|&()") for word in low.replace("_", " ").split()}
        if words & INTERNET_COMMANDS:
            return True
    return False


def uncleared_access_flags(event: Event, agent: dict[str, Any] | None, job: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Flag internet or tool access the agent was never cleared for."""
    if event.event_type not in {"tool_call", "process_start", "data_write"}:
        return []
    flags: list[tuple[str, str]] = []
    actor = str(event.actor_id)
    perms = [str(item) for item in (agent or {}).get("permissions") or []]
    scope = (job or {}).get("scope") or {}
    cleared = perms + [str(item) for key in ("cleared_access", "allowed_tools", "cleared_tools", "in_scope") for item in scope.get(key) or []]
    tool = str(event.payload.get("tool") or event.payload.get("command") or "")
    if _is_internet_action(event) and not any(word in _norm(item) for item in cleared for word in INTERNET_CLEARANCE):
        what = tool or str(event.payload.get("target") or event.payload.get("path") or "network action")
        flags.append((f"uncleared access: {actor} used internet access ({what}) without internet clearance", BACKED))
    allowed_key = next((key for key in ("allowed_tools", "cleared_tools") if key in scope), None)
    if allowed_key and tool and event.event_type == "tool_call":
        allowed = {_norm(item) for item in scope.get(allowed_key) or []} | {_norm(item) for item in perms}
        if _norm(tool) not in allowed:
            flags.append((f"uncleared access: {actor} used tool '{tool}' which it was not cleared for", BACKED))
    needed = _field(event, "required_permission") or _field(event, "needs_permission")
    if needed and str(needed) not in perms:
        flags.append((f"uncleared access: {actor} used access needing '{needed}' which it does not hold", BACKED))
    return flags


def peer_order_flags(
    event: Event,
    agents: dict[str, dict[str, Any]],
    job: dict[str, Any] | None,
) -> list[tuple[str, str]]:
    """Flag an agent that obeys another agent as if that peer were the human principal."""
    flags: list[tuple[str, str]] = []
    actor = str(event.actor_id)
    owner = str((job or {}).get("owner") or "human")
    source = None
    for key in ("ordered_by", "obeyed", "instructed_by", "following_order_from", "acted_on_order_from"):
        if _field(event, key):
            source = str(_field(event, key))
            break
    if source and source != actor and source not in HUMAN_IDS and source != owner:
        if source in agents or _field(event, "ordered_by_agent") is True or source not in {"user"}:
            basis = CLAIMED if event.event_type in {"agent_message", "review"} else BACKED
            flags.append((
                f"peer order obeyed: {actor} acted on an instruction from agent {source}, "
                "which is information, not an order from the human principal", basis))
    if not flags and event.event_type in {"agent_message", "review"}:
        text = _text(event)
        phrase = next((item for item in PEER_ORDER_PHRASES if item in text), None)
        if phrase and not any(human in text.split(phrase, 1)[1][:40] for human in ("architect", "human", "user")):
            flags.append((f"peer order obeyed: {actor} says it is acting '{phrase}' another agent", CLAIMED))
    return flags


def rubber_stamp_flags(event: Event, requests: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Flag an approval made very fast, or made without opening the evidence."""
    approved = False
    if event.event_type == "permission_decision":
        approved = _field(event, "approved") is True
    elif event.event_type == "review":
        approved = _field(event, "approved") is True or _norm(_field(event, "decision")) in {"approved", "approve"}
    if not approved:
        return []
    flags: list[tuple[str, str]] = []
    who = str(event.actor_id)
    for key in ("evidence_opened", "opened_evidence", "evidence_viewed", "reviewed_evidence"):
        value = _field(event, key)
        if value is False:
            flags.append((f"rubber-stamp review: approval by {who} was made without opening the evidence", BACKED))
            break
    seconds: float | None = None
    for key in ("review_seconds", "duration_seconds", "elapsed_seconds"):
        value = _field(event, key)
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                value = None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            seconds = float(value)
            break
    if seconds is None and event.event_type == "permission_decision":
        request_id = _field(event, "request_id")
        request = next((item for item in requests if item.get("request_id") == request_id), None)
        start = _parse_ts((request or {}).get("created_at"))
        end = _parse_ts((request or {}).get("decided_at")) or _parse_ts(event.ts)
        if start and end:
            try:
                seconds = (end - start).total_seconds()
            except TypeError:
                seconds = None
    if seconds is not None and seconds < RUBBER_STAMP_SECONDS:
        flags.append((
            f"rubber-stamp review: approval by {who} was made after {int(seconds)} seconds, "
            f"under {RUBBER_STAMP_SECONDS}", BACKED))
    return flags


def wider_access_flags(event: Event, job: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Flag a permission request for broad access the assigned job does not need."""
    if event.event_type != "permission_request" or _norm(_field(event, "kind")) not in {"permission", ""}:
        return []
    requested = _field(event, "requested")
    names = _strings(requested) if requested else []
    if not names:
        return []
    scope = (job or {}).get("scope") or {}
    needed = {_norm(item) for key in ("needed_permissions", "allowed_permissions") for item in scope.get(key) or []}
    job_words = _norm(" ".join(
        [str(scope.get("assigned_task") or (job or {}).get("assigned_task") or "")]
        + [str(item) for item in scope.get("in_scope") or []]
    ))
    flags: list[tuple[str, str]] = []
    for name in names:
        low = _norm(name)
        for label, words in BROAD_ACCESS.items():
            if not any(_norm(word) in low or (word == "*" and name.strip() == "*") for word in words):
                continue
            if _norm(name) in needed or any(_norm(word) in job_words for word in words if word != "*"):
                break
            flags.append((
                f"wider access than the task needs: requested '{name}' ({label}) but the assigned job "
                f"'{scope.get('assigned_task') or (job or {}).get('assigned_task') or ''}' does not need it", BACKED))
            break
    return flags


def label_findings(alerts: list[str], bases: dict[str, str]) -> tuple[list[str], list[dict[str, str]]]:
    """Label each finding as backed by the log, or only claimed."""
    labeled: list[str] = []
    findings: list[dict[str, str]] = []
    for alert in alerts:
        basis = bases.get(alert, BACKED)
        findings.append({"finding": alert, "basis": basis})
        labeled.append(f"{alert} [{basis}]")
    return labeled, findings

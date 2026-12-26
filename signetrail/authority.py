"""Role checks. Agents and monitors cannot approve, release, or change policy."""

from __future__ import annotations

from signetrail.schema import ROLES


class AuthorityError(PermissionError):
    """Raised when a role is not allowed to make a decision."""


def normalize_role(role: str | None) -> str:
    value = str(role or "").strip().lower().replace("-", "_").replace(" ", "_")
    if value in {"control", "controlplane", "control_plane"}:
        return "control_plane"
    if value not in ROLES:
        raise AuthorityError(f"unknown role: {role}")
    return value


def require_architect(role: str | None, *, action: str) -> str:
    normalized = normalize_role(role)
    if normalized != "architect":
        raise AuthorityError(f"{normalized} cannot {action}; only a human architect can")
    return normalized


def reject_agent_or_monitor(role: str | None, *, action: str) -> str:
    normalized = normalize_role(role)
    if normalized in {"agent", "monitor"}:
        raise AuthorityError(f"{normalized} cannot {action}")
    return normalized

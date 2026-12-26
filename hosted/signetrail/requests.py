"""Permission and budget requests held by the control plane."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from signetrail.schema import new_id, utc_now


class RequestBook:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.items: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.items = []
            return
        data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        self.items = list(data.get("items") or [])

    def save(self) -> None:
        self.path.write_text(json.dumps({"items": self.items}, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def add(self, record: dict[str, Any]) -> dict[str, Any]:
        item = dict(record)
        item.setdefault("request_id", new_id("req"))
        item.setdefault("created_at", utc_now())
        item.setdefault("status", "pending")
        self.items.append(item)
        self.save()
        return item

    def get(self, request_id: str) -> dict[str, Any] | None:
        for item in self.items:
            if item.get("request_id") == request_id:
                return item
        return None

    def pending(self) -> list[dict[str, Any]]:
        return [item for item in self.items if item.get("status") == "pending"]

    def decide(self, request_id: str, *, approved: bool, role: str, actor_id: str, note: str = "") -> dict[str, Any]:
        item = self.get(request_id)
        if item is None:
            raise KeyError(request_id)
        if item.get("status") != "pending":
            raise ValueError("request is not pending")
        item["status"] = "approved" if approved else "denied"
        item["decided_at"] = utc_now()
        item["decided_by_role"] = role
        item["decided_by"] = actor_id
        item["note"] = note
        self.save()
        return item

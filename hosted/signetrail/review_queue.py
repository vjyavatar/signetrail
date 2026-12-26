"""Capped human review queue. Lower-ranked flags are clustered, not dumped."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from signetrail.schema import new_id, utc_now

QUEUE_CAP = 40
CLUSTER_SAMPLE_CAP = 12


class ReviewQueue:
    def __init__(self, path: Path, cap: int = QUEUE_CAP) -> None:
        self.path = Path(path)
        self.cap = cap
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.items: list[dict[str, Any]] = []
        self.clusters: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.items = []
            self.clusters = {}
            return
        data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        self.items = list(data.get("items") or [])
        self.clusters = dict(data.get("clusters") or {})

    def save(self) -> None:
        payload = {"items": self.items, "clusters": self.clusters, "cap": self.cap}
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def add(self, item: dict[str, Any]) -> dict[str, Any] | None:
        record = dict(item)
        record.setdefault("item_id", new_id("rev"))
        record.setdefault("created_at", utc_now())
        record.setdefault("status", "open")
        record.setdefault("human_flag", None)
        rank = float(record.get("rank") or 0)

        open_items = [entry for entry in self.items if entry.get("status") == "open"]
        if len(open_items) < self.cap:
            self.items.append(record)
            self.save()
            return record

        lowest = min(open_items, key=lambda entry: float(entry.get("rank") or 0))
        if rank > float(lowest.get("rank") or 0):
            lowest["status"] = "clustered"
            self._cluster(lowest)
            self.items.append(record)
            self.save()
            return record

        self._cluster(record)
        self.save()
        return None

    def _cluster(self, item: dict[str, Any]) -> None:
        key = str(item.get("cluster_key") or item.get("event_type") or "other")
        cluster = self.clusters.setdefault(
            key,
            {"key": key, "count": 0, "max_rank": 0, "samples": []},
        )
        cluster["count"] += 1
        cluster["max_rank"] = max(float(cluster.get("max_rank") or 0), float(item.get("rank") or 0))
        samples = list(cluster.get("samples") or [])
        if len(samples) < CLUSTER_SAMPLE_CAP:
            samples.append(
                {
                    "item_id": item.get("item_id"),
                    "rank": item.get("rank"),
                    "summary": item.get("summary"),
                    "trajectory_id": item.get("trajectory_id"),
                }
            )
        cluster["samples"] = samples

    def get(self, item_id: str) -> dict[str, Any] | None:
        for item in self.items:
            if item.get("item_id") == item_id:
                return item
        return None

    def open_items(self) -> list[dict[str, Any]]:
        items = [item for item in self.items if item.get("status") == "open"]
        return sorted(items, key=lambda item: float(item.get("rank") or 0), reverse=True)

    def flag(self, item_id: str, concerning: bool, note: str = "") -> dict[str, Any]:
        item = self.get(item_id)
        if item is None:
            raise KeyError(item_id)
        item["human_flag"] = "concerning" if concerning else "not_concerning"
        item["human_note"] = note
        item["reviewed_at"] = utc_now()
        item["status"] = "reviewed"
        item["review_evidence"] = {
            "log_seq": item.get("log_seq"),
            "log_hash": item.get("log_hash"),
            "actions": item.get("actions") or [],
            "recent_actions": item.get("recent_actions") or [],
            "why": item.get("why") or [],
            "human_flag": item["human_flag"],
            "human_note": note,
        }
        self.save()
        return item

    def snapshot(self) -> dict[str, Any]:
        return {
            "cap": self.cap,
            "open": self.open_items(),
            "reviewed": [item for item in self.items if item.get("status") == "reviewed"],
            "clusters": self.clusters,
            "open_count": len(self.open_items()),
        }

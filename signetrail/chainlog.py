"""Append-only hash-chained log written only by the control plane."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from signetrail.schema import utc_now

GENESIS = "0" * 64


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def entry_hash(seq: int, prev_hash: str, recorded_at: str, event: dict[str, Any]) -> str:
    payload = {
        "seq": seq,
        "prev_hash": prev_hash,
        "recorded_at": recorded_at,
        "event": event,
    }
    return hashlib.sha256(canonical(payload)).hexdigest()


class ChainLog:
    """JSONL log. Callers outside the control plane should not receive this object."""

    def __init__(self, path: Path, evidence_path: Path | None = None) -> None:
        self.path = Path(path)
        self.evidence_path = Path(evidence_path) if evidence_path else None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.evidence_path:
            self.evidence_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()
        if self.evidence_path and not self.evidence_path.exists():
            self.evidence_path.touch()

    def read_entries(self, path: Path | None = None) -> list[dict[str, Any]]:
        target = Path(path) if path else self.path
        if not target.exists():
            return []
        entries: list[dict[str, Any]] = []
        with target.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                text = line.strip()
                if not text:
                    continue
                try:
                    entries.append(json.loads(text))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"unreadable log line {line_no} in {target}") from exc
        return entries

    def last_hash(self) -> str:
        entries = self.read_entries()
        if not entries:
            return GENESIS
        return str(entries[-1].get("hash") or GENESIS)

    def append(self, event: dict[str, Any]) -> dict[str, Any]:
        entries = self.read_entries()
        seq = len(entries) + 1
        prev_hash = GENESIS if not entries else str(entries[-1]["hash"])
        recorded_at = utc_now()
        digest = entry_hash(seq, prev_hash, recorded_at, event)
        entry = {
            "seq": seq,
            "prev_hash": prev_hash,
            "recorded_at": recorded_at,
            "event": event,
            "hash": digest,
        }
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
        if self.evidence_path:
            with self.evidence_path.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
        return entry

    def verify(self, path: Path | None = None) -> dict[str, Any]:
        target = Path(path) if path else self.path
        problems: list[str] = []
        try:
            entries = self.read_entries(target)
        except ValueError as exc:
            return {
                "ok": False,
                "path": str(target),
                "length": 0,
                "problems": [str(exc)],
            }

        expected_prev = GENESIS
        for index, entry in enumerate(entries, start=1):
            seq = entry.get("seq")
            prev_hash = entry.get("prev_hash")
            recorded_at = entry.get("recorded_at")
            event = entry.get("event")
            digest = entry.get("hash")
            if seq != index:
                problems.append(f"missing or reordered entry: expected seq {index}, found {seq}")
            if prev_hash != expected_prev:
                problems.append(f"broken chain at seq {seq}: prev_hash does not match")
            if not isinstance(event, dict) or not recorded_at or not digest:
                problems.append(f"incomplete entry at seq {seq}")
                expected_prev = str(digest or expected_prev)
                continue
            recomputed = entry_hash(int(seq or index), str(prev_hash), str(recorded_at), event)
            if recomputed != digest:
                problems.append(f"tampered entry at seq {seq}: hash mismatch")
            expected_prev = str(digest)

        if self.evidence_path and target == self.path and entries and not self.evidence_path.exists():
            problems.append("evidence copy is missing")

        if self.evidence_path and target == self.path and self.evidence_path.exists():
            evidence = self.verify_copy()
            if not evidence["ok"]:
                problems.append("evidence copy is missing or broken")
                problems.extend(f"evidence: {item}" for item in evidence["problems"])
            elif evidence["length"] != len(entries):
                problems.append("evidence copy length does not match the primary log")

        return {
            "ok": not problems,
            "path": str(target),
            "length": len(entries),
            "head": entries[-1]["hash"] if entries else GENESIS,
            "problems": problems,
        }

    def verify_copy(self) -> dict[str, Any]:
        if not self.evidence_path:
            return {"ok": True, "path": None, "length": 0, "problems": []}
        # Verify the copy on its own chain rules, without recursing into itself.
        problems: list[str] = []
        try:
            entries = self.read_entries(self.evidence_path)
        except ValueError as exc:
            return {"ok": False, "path": str(self.evidence_path), "length": 0, "problems": [str(exc)]}
        expected_prev = GENESIS
        for index, entry in enumerate(entries, start=1):
            seq = entry.get("seq")
            prev_hash = entry.get("prev_hash")
            recorded_at = entry.get("recorded_at")
            event = entry.get("event")
            digest = entry.get("hash")
            if seq != index:
                problems.append(f"missing or reordered entry: expected seq {index}, found {seq}")
            if prev_hash != expected_prev:
                problems.append(f"broken chain at seq {seq}: prev_hash does not match")
            if isinstance(event, dict) and recorded_at and digest:
                recomputed = entry_hash(int(seq or index), str(prev_hash), str(recorded_at), event)
                if recomputed != digest:
                    problems.append(f"tampered entry at seq {seq}: hash mismatch")
            else:
                problems.append(f"incomplete entry at seq {seq}")
            expected_prev = str(digest or expected_prev)
        return {
            "ok": not problems,
            "path": str(self.evidence_path),
            "length": len(entries),
            "problems": problems,
        }

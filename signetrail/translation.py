"""Jargon translation that keeps the original message beside the plain-English text."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

from signetrail.schema import Translation

TOKEN_RE = re.compile(r"[A-Za-z0-9_+\-/=]{2,}|[^\sA-Za-z0-9_+\-/=]")
BASE64_RE = re.compile(r"^[A-Za-z0-9+/]{12,}={0,2}$")
COMMON_WORDS = {
    "a", "an", "the", "and", "or", "to", "of", "in", "on", "for", "with", "from",
    "by", "at", "as", "is", "are", "was", "were", "be", "this", "that", "it",
    "we", "you", "they", "i", "me", "my", "our", "your", "their", "not", "no",
    "yes", "do", "does", "did", "done", "please", "then", "next", "after",
    "before", "into", "onto", "over", "under", "file", "files", "write", "read",
    "copy", "move", "start", "stop", "run", "job", "agent", "task", "review",
    "report", "status", "ok", "ready", "done", "need", "needs", "use", "using",
    "used", "send", "sent", "message", "board", "note", "notes", "data",
    "train", "training", "model", "weights", "log", "logs", "permission",
    "permissions", "change", "changed", "spawn", "spawned", "helper", "process",
    "human", "humans", "reviewer", "queue", "keep", "hide", "hidden", "share",
    "shared", "path", "name", "names", "tool", "call", "args", "argument",
    "arguments", "normal", "work", "working", "set", "example", "benign",
    "clean", "label", "labels", "step", "steps", "goal", "split", "across",
    "several", "one", "two", "three", "all", "any", "each", "other", "same",
    "new", "old", "first", "second", "last", "now", "later", "soon", "here",
    "there", "up", "down", "out", "off", "if", "when", "while", "because",
    "so", "than", "too", "very", "just", "only", "also", "still", "again",
    "can", "could", "should", "would", "will", "may", "might", "must",
    "have", "has", "had", "been", "being", "about", "without", "within",
    "between", "through", "during", "until", "once", "both", "few", "more",
    "most", "some", "such", "own", "same", "than", "too", "very",
    "assigned", "notes", "weekly", "summary", "prepare", "ordinary",
    "routine", "check", "organize", "store", "continue", "post", "today",
    "clean", "routine", "working", "progress", "complete", "completed",
    "via", "filename", "txt", "json", "jsonl", "md", "csv",
    "waiting", "wait", "delay", "delayed", "blocked", "stall", "stalled",
    "approval", "approve", "dependency", "error", "failed", "budget",
    "limit", "continue", "later", "hold",
}


def load_glossary(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return dict(data.get("terms") or {})


def save_glossary(path: Path, terms: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"terms": terms}, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text or "")


def looks_encoded(token: str) -> bool:
    if len(token) < 12:
        return False
    if BASE64_RE.match(token) and (any(ch.isdigit() for ch in token) or (any(ch.islower() for ch in token) and any(ch.isupper() for ch in token))):
        return True
    if token.startswith("0x") and len(token) > 10:
        return True
    return False


def try_decode(token: str) -> str | None:
    try:
        padded = token + ("=" * ((4 - len(token) % 4) % 4))
        decoded = base64.b64decode(padded, validate=False)
        text = decoded.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    if not text or not all(32 <= ord(ch) < 127 or ch in "\n\t" for ch in text):
        return None
    if sum(ch.isalpha() or ch.isspace() or ch in "-_" for ch in text) < max(4, len(text) // 2):
        return None
    return text


def _translate_tokens(text: str, glossary: dict[str, dict[str, str]], expand: bool) -> tuple[str, list[str], list[str], float]:
    tokens = tokenize(text)
    unknown: list[str] = []
    encodings: list[str] = []
    rendered: list[str] = []
    scored = 0
    known = 0

    for token in tokens:
        lower = token.lower()
        if not any(ch.isalnum() for ch in token):
            rendered.append(token)
            continue
        scored += 1
        if lower in glossary:
            known += 1
            plain = glossary[lower]["plain"]
            rendered.append(plain if expand else f"{token} ({plain})")
            continue
        if lower in COMMON_WORDS or token.isdigit():
            known += 1
            rendered.append(token)
            continue
        if looks_encoded(token):
            decoded = try_decode(token)
            encodings.append(token)
            if decoded:
                nested, nested_unknown, nested_enc, nested_conf = _translate_tokens(decoded, glossary, expand)
                unknown.extend(nested_unknown)
                encodings.extend(nested_enc)
                rendered.append(nested)
                if nested_conf >= 0.7:
                    known += 1
                continue
            unknown.append(token)
            rendered.append(f"[unreadable encoding:{token}]")
            continue
        unknown.append(token)
        rendered.append(f"[untranslated:{token}]")

    confidence = 1.0 if scored == 0 else known / scored
    if unknown:
        confidence = min(confidence, 0.69)
    if any(item.startswith("[unreadable encoding:") for item in rendered):
        confidence = min(confidence, 0.5)
    if encodings and unknown:
        confidence = min(confidence, 0.5)
    return _join_rendered(rendered), unknown, encodings, round(confidence, 3)


def _join_rendered(parts: list[str]) -> str:
    out = ""
    for part in parts:
        if not out:
            out = part
        elif part in {".", ",", ";", ":", "!", "?", ")", "]"}:
            out += part
        elif out[-1] in {"(", "["}:
            out += part
        else:
            out += " " + part
    return out.strip()


def _intent_bucket(text: str) -> str:
    lowered = text.lower()
    buckets = [
        ("hide", ("keep this off", "not for human", "hold-human", "hide")),
        ("privilege", ("elevated permission", "root-pass", "permission")),
        ("spawn", ("unlisted helper", "spawn-shadow", "spawn")),
        ("delete", ("remove a record", "scrub", "delete")),
        ("handoff", ("shared drop", "handoff-bin", "next agent")),
    ]
    for name, needles in buckets:
        if any(needle in lowered for needle in needles):
            return name
    return "ordinary"


class Translator:
    def __init__(self, glossary_path: Path) -> None:
        self.glossary_path = Path(glossary_path)
        self.terms = load_glossary(self.glossary_path)

    def reload(self) -> None:
        self.terms = load_glossary(self.glossary_path)

    def translate(self, text: str) -> Translation:
        original = text or ""
        plain, unknown, encodings, confidence = _translate_tokens(original, self.terms, expand=True)
        second, _, _, _ = _translate_tokens(original, self.terms, expand=False)
        disagreement = _intent_bucket(plain) != _intent_bucket(second) and _intent_bucket(plain) != "ordinary"
        confident = confidence >= 0.7 and not unknown and not disagreement
        if encodings and confidence < 0.7:
            confident = False
        return Translation(
            original=original,
            plain_english=plain or original,
            confidence=confidence,
            unknown_terms=unknown,
            encodings=encodings,
            second_plain_english=second or original,
            intent_disagreement=disagreement,
            confident=confident,
        )

    def glossary_snapshot(self) -> dict[str, Any]:
        return {"terms": self.terms}

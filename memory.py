"""Persistent long-term user memory for J.A.R.V.I.S. OS (zero dependencies, thread-safe JSON)."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from config import DATA_DIR

MEMORY_PATH = DATA_DIR / "memory.json"
_MEM_LOCK = threading.Lock()


def _default_memory() -> dict[str, Any]:
    return {
        "persona": "jarvis",
        "facts": [],
        "updated_at": "",
    }


def load_memory(path: Path = MEMORY_PATH) -> dict[str, Any]:
    with _MEM_LOCK:
        if not path.is_file():
            return _default_memory()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                out = _default_memory()
                out["persona"] = str(raw.get("persona") or "jarvis").lower()
                if isinstance(raw.get("facts"), list):
                    out["facts"] = [f for f in raw["facts"] if isinstance(f, dict) and f.get("text")][:60]
                out["updated_at"] = str(raw.get("updated_at") or "")
                return out
        except (OSError, json.JSONDecodeError):
            pass
        return _default_memory()


def _save_unlocked(mem: dict[str, Any], path: Path = MEMORY_PATH) -> dict[str, Any]:
    mem["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mem, indent=2, ensure_ascii=False), encoding="utf-8")
    return mem


def set_persona(persona: str, path: Path = MEMORY_PATH) -> str:
    p = str(persona or "jarvis").strip().lower()
    if p not in ("jarvis", "ultron", "rose"):
        p = "jarvis"
    with _MEM_LOCK:
        mem = _default_memory()
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    mem.update(loaded)
            except (OSError, json.JSONDecodeError):
                pass
        mem["persona"] = p
        _save_unlocked(mem, path)
    return p


def add_memory_fact(text: str, category: str = "general", path: Path = MEMORY_PATH) -> dict[str, Any]:
    clean = " ".join(str(text or "").split()).strip()[:240]
    if not clean:
        raise ValueError("Prázdný fakt k zapamatování")
    with _MEM_LOCK:
        mem = _default_memory()
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    mem.update(loaded)
            except (OSError, json.JSONDecodeError):
                pass
        facts: list[dict[str, Any]] = list(mem.get("facts") or [])
        # Deduplicate near-identical facts
        low = clean.lower()
        for existing in facts:
            if str(existing.get("text") or "").lower() == low:
                return existing
        item = {
            "id": f"mem_{uuid.uuid4().hex[:6]}",
            "text": clean,
            "category": str(category or "general")[:24],
            "created_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        facts.append(item)
        mem["facts"] = facts[-60:]
        _save_unlocked(mem, path)
        return item


def remove_memory_fact(query_or_id: str, path: Path = MEMORY_PATH) -> int:
    needle = str(query_or_id or "").strip().lower()
    if not needle:
        return 0
    with _MEM_LOCK:
        if not path.is_file():
            return 0
        try:
            mem = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        facts = list(mem.get("facts") or [])
        kept = [
            f for f in facts
            if str(f.get("id") or "").lower() != needle and needle not in str(f.get("text") or "").lower()
        ]
        removed = len(facts) - len(kept)
        if removed:
            mem["facts"] = kept
            _save_unlocked(mem, path)
        return removed


def clear_memory_facts(path: Path = MEMORY_PATH) -> None:
    with _MEM_LOCK:
        mem = _default_memory()
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    mem["persona"] = loaded.get("persona", "jarvis")
            except (OSError, json.JSONDecodeError):
                pass
        mem["facts"] = []
        _save_unlocked(mem, path)


def format_memory_prompt(path: Path = MEMORY_PATH) -> str:
    mem = load_memory(path)
    facts = mem.get("facts") or []
    if not facts:
        return ""
    lines = "\n".join(f"- {f['text']}" for f in facts[-20:])
    return f"\n[Dlouhodobá paměť o uživateli — používej přirozeně v konverzaci:\n{lines}]"

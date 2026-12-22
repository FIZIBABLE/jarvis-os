"""Safety Approval Gate for risky PC actions (monitor HUD + Mobile PWA + Telegram Approve/Reject)."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

_LOCK = threading.Lock()
_PENDING: dict[str, dict[str, Any]] = {}
_HISTORY: list[dict[str, Any]] = []
_LISTENERS: list[Callable[[str, dict[str, Any]], None]] = []


def subscribe(cb: Callable[[str, dict[str, Any]], None]) -> None:
    with _LOCK:
        if cb not in _LISTENERS:
            _LISTENERS.append(cb)


def _broadcast(event: str, payload: dict[str, Any]) -> None:
    with _LOCK:
        cbs = list(_LISTENERS)
    for cb in cbs:
        try:
            cb(event, payload)
        except Exception:
            pass


def create_approval(
    *,
    title: str,
    description: str,
    action_type: str,
    payload: dict[str, Any],
    executor: Callable[[], dict[str, Any]],
    risk: str = "medium",
) -> dict[str, Any]:
    """Queue a risky action that waits for explicit user confirmation on HUD or Phone."""
    aid = f"apr_{uuid.uuid4().hex[:8]}"
    record: dict[str, Any] = {
        "id": aid,
        "title": str(title)[:72],
        "description": str(description)[:360],
        "action_type": str(action_type),
        "risk": risk,
        "payload": payload,
        "status": "pending",
        "created_at": time.strftime("%H:%M:%S"),
        "created_ts": time.time(),
        "result": None,
        "_executor": executor,
    }
    with _LOCK:
        _PENDING[aid] = record
    public = _public(record)
    _broadcast("approval_created", public)
    return public


def _public(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


def list_approvals() -> list[dict[str, Any]]:
    with _LOCK:
        items = [_public(r) for r in _PENDING.values()] + list(_HISTORY[-10:])
    items.sort(key=lambda x: float(x.get("created_ts", 0)), reverse=True)
    return items[:20]


def list_pending_approvals() -> list[dict[str, Any]]:
    with _LOCK:
        return [_public(r) for r in _PENDING.values() if r.get("status") == "pending"]


def decide_approval(approval_id: str, approved: bool, source: str = "ui") -> dict[str, Any]:
    """Approve (and execute!) or Reject a pending risky action."""
    with _LOCK:
        rec = _PENDING.pop(approval_id, None)
    if rec is None:
        return {"ok": False, "error": "Žádost o schválení nebyla nalezena nebo už byla vyřízena."}

    rec["decided_by"] = source
    rec["decided_at"] = time.strftime("%H:%M:%S")
    if not approved:
        rec["status"] = "rejected"
        rec["result"] = {"ok": False, "summary": f"Akce '{rec['title']}' byla zamítnuta."}
        pub = _public(rec)
        with _LOCK:
            _HISTORY.append(pub)
            del _HISTORY[:-25]
        _broadcast("approval_decided", pub)
        return {"ok": True, "approval": pub, "summary": f"Zamítnuto: {rec['title']}"}

    rec["status"] = "approved"
    executor = rec.get("_executor")
    try:
        res = executor() if callable(executor) else {"ok": True, "summary": "Provedeno."}
    except Exception as exc:
        res = {"ok": False, "summary": f"Chyba při provádění: {exc}"}
    rec["result"] = res
    pub = _public(rec)
    with _LOCK:
        _HISTORY.append(pub)
        del _HISTORY[:-25]
    _broadcast("approval_decided", pub)
    return {"ok": bool(res.get("ok", True)), "approval": pub, "result": res, "summary": str(res.get("summary") or "Schváleno a provedeno.")}

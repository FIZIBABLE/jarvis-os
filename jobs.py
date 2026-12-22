"""Background Job & Reminder Manager — runs PC installs/updates/watchers and calls back on completion."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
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


def _public(job: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in job.items() if not k.startswith("_")}


def list_jobs(limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        items = [_public(j) for j in _JOBS.values()]
    items.sort(key=lambda x: float(x.get("created_ts", 0)), reverse=True)
    return items[:limit]


def get_job(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        j = _JOBS.get(job_id)
        return _public(j) if j else None


def cancel_job(job_id: str) -> bool:
    with _LOCK:
        j = _JOBS.get(job_id)
        if not j or j.get("status") not in ("queued", "running"):
            return False
        ev: threading.Event = j["_cancel"]
        ev.set()
        j["status"] = "cancelled"
        j["message"] = "Zrušeno uživatelem."
        j["updated_at"] = time.strftime("%H:%M:%S")
        pub = _public(j)
    _broadcast("job_updated", pub)
    return True


def start_background_job(
    *,
    title: str,
    kind: str,
    worker: Callable[[Callable[[int, str], None], threading.Event], dict[str, Any]],
    notify_on_done: bool = True,
    call_on_done: bool = True,
) -> dict[str, Any]:
    """Launch an async PC task (install, Steam watcher, reminder) with live progress & done callback."""
    jid = f"job_{uuid.uuid4().hex[:8]}"
    cancel_ev = threading.Event()
    job: dict[str, Any] = {
        "id": jid,
        "title": str(title)[:72],
        "kind": str(kind),
        "status": "running",
        "progress": 0,
        "message": "Spouštím…",
        "logs": [],
        "notify_on_done": bool(notify_on_done),
        "call_on_done": bool(call_on_done),
        "created_at": time.strftime("%H:%M:%S"),
        "updated_at": time.strftime("%H:%M:%S"),
        "created_ts": time.time(),
        "summary": "",
        "_cancel": cancel_ev,
    }
    with _LOCK:
        _JOBS[jid] = job
        # Keep memory bounded
        if len(_JOBS) > 40:
            oldest = sorted(_JOBS.values(), key=lambda x: float(x.get("created_ts", 0)))[:-30]
            for old in oldest:
                if old.get("status") not in ("queued", "running"):
                    _JOBS.pop(old["id"], None)

    pub0 = _public(job)
    _broadcast("job_created", pub0)

    def _report(pct: int, msg: str) -> None:
        clean_msg = str(msg or "").strip()[:200]
        with _LOCK:
            if jid not in _JOBS or _JOBS[jid].get("status") == "cancelled":
                return
            _JOBS[jid]["progress"] = max(0, min(100, int(pct)))
            if clean_msg:
                _JOBS[jid]["message"] = clean_msg
                logs = _JOBS[jid]["logs"]
                if not logs or logs[-1] != clean_msg:
                    logs.append(clean_msg)
                    del logs[:-12]
            _JOBS[jid]["updated_at"] = time.strftime("%H:%M:%S")
            pub = _public(_JOBS[jid])
        _broadcast("job_updated", pub)

    def _run() -> None:
        try:
            res = worker(_report, cancel_ev) or {}
            ok = bool(res.get("ok", True))
            summary = str(res.get("summary") or (f"Úkol '{title}' je hotový." if ok else f"Úkol '{title}' selhal."))
            with _LOCK:
                if jid not in _JOBS:
                    return
                if cancel_ev.is_set() or _JOBS[jid].get("status") == "cancelled":
                    return
                _JOBS[jid]["status"] = "done" if ok else "failed"
                _JOBS[jid]["progress"] = 100 if ok else _JOBS[jid]["progress"]
                _JOBS[jid]["message"] = summary
                _JOBS[jid]["summary"] = summary
                _JOBS[jid]["updated_at"] = time.strftime("%H:%M:%S")
                pub = _public(_JOBS[jid])
            _broadcast("job_finished", pub)
        except Exception as exc:
            with _LOCK:
                if jid not in _JOBS:
                    return
                _JOBS[jid]["status"] = "failed"
                _JOBS[jid]["message"] = f"Chyba: {exc}"
                _JOBS[jid]["summary"] = f"Úkol '{title}' selhal: {exc}"
                _JOBS[jid]["updated_at"] = time.strftime("%H:%M:%S")
                pub = _public(_JOBS[jid])
            _broadcast("job_finished", pub)

    threading.Thread(target=_run, daemon=True, name=f"jarvis-{jid}").start()
    return pub0


def build_job_card(job: dict[str, Any]) -> dict[str, Any]:
    """Convert a job dict into a sleek Huw-style monochrome Live Job Progress card."""
    return {
        "id": f"card_{job['id']}",
        "type": "job",
        "title": str(job.get("title") or "ÚKOL NA POZADÍ").upper()[:44],
        "subtitle": f"{job.get('progress', 0)}% · {job.get('status', 'running').upper()}",
        "size": {"w": 390, "h": 210},
        "data": job,
    }

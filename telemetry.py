"""Live NVIDIA GPU (RTX 5090), Ollama VRAM & Windows PC telemetry (zero external deps)."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from typing import Any


def _safe_float(val: str) -> float:
    cleaned = str(val or "").strip()
    if not cleaned or "N/A" in cleaned:
        return 0.0
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _safe_int(val: str) -> int:
    return int(round(_safe_float(val)))


def get_gpu_status() -> dict[str, Any]:
    """Query nvidia-smi for live GPU VRAM, utilization, temperature, power, and clock."""
    if not shutil.which("nvidia-smi"):
        return {
            "available": False,
            "name": "NVIDIA GPU nenalezena",
            "total_mb": 0,
            "used_mb": 0,
            "free_mb": 0,
            "utilization_pct": 0,
            "temperature_c": 0,
            "power_draw_w": 0.0,
            "power_limit_w": 0.0,
            "clock_mhz": 0,
            "status_label": "nvidia-smi nedostupné",
        }
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,power.draw,power.limit,clocks.current.graphics",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3.5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError("empty nvidia-smi")
        parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
        total_mb = _safe_int(parts[1])
        used_mb = _safe_int(parts[2])
        free_mb = _safe_int(parts[3])
        util = _safe_int(parts[4])
        temp = _safe_int(parts[5])
        pwr_draw = round(_safe_float(parts[6]), 1) if len(parts) >= 9 else 0.0
        pwr_lim = round(_safe_float(parts[7]), 1) if len(parts) >= 9 else 0.0
        clk = _safe_int(parts[8]) if len(parts) >= 9 else 0
        label = (
            "Volná pro velké lokální modely"
            if free_mb >= 16000
            else ("Částečně zatížená" if free_mb >= 8000 else "Vysoké vytížení VRAM")
        )
        return {
            "available": True,
            "name": parts[0],
            "total_mb": total_mb,
            "used_mb": used_mb,
            "free_mb": free_mb,
            "utilization_pct": util,
            "temperature_c": temp,
            "power_draw_w": pwr_draw,
            "power_limit_w": pwr_lim,
            "clock_mhz": clk,
            "status_label": label,
        }
    except Exception:
        return {
            "available": False,
            "name": "GPU offline",
            "total_mb": 0,
            "used_mb": 0,
            "free_mb": 0,
            "utilization_pct": 0,
            "temperature_c": 0,
            "power_draw_w": 0.0,
            "power_limit_w": 0.0,
            "clock_mhz": 0,
            "status_label": "Nelze přečíst nvidia-smi",
        }


def _ollama_http(base_url: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 3.0) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def get_ollama_status(cfg: dict[str, Any]) -> dict[str, Any]:
    ocfg = cfg.get("ollama", {})
    if not bool(ocfg.get("enabled", True)):
        return {"online": False, "base_url": "", "models": [], "loaded": []}
    base_url = str(ocfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
    try:
        tags = _ollama_http(base_url, "/api/tags", timeout=2.0)
        models = [str(m.get("name") or "") for m in tags.get("models", []) if m.get("name")]
    except Exception:
        return {"online": False, "base_url": base_url, "models": [], "loaded": []}

    loaded: list[dict[str, Any]] = []
    try:
        ps = _ollama_http(base_url, "/api/ps", timeout=2.0)
        for m in ps.get("models", []):
            name = str(m.get("name") or m.get("model") or "").strip()
            if name:
                loaded.append(
                    {
                        "name": name,
                        "vram_mb": round(int(m.get("size_vram") or 0) / (1024 * 1024)),
                        "size_mb": round(int(m.get("size") or 0) / (1024 * 1024)),
                    }
                )
    except Exception:
        pass
    return {"online": True, "base_url": base_url, "models": models, "loaded": loaded}


def unload_ollama_models(cfg: dict[str, Any], model: str | None = None) -> list[str]:
    status = get_ollama_status(cfg)
    if not status.get("online"):
        return []
    base_url = status["base_url"]
    targets = [model.strip()] if model and model.strip() else [m["name"] for m in status.get("loaded", [])]
    unloaded: list[str] = []
    for target in targets:
        try:
            _ollama_http(base_url, "/api/generate", payload={"model": target, "keep_alive": 0}, timeout=6.0)
            unloaded.append(target)
        except Exception:
            try:
                _ollama_http(base_url, "/api/chat", payload={"model": target, "messages": [], "keep_alive": 0}, timeout=6.0)
                unloaded.append(target)
            except Exception:
                continue
    return unloaded


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_pc_status() -> dict[str, Any]:
    ram = {"total_gb": 0.0, "used_gb": 0.0, "avail_gb": 0.0, "percent": 0}
    try:
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):  # type: ignore[attr-defined]
            tot = round(st.ullTotalPhys / (1024**3), 1)
            av = round(st.ullAvailPhys / (1024**3), 1)
            ram = {"total_gb": tot, "used_gb": round(max(0.0, tot - av), 1), "avail_gb": av, "percent": int(st.dwMemoryLoad)}
    except Exception:
        pass

    uptime_h = 0.0
    try:
        uptime_h = round(ctypes.windll.kernel32.GetTickCount64() / 3_600_000, 1)  # type: ignore[attr-defined]
    except Exception:
        pass

    cpu_pct = 0
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average"],
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip().replace(",", ".")
        if raw:
            cpu_pct = max(0, min(100, int(round(float(raw)))))
    except Exception:
        pass

    disks: list[dict[str, Any]] = []
    for letter in ("C", "D", "E", "F"):
        root = f"{letter}:\\"
        if not os.path.exists(root):
            continue
        try:
            u = shutil.disk_usage(root)
            disks.append(
                {
                    "drive": f"{letter}:",
                    "total_gb": round(u.total / (1024**3), 1),
                    "free_gb": round(u.free / (1024**3), 1),
                    "percent": round((u.used / u.total) * 100) if u.total else 0,
                }
            )
        except OSError:
            continue

    return {
        "cpu_pct": cpu_pct,
        "cpu_threads": os.cpu_count() or 0,
        "ram": ram,
        "disks": disks,
        "uptime_hours": uptime_h,
    }

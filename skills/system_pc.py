"""Skill: Live Windows PC Workstation Telemetry (CPU, RAM, Disks, Uptime)."""

from __future__ import annotations

import time
from typing import Any

from telemetry import get_pc_status

TOOL_LABEL = "PC Telemetrie (CPU/RAM/Disk)"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "show_pc_telemetry",
        "description": "Zobrazí živou kartu zatížení CPU, využití RAM, volného místa na discích a doby běhu počítače.",
        "parameters": {"type": "object", "properties": {}},
    },
}


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    pc = get_pc_status()
    ram = pc["ram"]
    disks = pc["disks"]
    card = {
        "id": "card_pc_telemetry",
        "type": "system",
        "title": "SYS · WORKSTATION",
        "subtitle": f"Uptime {pc['uptime_hours']} h · {pc['cpu_threads']} vláken",
        "accent": "cyan",
        "size": {"w": 360, "h": 265},
        "data": {**pc, "updated_at": time.strftime("%H:%M:%S")},
    }
    disk_str = ", ".join(f"{d['drive']} volno {d['free_gb']} GB" for d in disks[:2])
    summary = f"CPU {pc['cpu_pct']}%, RAM {ram['used_gb']}/{ram['total_gb']} GB ({ram['percent']}%)" + (
        f", {disk_str}" if disk_str else ""
    )
    return {
        "ok": True,
        "card": card,
        "summary": summary,
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }

"""Skill: Minimalist Circular Countdown Timer & Pomodoro Card."""

from __future__ import annotations

import time
import uuid
from typing import Any

TOOL_LABEL = "Časovač · Odpočet"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "start_timer",
        "description": "Spustí minimalistický vizuální odpočet (časovač / pomodoro) na černém plátně s hlasovým upozorněním po vypršení.",
        "parameters": {
            "type": "object",
            "properties": {
                "seconds": {"type": "integer", "description": "Délka odpočtu v sekundách (např. 300 pro 5 minut, 1500 pro 25 min pomodoro)."},
                "label": {"type": "string", "description": "Krátký popisek časovače (např. 'Káva', 'Pomodoro', 'Pauza')."},
            },
            "required": ["seconds"],
        },
    },
}


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        secs = max(5, min(86400, int(float(args.get("seconds", 300)))))
    except (TypeError, ValueError):
        secs = 300
    label = str(args.get("label") or ("Pomodoro" if secs == 1500 else "Časovač")).strip()[:36]

    mins, rem = divmod(secs, 60)
    hrs, mins = divmod(mins, 60)
    if hrs:
        spoken_dur = f"{hrs} hodin" + (f" a {mins} minut" if mins else "")
    elif mins:
        spoken_dur = f"{mins} minut" + (f" a {rem} sekund" if rem else "")
    else:
        spoken_dur = f"{rem} sekund"

    card = {
        "id": f"card_timer_{uuid.uuid4().hex[:6]}",
        "type": "timer",
        "title": label.upper(),
        "subtitle": f"Odpočet · {spoken_dur}",
        "size": {"w": 265, "h": 265},
        "data": {
            "total_seconds": secs,
            "ends_at_ms": int((time.time() + secs) * 1000),
            "label": label,
        },
    }
    spoken_label = "" if label.lower() == "časovač" else f" {label}"
    return {
        "ok": True,
        "card": card,
        "summary": f"Nastavil jsem časovač{spoken_label} na {spoken_dur}.",
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }

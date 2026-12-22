"""Skill: Torvis-inspired Extras — Daily Calorie Tracker & Product/Price Finder."""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any

from config import DATA_DIR
from web_search import search_web

TOOL_LABEL = "Kalorie & Produkty"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "lifestyle_assistant",
        "description": (
            "Počítá a ukládá denní kalorie (přidání jídla nebo zobrazení dnešního přehledu v grafu) "
            "a hledá produkty a ceny v českých obchodech."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["add_meal", "calorie_summary", "find_product"]},
                "item": {"type": "string", "description": "Název jídla nebo produktu."},
                "calories": {"type": "number", "description": "Počet kalorií (kcal) pro add_meal."},
            },
            "required": ["mode"],
        },
    },
}

_CAL_PATH = DATA_DIR / "calories.json"
_LOCK = threading.Lock()


def _load_cals() -> dict[str, list[dict[str, Any]]]:
    with _LOCK:
        if not _CAL_PATH.is_file():
            return {}
        try:
            data = json.loads(_CAL_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}


def _save_cals(data: dict[str, list[dict[str, Any]]]) -> None:
    with _LOCK:
        _CAL_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CAL_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    mode = str(args.get("mode") or "calorie_summary").strip().lower()
    item = str(args.get("item") or "").strip()
    today = time.strftime("%Y-%m-%d")

    if mode in ("add_meal", "calorie_summary"):
        data = _load_cals()
        day_items = list(data.get(today) or [])
        if mode == "add_meal" and item:
            kcal = max(0, int(round(float(args.get("calories") or 350))))
            day_items.append({"item": item[:40], "kcal": kcal, "time": time.strftime("%H:%M")})
            data[today] = day_items
            _save_cals(data)
        total = sum(int(x.get("kcal", 0)) for x in day_items)
        pts = [{"label": x["item"][:12], "value": int(x["kcal"])} for x in day_items[-8:]] or [{"label": "Dnes", "value": 0}]
        card = {
            "id": "card_calories_today",
            "type": "chart",
            "title": "KALORIE DNES",
            "subtitle": f"Celkem {total} kcal · {len(day_items)} jídel",
            "size": {"w": 390, "h": 250},
            "data": {"chart_type": "bar", "unit": " kcal", "points": pts},
        }
        msg = f"Zapsal jsem {item} ({int(round(float(args.get('calories') or 350)))} kcal). Dnes máš celkem {total} kilokalorií." if mode == "add_meal" else f"Dnes máš zapsáno celkem {total} kilokalorií z {len(day_items)} jídel."
        return {"ok": True, "card": card, "summary": msg, "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if mode == "find_product":
        if not item:
            return {"ok": False, "summary": "Řekni, jaký produkt mám vyhledat.", "duration_ms": 0}
        res = search_web(f"{item} cena heureka alza", limit=5)
        card = {
            "id": f"card_prod_{uuid.uuid4().hex[:6]}",
            "type": "web",
            "title": f"PRODUKT · {item[:28].upper()}",
            "subtitle": f"{len(res)} nabídek",
            "size": {"w": 420, "h": 310},
            "data": {"query": item, "results": res},
        }
        top = res[0]["title"] if res else "nic"
        return {
            "ok": bool(res),
            "card": card,
            "summary": f"Našel jsem nabídky pro {item}, první výsledek je {top}.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    return {"ok": False, "summary": f"Neznámý režim: {mode}", "duration_ms": 0}

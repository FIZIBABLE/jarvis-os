"""Skill: Minimalist Weather Card (zero API keys via Open-Meteo) with icon + hourly chart."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any

TOOL_LABEL = "Počasí · Předpověď"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "show_weather",
        "description": "Zobrazí čistou kartu s aktuálním počasím, ikonou a hodinovou předpovědí teploty pro město (výchozí Praha).",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "Název města, např. 'Praha', 'Brno', 'Ostrava', 'London'."}
            },
        },
    },
}

_WMO_MAP: dict[int, tuple[str, str]] = {
    0: ("Jasno", "sun"),
    1: ("Skoro jasno", "sun"),
    2: ("Polojasno", "partly"),
    3: ("Zataženo", "cloud"),
    45: ("Mlha", "cloud"),
    48: ("Námraza", "cloud"),
    51: ("Mrholení", "rain"),
    61: ("Slabý déšť", "rain"),
    63: ("Déšť", "rain"),
    65: ("Silný déšť", "rain"),
    71: ("Sněžení", "snow"),
    73: ("Sněžení", "snow"),
    75: ("Silné sněžení", "snow"),
    80: ("Přeháňky", "rain"),
    95: ("Bouřka", "storm"),
}


def _get_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisOS/2.0"})
    with urllib.request.urlopen(req, timeout=4.0) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


_CZ_CITY_NORM: dict[str, str] = {
    "praze": "Praha",
    "prahy": "Praha",
    "brně": "Brno",
    "brne": "Brno",
    "brna": "Brno",
    "ostravě": "Ostrava",
    "ostrave": "Ostrava",
    "plzni": "Plzeň",
    "olomouci": "Olomouc",
    "liberci": "Liberec",
    "zlíně": "Zlín",
    "zline": "Zlín",
    "pardubicích": "Pardubice",
    "pardubicich": "Pardubice",
    "hradci": "Hradec Králové",
    "budějovicích": "České Budějovice",
    "budejovicich": "České Budějovice",
    "třebíči": "Třebíč",
    "trebici": "Třebíč",
    "jihlavě": "Jihlava",
    "jihlave": "Jihlava",
    "londýně": "London",
    "londyne": "London",
    "paříži": "Paris",
    "parizi": "Paris",
    "berlíně": "Berlin",
    "berline": "Berlin",
    "vídni": "Vienna",
    "vidni": "Vienna",
    "tokiu": "Tokyo",
    "new yorku": "New York",
}


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    raw_city = str(args.get("city") or "Praha").strip().rstrip("?!.,") or "Praha"
    city = _CZ_CITY_NORM.get(raw_city.lower(), raw_city)
    lat, lon, resolved_name = 50.0755, 14.4378, city

    try:
        geo = _get_json(f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1&language=cs")
        hits = geo.get("results") or []
        if hits:
            lat = float(hits[0]["latitude"])
            lon = float(hits[0]["longitude"])
            resolved_name = str(hits[0].get("name") or city)

        wx = _get_json(
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code"
            f"&hourly=temperature_2m&forecast_days=1&timezone=auto"
        )
        cur = wx.get("current") or {}
        temp = round(float(cur.get("temperature_2m", 0)), 1)
        feels = round(float(cur.get("apparent_temperature", temp)), 1)
        hum = int(cur.get("relative_humidity_2m", 0))
        wind = round(float(cur.get("wind_speed_10m", 0)), 1)
        code = int(cur.get("weather_code", 0))
        cond, icon = _WMO_MAP.get(code, ("Proměnlivo", "partly"))

        hourly = wx.get("hourly") or {}
        times = hourly.get("time") or []
        temps = hourly.get("temperature_2m") or []
        points = []
        for i in range(0, min(len(times), len(temps)), 3):
            hh = str(times[i]).split("T")[-1][:2] + "h"
            points.append({"label": hh, "value": round(float(temps[i]), 1)})

        card = {
            "id": f"card_weather_{resolved_name.lower()[:12]}",
            "type": "weather",
            "title": resolved_name.upper(),
            "subtitle": cond,
            "size": {"w": 360, "h": 270},
            "data": {
                "city": resolved_name,
                "temp": temp,
                "feels": feels,
                "humidity": hum,
                "wind": wind,
                "condition": cond,
                "icon": icon,
                "points": points[:8],
            },
        }
        summary = f"V {resolved_name} je teď {temp} stupňů Celsia, {cond.lower()}, pocitově {feels} a vítr {wind} kilometrů za hodinu."
        return {"ok": True, "card": card, "summary": summary, "duration_ms": round((time.perf_counter() - t0) * 1000)}
    except Exception as exc:
        return {"ok": False, "summary": f"Počasí pro {city} se nepodařilo načíst: {exc}", "duration_ms": round((time.perf_counter() - t0) * 1000)}

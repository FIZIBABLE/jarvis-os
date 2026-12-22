"""Skill: Native Windows Desktop Control (Volume, Media Keys, Window Focus/Minimize, Screenshot, Wake-on-LAN)."""

from __future__ import annotations

import ctypes
import os
import re
import socket
import time
import uuid
from typing import Any

from config import MEDIA_DIR

TOOL_LABEL = "Ovládání PC & Obrazovky"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "control_desktop_and_screen",
        "description": (
            "Ovládá hlasitost a média ve Windows (ztlumit, zesílit, mute, pauza, další skladba), "
            "zobrazí otevřená okna, přepne do popředí konkrétní okno (focus_window), minimalizuje vše na plochu (show_desktop), "
            "pořídí screenshot obrazovky nebo pošle Wake-on-LAN paket."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "volume_up",
                        "volume_down",
                        "volume_mute",
                        "media_play_pause",
                        "media_next",
                        "media_prev",
                        "list_windows",
                        "focus_window",
                        "show_desktop",
                        "screenshot",
                        "wake_lan",
                    ],
                },
                "window_name": {"type": "string", "description": "Část názvu okna pro přepnutí do popředí (např. Chrome, Discord, Spotify)."},
                "steps": {"type": "integer", "description": "Kolikrát zesílit/ztlumit hlasitost (1 až 10)."},
                "mac_address": {"type": "string", "description": "MAC adresa pro Wake-on-LAN (např. AA:BB:CC:DD:EE:FF)."},
            },
            "required": ["action"],
        },
    },
}

_VK_CODES: dict[str, int] = {
    "volume_mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
    "media_next": 0xB0,
    "media_prev": 0xB1,
    "media_play_pause": 0xB3,
}


def _press_vk(vk: int, times: int = 1) -> bool:
    if os.name != "nt":
        return False
    u32 = ctypes.windll.user32  # type: ignore[attr-defined]
    for _ in range(max(1, min(12, times))):
        u32.keybd_event(vk, 0, 0, 0)
        u32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.025)
    return True


def _enum_windows() -> list[tuple[int, str]]:
    if os.name != "nt":
        return []
    out: list[tuple[int, str]] = []
    seen: set[str] = set()
    u32 = ctypes.windll.user32  # type: ignore[attr-defined]
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        if u32.IsWindowVisible(hwnd):
            ln = u32.GetWindowTextLengthW(hwnd)
            if ln > 0:
                buf = ctypes.create_unicode_buffer(ln + 1)
                u32.GetWindowTextW(hwnd, buf, ln + 1)
                t = buf.value.strip()
                if t and t not in ("Program Manager",) and t not in seen:
                    seen.add(t)
                    out.append((int(hwnd), t))
        return True

    u32.EnumWindows(EnumWindowsProc(_cb), 0)
    return out[:25]


def _focus_window_by_name(query: str) -> str | None:
    if os.name != "nt" or not query:
        return None
    needle = query.strip().lower()
    u32 = ctypes.windll.user32  # type: ignore[attr-defined]
    for hwnd, title in _enum_windows():
        if needle in title.lower():
            u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            u32.SetForegroundWindow(hwnd)
            return title
    return None


def send_wake_on_lan(mac: str) -> bool:
    clean = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
    if len(clean) != 12:
        return False
    magic = b"\xff" * 6 + bytes.fromhex(clean) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(magic, ("255.255.255.255", 9))
    return True


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    action = str(args.get("action") or "").strip().lower()

    if action in _VK_CODES:
        steps = int(args.get("steps") or (3 if "volume" in action and "mute" not in action else 1))
        ok = _press_vk(_VK_CODES[action], steps)
        labels = {
            "volume_up": "Zesílil jsem zvuk.",
            "volume_down": "Ztlumil jsem zvuk.",
            "volume_mute": "Přepnul jsem ztlumení zvuku.",
            "media_play_pause": "Přepnul jsem přehrávání médií.",
            "media_next": "Přeskočil jsem na další skladbu.",
            "media_prev": "Vrátil jsem předchozí skladbu.",
        }
        return {"ok": ok, "summary": labels[action], "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if action == "show_desktop":
        if os.name == "nt":
            u32 = ctypes.windll.user32  # type: ignore[attr-defined]
            # Win + D
            u32.keybd_event(0x5B, 0, 0, 0)
            u32.keybd_event(0x44, 0, 0, 0)
            u32.keybd_event(0x44, 0, 2, 0)
            u32.keybd_event(0x5B, 0, 2, 0)
            return {"ok": True, "summary": "Přepnul jsem na plochu.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        return {"ok": False, "summary": "Nepodporováno na tomto OS.", "duration_ms": 0}

    if action == "focus_window":
        q = str(args.get("window_name") or "").strip()
        hit = _focus_window_by_name(q)
        if hit:
            return {"ok": True, "summary": f"Přepnul jsem na okno {hit[:40]}.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        return {"ok": False, "summary": f"Otevřené okno '{q}' jsem nenašel.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if action == "list_windows":
        wins = [t for _, t in _enum_windows()]
        lines = "\n".join(f"- {w}" for w in wins) or "Žádná viditelná okna."
        card = {
            "id": "card_windows_live",
            "type": "briefing",
            "title": "OTEVŘENÁ OKNA NA PC",
            "subtitle": f"{len(wins)} oken",
            "size": {"w": 420, "h": 280},
            "data": {"content": lines},
        }
        return {"ok": True, "card": card, "summary": f"Na počítači máš otevřeno {len(wins)} oken.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if action == "screenshot":
        try:
            from PIL import ImageGrab  # type: ignore[import-not-found]

            MEDIA_DIR.mkdir(parents=True, exist_ok=True)
            fname = f"screen_{uuid.uuid4().hex[:6]}.png"
            out_path = MEDIA_DIR / fname
            img = ImageGrab.grab()
            img.save(out_path)
            card = {
                "id": f"card_scr_{uuid.uuid4().hex[:6]}",
                "type": "media",
                "title": "SCREENSHOT OBRAZOVKY",
                "subtitle": time.strftime("%H:%M:%S"),
                "size": {"w": 480, "h": 310},
                "data": {"media_url": f"/api/media/{fname}", "items": []},
            }
            return {"ok": True, "card": card, "summary": "Pořídil jsem screenshot obrazovky, máš ho na plátně.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        except Exception as exc:
            return {"ok": False, "summary": f"Screenshot se nepodařil: {exc}", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if action == "wake_lan":
        mac = str(args.get("mac_address") or (cfg.get("remote") or {}).get("wol_mac") or "").strip()
        if not mac:
            return {"ok": False, "summary": "Chybí MAC adresa pro Wake-on-LAN (nastav ji v Ctrl+K).", "duration_ms": 0}
        ok = send_wake_on_lan(mac)
        return {
            "ok": ok,
            "summary": f"Odeslal jsem Wake-on-LAN paket na {mac}." if ok else f"Neplatná MAC adresa: {mac}.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    return {"ok": False, "summary": f"Neznámá akce: {action}", "duration_ms": 0}

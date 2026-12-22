"""Skill: Smart Windows Desktop App, Steam Game & Website Launcher (Start Menu Auto-Discovery + Fuzzy Matching)."""

from __future__ import annotations

import difflib
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

TOOL_LABEL = "Ovládání PC & Aplikace"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "launch_pc_action",
        "description": (
            "Otevře NEBO zavře/vypne aplikaci na počítači (Discord, Steam, Epic Games, Spotify, Chrome, Edge, Kalkulačka, Terminál, "
            "Blender, VS Code, OBS, VLC, Nastavení, složky) nebo otevře webovou stránku (YouTube, Twitch, Kick, Netflix, GitHub, Alza, Mapy)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["open", "close"],
                    "description": "'open' pro otevření/spuštění aplikace či webu (výchozí), 'close' pro zavření/vypnutí běžící aplikace.",
                },
                "target": {
                    "type": "string",
                    "description": "Název aplikace, hry, složky nebo webu (např. 'discord', 'steam', 'epic games', 'chrome', 'kalkulačka', 'youtube').",
                },
                "search_query": {
                    "type": "string",
                    "description": "Volitelný dotaz, pokud chce uživatel otevřít YouTube/Google/Mapy rovnou s vyhledáváním.",
                },
            },
            "required": ["target"],
        },
    },
}

_CLOSE_PROCESSES: dict[str, list[str]] = {
    "discord": ["Discord.exe"],
    "steam": ["steam.exe", "steamwebhelper.exe"],
    "epic": ["EpicGamesLauncher.exe"],
    "epic games": ["EpicGamesLauncher.exe"],
    "spotify": ["Spotify.exe"],
    "chrome": ["chrome.exe"],
    "google chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "firefox": ["firefox.exe"],
    "brave": ["brave.exe"],
    "opera": ["opera.exe"],
    "obs": ["obs64.exe"],
    "vlc": ["vlc.exe"],
    "blender": ["blender.exe"],
    "notepad": ["notepad.exe", "Notepad.exe"],
    "poznamkovy blok": ["notepad.exe", "Notepad.exe"],
    "calc": ["CalculatorApp.exe", "calc.exe"],
    "kalkulacka": ["CalculatorApp.exe", "calc.exe"],
    "telegram": ["Telegram.exe"],
    "whatsapp": ["WhatsApp.exe"],
    "vscode": ["Code.exe"],
    "code": ["Code.exe"],
    "paint": ["mspaint.exe"],
    "malovani": ["mspaint.exe"],
}

_SAFE_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "twitch": "https://www.twitch.tv",
    "kick": "https://kick.com",
    "netflix": "https://www.netflix.com",
    "github": "https://github.com",
    "spotify": "https://open.spotify.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "chatgpt": "https://chatgpt.com",
    "reddit": "https://www.reddit.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "alza": "https://www.alza.cz",
    "heureka": "https://www.heureka.cz",
    "seznam": "https://www.seznam.cz",
    "mapy": "https://mapy.cz",
    "google maps": "https://maps.google.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "whatsapp": "https://web.whatsapp.com",
    "wikipedia": "https://cs.wikipedia.org",
    "wikipedie": "https://cs.wikipedia.org",
}

_SYSTEM_CMDS: dict[str, tuple[str, list[str] | str]] = {
    "notepad": ("Poznámkový blok", ["notepad.exe"]),
    "poznamkovy blok": ("Poznámkový blok", ["notepad.exe"]),
    "calc": ("Kalkulačka", ["calc.exe"]),
    "calculator": ("Kalkulačka", ["calc.exe"]),
    "kalkulacka": ("Kalkulačka", ["calc.exe"]),
    "kalkulacku": ("Kalkulačka", ["calc.exe"]),
    "explorer": ("Průzkumník souborů", ["explorer.exe"]),
    "pruzkumnik": ("Průzkumník souborů", ["explorer.exe"]),
    "soubory": ("Průzkumník souborů", ["explorer.exe"]),
    "terminal": ("Terminál", ["wt.exe"]),
    "cmd": ("Příkazový řádek", ["cmd.exe"]),
    "powershell": ("PowerShell", ["powershell.exe"]),
    "paint": ("Malování", ["mspaint.exe"]),
    "malovani": ("Malování", ["mspaint.exe"]),
    "taskmgr": ("Správce úloh", ["taskmgr.exe"]),
    "spravce uloh": ("Správce úloh", ["taskmgr.exe"]),
    "nastaveni": ("Nastavení Windows", "ms-settings:"),
    "settings": ("Nastavení Windows", "ms-settings:"),
    "bluetooth": ("Nastavení Bluetooth", "ms-settings:bluetooth"),
    "wifi": ("Nastavení Wi-Fi", "ms-settings:network-wifi"),
    "displej": ("Nastavení displeje", "ms-settings:display"),
    "zvuk nastaveni": ("Nastavení zvuku", "ms-settings:sound"),
    "snipping": ("Výstřižky", "ms-screenclip:"),
}

_APP_ALIASES: dict[str, list[str]] = {
    "chrome": ["google chrome", "chrome"],
    "prohlizec": ["google chrome", "microsoft edge", "firefox", "brave", "opera"],
    "edge": ["microsoft edge", "edge"],
    "firefox": ["mozilla firefox", "firefox"],
    "brave": ["brave"],
    "discord": ["discord"],
    "spotify": ["spotify"],
    "steam": ["steam"],
    "epic": ["epic games launcher", "epic games"],
    "obs": ["obs studio", "obs"],
    "vlc": ["vlc media player", "vlc"],
    "vscode": ["visual studio code", "code"],
    "vs code": ["visual studio code", "code"],
    "code": ["visual studio code", "code"],
    "cursor": ["cursor"],
    "blender": ["blender"],
    "unity": ["unity hub", "unity"],
    "telegram": ["telegram desktop", "telegram"],
    "whatsapp": ["whatsapp"],
    "word": ["word", "microsoft word"],
    "excel": ["excel", "microsoft excel"],
    "powerpoint": ["powerpoint", "microsoft powerpoint"],
    "obsidian": ["obsidian"],
    "nvidia": ["nvidia app", "geforce experience", "nvidia control panel"],
}

_SCAN_LOCK = threading.Lock()
_APP_INDEX_TS = 0.0
_APP_INDEX: dict[str, tuple[str, Path]] = {}


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9\s]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def scan_installed_shortcuts(force: bool = False) -> dict[str, tuple[str, Path]]:
    """Index Windows Start Menu & Desktop .lnk/.url shortcuts for fast fuzzy app launching."""
    global _APP_INDEX_TS, _APP_INDEX
    with _SCAN_LOCK:
        if not force and _APP_INDEX and (time.time() - _APP_INDEX_TS) < 300:
            return dict(_APP_INDEX)
        found: dict[str, tuple[str, Path]] = {}
        roots = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path.home() / "Desktop",
            Path(r"C:\Users\Public\Desktop"),
        ]
        skip_words = ("uninstall", "odinstalovat", "readme", "help", "manual", "license", "documentation", "update")
        for root in roots:
            if not root.is_dir():
                continue
            try:
                for p in root.rglob("*"):
                    if not p.is_file() or p.suffix.lower() not in (".lnk", ".url"):
                        continue
                    stem = p.stem.strip()
                    key = _fold(stem)
                    if not key or any(sw in key for sw in skip_words):
                        continue
                    # Prefer shorter, cleaner shortcut names when colliding
                    if key not in found or len(stem) < len(found[key][0]):
                        found[key] = (stem, p)
            except OSError:
                continue
        _APP_INDEX = found
        _APP_INDEX_TS = time.time()
        return dict(found)


def _find_blender() -> str | None:
    for cand in (shutil.which("blender"), r"E:\blender\blender.exe"):
        if cand and Path(cand).is_file():
            return str(cand)
    return None


def _match_installed_shortcut(folded: str, index: dict[str, tuple[str, Path]]) -> tuple[str, Path] | None:
    if not folded or not index:
        return None
    # 1) Exact match or alias match
    candidates = [folded] + _APP_ALIASES.get(folded, [])
    for cand in candidates:
        if cand in index:
            return index[cand]
    # 2) Prefix / whole-word substring match (prefer shortest name)
    hits: list[tuple[int, str, Path]] = []
    for cand in candidates:
        if len(cand) < 3:
            continue
        for k, (label, path) in index.items():
            if k.startswith(cand) or f" {cand}" in f" {k}":
                hits.append((len(k), label, path))
    if hits:
        hits.sort(key=lambda x: x[0])
        return hits[0][1], hits[0][2]
    # 3) Fuzzy close match (handles Czech inflection like "discordu", "blendra", "spotify")
    close = difflib.get_close_matches(folded, list(index.keys()), n=1, cutoff=0.72)
    if close:
        return index[close[0]]
    return None


def _launch_path(path: Path) -> bool:
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
        return True
    except OSError:
        return False


def _close_desktop_app(folded: str) -> tuple[bool, str]:
    """Safely close a running user desktop application (never touches Windows system processes)."""
    if os.name != "nt" or not folded:
        return False, ""
    procs = _CLOSE_PROCESSES.get(folded)
    if not procs:
        for k, v in _CLOSE_PROCESSES.items():
            if k in folded or folded in k:
                procs = v
                break
    if not procs:
        # Try graceful WM_CLOSE on matching visible window title
        try:
            import ctypes

            u32 = ctypes.windll.user32  # type: ignore[attr-defined]
            from skills.screen_vision import _enum_windows

            for hwnd, title in _enum_windows():
                if folded in _fold(title):
                    u32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                    return True, title[:40]
        except Exception:
            pass
        return False, ""
    closed_any = False
    for exe in procs:
        try:
            res = subprocess.run(
                ["taskkill", "/IM", exe, "/F"],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0:
                closed_any = True
        except Exception:
            pass
    return closed_any, procs[0].removesuffix(".exe")


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    action = str(args.get("action") or "open").strip().lower()
    raw = str(args.get("target") or "").strip()
    search_q = str(args.get("search_query") or "").strip()
    low = raw.lower()
    folded = _fold(raw)
    launched = ""
    ok = False

    if action == "close":
        ok, closed_name = _close_desktop_app(folded)
        card = {
            "id": "card_pc_action",
            "type": "action",
            "title": "PC CONTROL · ZAVŘENO",
            "subtitle": time.strftime("%H:%M:%S"),
            "size": {"w": 340, "h": 150},
            "data": {"target": raw, "launched": f"Vypnuto: {closed_name or raw}", "ok": ok},
        }
        summary = f"Vypnul jsem {closed_name or raw}." if ok else f"Aplikace '{raw}' neběží nebo se ji nepodařilo zavřít."
        return {"ok": ok, "card": card, "summary": summary, "duration_ms": round((time.perf_counter() - t0) * 1000)}

    # 1) Direct URL
    if raw.startswith("http://") or raw.startswith("https://"):
        webbrowser.open(raw)
        launched = raw
        ok = True

    # 2) Website with optional direct search query (e.g. YouTube / Google / Mapy)
    elif search_q and folded in ("youtube", "yt", "google", "mapy", "google maps", "alza", "heureka", "wikipedia", "wikipedie"):
        enc = urllib.parse.quote(search_q)
        urls = {
            "youtube": f"https://www.youtube.com/results?search_query={enc}",
            "yt": f"https://www.youtube.com/results?search_query={enc}",
            "google": f"https://www.google.com/search?q={enc}",
            "mapy": f"https://mapy.cz/zakladni?q={enc}",
            "google maps": f"https://www.google.com/maps/search/{enc}",
            "alza": f"https://www.alza.cz/search.htm?exps={enc}",
            "heureka": f"https://www.heureka.cz/?h%5Bfraze%5D={enc}",
            "wikipedia": f"https://cs.wikipedia.org/w/index.php?search={enc}",
            "wikipedie": f"https://cs.wikipedia.org/w/index.php?search={enc}",
        }
        url = urls[folded]
        webbrowser.open(url)
        launched = f"{raw}: {search_q}"
        ok = True

    # 3) Built-in Windows folders
    elif folded in ("desktop", "plocha", "plochu"):
        ok = _launch_path(Path.home() / "Desktop")
        launched = "Plocha"
    elif folded in ("downloads", "stazene", "stazene soubory"):
        ok = _launch_path(Path.home() / "Downloads")
        launched = "Stažené soubory"
    elif folded in ("documents", "dokumenty"):
        ok = _launch_path(Path.home() / "Documents")
        launched = "Dokumenty"

    # 4) Built-in Windows system tools & ms-settings URIs
    elif folded in _SYSTEM_CMDS:
        label, cmd = _SYSTEM_CMDS[folded]
        if isinstance(cmd, str):
            try:
                os.startfile(cmd)  # type: ignore[attr-defined]
                launched, ok = label, True
            except OSError:
                ok = False
        else:
            try:
                subprocess.Popen(cmd, start_new_session=True)
                launched, ok = label, True
            except OSError:
                if folded == "terminal":
                    subprocess.Popen(["powershell.exe"], start_new_session=True)
                    launched, ok = "PowerShell", True

    # 5) Check installed Windows Start Menu / Desktop apps BEFORE falling back to web (e.g., native Spotify/Discord/WhatsApp!)
    if not ok and folded not in ("youtube", "yt", "github", "gmail", "google", "chatgpt", "reddit", "x", "twitter", "alza", "heureka", "seznam", "mapy", "netflix", "twitch", "kick"):
        idx = scan_installed_shortcuts()
        hit = _match_installed_shortcut(folded, idx)
        if hit:
            label, sc_path = hit
            if _launch_path(sc_path):
                launched = label
                ok = True

    # 6) Special local tools (Blender / VS Code in PATH)
    if not ok and "blender" in folded:
        b = _find_blender()
        if b:
            subprocess.Popen([b], start_new_session=True)
            launched, ok = "Blender", True
    if not ok and folded in ("vscode", "code", "vs code"):
        c = shutil.which("code")
        if c:
            subprocess.Popen([c], start_new_session=True)
            launched, ok = "VS Code", True

    # 7) Check installed Steam games (e.g., "spusť Counter-Strike" / "zapni GTA")
    if not ok and len(folded) >= 3:
        try:
            from skills.software_installer import list_steam_games

            games = list_steam_games()
            g_hit = next((g for g in games if folded in _fold(g["name"]) or _fold(g["name"]) in folded), None)
            if g_hit:
                os.startfile(f"steam://run/{g_hit['appid']}")  # type: ignore[attr-defined]
                launched = f"Steam: {g_hit['name']}"
                ok = True
        except Exception:
            pass

    # 8) Known websites fallback (YouTube, Spotify Web, Twitch, Kick, Alza, ChatGPT, etc.)
    if not ok and folded in _SAFE_SITES:
        webbrowser.open(_SAFE_SITES[folded])
        launched = _SAFE_SITES[folded]
        ok = True
    elif not ok and low in _SAFE_SITES:
        webbrowser.open(_SAFE_SITES[low])
        launched = _SAFE_SITES[low]
        ok = True

    card = {
        "id": "card_pc_action",
        "type": "action",
        "title": "PC CONTROL · AKCE",
        "subtitle": time.strftime("%H:%M:%S"),
        "size": {"w": 340, "h": 150},
        "data": {
            "target": raw,
            "launched": launched,
            "ok": ok,
        },
    }
    summary = f"Otevírám {launched}." if ok else f"Aplikaci nebo web '{raw}' jsem na počítači nenašel."
    return {
        "ok": ok,
        "card": card,
        "summary": summary,
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }

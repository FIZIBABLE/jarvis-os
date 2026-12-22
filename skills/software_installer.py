"""Skill: Real PC Software Installer (winget), Steam Game Watcher/Launcher & Background Reminders."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from approvals import create_approval
from jobs import build_job_card, start_background_job

TOOL_LABEL = "PC Instalátor & Hry"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "manage_software_and_games",
        "description": (
            "Vyhledává a instaluje/aktualizuje programy ve Windows (winget), kontroluje a sleduje stahování/aktualizace her na Steamu, "
            "spouští Steam hry a nastavuje připomínky s upozorněním/zavoláním po dokončení."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "search_app",
                        "install_app",
                        "upgrade_app",
                        "list_steam_games",
                        "install_steam_game",
                        "watch_steam_game",
                        "launch_steam_game",
                        "schedule_reminder",
                    ],
                },
                "query": {"type": "string", "description": "Název aplikace, winget ID, název Steam hry nebo text připomínky."},
                "delay_seconds": {"type": "integer", "description": "Pro připomínku: za kolik sekund připomenout/zavolat."},
            },
            "required": ["action"],
        },
    },
}


def find_steam_libraries() -> list[Path]:
    """Discover all Steam steamapps folders on Windows (including extra drives from libraryfolders.vdf)."""
    roots: list[Path] = []
    candidates = [
        Path(r"C:\Program Files (x86)\Steam\steamapps"),
        Path(r"C:\Program Files\Steam\steamapps"),
        Path(r"D:\SteamLibrary\steamapps"),
        Path(r"E:\SteamLibrary\steamapps"),
        Path(r"D:\Steam\steamapps"),
    ]
    seen: set[str] = set()
    for p in candidates:
        if p.is_dir() and str(p).lower() not in seen:
            seen.add(str(p).lower())
            roots.append(p)
    # Parse libraryfolders.vdf for any additional custom drives
    for base in list(roots):
        vdf = base / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                txt = vdf.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                    raw = m.group(1).replace("\\\\", "\\")
                    sp = Path(raw) / "steamapps"
                    if sp.is_dir() and str(sp).lower() not in seen:
                        seen.add(str(sp).lower())
                        roots.append(sp)
            except OSError:
                pass
    return roots


def parse_steam_acf(path: Path) -> dict[str, Any] | None:
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    def _get(k: str) -> str:
        m = re.search(rf'^\s*"{re.escape(k)}"\s+"([^"]*)"', txt, re.M)
        return m.group(1) if m else ""

    appid = _get("appid")
    name = _get("name")
    if not appid or not name:
        return None
    flags = int(_get("StateFlags") or 0)
    total = int(_get("BytesToDownload") or 0)
    done = int(_get("BytesDownloaded") or 0)
    size = int(_get("SizeOnDisk") or 0)
    pct = round((done / total) * 100, 1) if total > 0 else (100.0 if flags == 4 else 0.0)
    return {
        "appid": appid,
        "name": name,
        "state_flags": flags,
        "installed": flags == 4,
        "updating": flags != 4,
        "bytes_to_download": total,
        "bytes_downloaded": done,
        "percent": pct,
        "size_gb": round(size / (1024**3), 1) if size else 0.0,
        "acf_path": str(path),
    }


def search_steam_appid(query: str) -> dict[str, str] | None:
    """Resolve any Steam game name to its official AppID via Steam Store API (zero API key)."""
    enc = urllib.parse.quote(query.strip())
    url = f"https://store.steampowered.com/api/storesearch/?term={enc}&l=czech&cc=CZ"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "JarvisOS/2.0"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        items = data.get("items") or []
        if items:
            top = items[0]
            return {"appid": str(top.get("id") or ""), "name": str(top.get("name") or query)}
    except Exception:
        pass
    return None


def _auto_click_steam_install_dialog(timeout_sec: float = 12.0) -> bool:
    """After user explicitly approved Steam install, locate the cyan-blue 'Install' button inside the Steam window and click it."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        import numpy as np
        from PIL import ImageGrab  # type: ignore[import-not-found]
    except Exception:
        return False

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    u32 = ctypes.windll.user32  # type: ignore[attr-defined]
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        hwnd = u32.FindWindowW(None, "Steam")
        if hwnd and u32.IsWindowVisible(hwnd):
            rect = _RECT()
            if u32.GetWindowRect(hwnd, ctypes.byref(rect)):
                w, h = rect.right - rect.left, rect.bottom - rect.top
                if w >= 500 and h >= 400:
                    try:
                        u32.ShowWindow(hwnd, 9)
                        u32.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
                    time.sleep(0.35)
                    try:
                        im = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom)).convert("RGB")
                        arr = np.array(im)
                        y0, y1 = int(h * 0.62), int(h * 0.92)
                        x0, x1 = int(w * 0.22), int(w * 0.68)
                        sub = arr[y0:y1, x0:x1]
                        mask = (sub[:, :, 2] > 210) & (sub[:, :, 1] > 150) & (sub[:, :, 0] < 130)
                        ys, xs = np.where(mask)
                        if len(xs) >= 1200:
                            bw = int(xs.max() - xs.min())
                            bh = int(ys.max() - ys.min())
                            if 90 <= bw <= 420 and 20 <= bh <= 85:
                                cx = rect.left + x0 + int(xs.mean())
                                cy = rect.top + y0 + int(ys.mean())
                                u32.SetCursorPos(cx, cy)
                                time.sleep(0.08)
                                u32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
                                time.sleep(0.05)
                                u32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
                                return True
                    except Exception:
                        pass
        time.sleep(0.9)
    return False


def list_steam_games() -> list[dict[str, Any]]:
    games: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for lib in find_steam_libraries():
        for acf in sorted(lib.glob("appmanifest_*.acf")):
            info = parse_steam_acf(acf)
            if info and info["appid"] not in seen_ids:
                seen_ids.add(info["appid"])
                games.append(info)
    games.sort(key=lambda g: (0 if g["updating"] else 1, g["name"].lower()))
    return games


def _winget_search(query: str) -> list[dict[str, str]]:
    if os.name != "nt":
        return []
    try:
        proc = subprocess.run(
            ["winget", "search", "--accept-source-agreements", query],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines = [ln.rstrip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        out: list[dict[str, str]] = []
        sep_idx = -1
        for i, ln in enumerate(lines):
            if set(ln.strip()) <= {"-"} and len(ln.strip()) >= 10:
                sep_idx = i
                break
        if sep_idx >= 0:
            for ln in lines[sep_idx + 1 : sep_idx + 9]:
                parts = re.split(r"\s{2,}", ln.strip())
                if len(parts) >= 2:
                    out.append({"name": parts[0][:40], "id": parts[1][:48], "version": (parts[2] if len(parts) > 2 else "")[:20]})
        return out
    except Exception:
        return []


def _start_winget_job(action: str, pkg_id: str, display_name: str) -> dict[str, Any]:
    verb = "upgrade" if action == "upgrade_app" else "install"
    title = f"{'Aktualizace' if verb == 'upgrade' else 'Instalace'}: {display_name}"

    def _worker(report, cancel_ev):
        report(10, f"Spouštím winget {verb} pro {pkg_id}…")
        cmd = [
            "winget",
            verb,
            "--id",
            pkg_id,
            "--exact",
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--disable-interactivity",
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            pct = 15
            last_line = ""
            assert proc.stdout is not None
            for raw in proc.stdout:
                if cancel_ev.is_set():
                    proc.terminate()
                    return {"ok": False, "summary": f"Instalace {display_name} byla zrušena."}
                ln = raw.strip()
                if not ln:
                    continue
                last_line = ln
                m_pct = re.search(r"(\d{1,3})\s*%", ln)
                if m_pct:
                    pct = max(pct, min(95, int(m_pct.group(1))))
                elif "downloading" in ln.lower() or "stah" in ln.lower():
                    pct = max(pct, 35)
                elif "installing" in ln.lower() or "instal" in ln.lower():
                    pct = max(pct, 75)
                report(pct, ln[:120])
            rc = proc.wait(timeout=180)
            if rc == 0:
                return {"ok": True, "summary": f"Hotovo! {display_name} je úspěšně nainstalováno a připraveno."}
            return {"ok": False, "summary": f"Winget skončil s kódem {rc}: {last_line[:120]}"}
        except Exception as exc:
            return {"ok": False, "summary": f"Instalace {display_name} selhala: {exc}"}

    return start_background_job(title=title, kind="winget", worker=_worker, notify_on_done=True, call_on_done=True)


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    action = str(args.get("action") or "search_app").strip().lower()
    query = str(args.get("query") or "").strip()

    if action == "search_app":
        if not query:
            return {"ok": False, "summary": "Řekni název aplikace, kterou mám vyhledat.", "duration_ms": 0}
        pkgs = _winget_search(query)
        lines = "\n".join(f"- **{p['name']}** (`{p['id']}`) {p['version']}" for p in pkgs) or "Nic nebylo nalezeno přes winget."
        card = {
            "id": f"card_wg_{uuid.uuid4().hex[:6]}",
            "type": "briefing",
            "title": f"WINGET · {query[:26].upper()}",
            "subtitle": f"{len(pkgs)} balíčků",
            "size": {"w": 420, "h": 270},
            "data": {"content": lines},
        }
        top = pkgs[0]["name"] if pkgs else "nic"
        return {
            "ok": bool(pkgs),
            "card": card,
            "summary": f"Našel jsem {len(pkgs)} výsledků přes winget, první je {top}." if pkgs else f"Pro {query} jsem v wingetu nic nenašel.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action in ("install_app", "upgrade_app"):
        if not query:
            return {"ok": False, "summary": "Chybí název aplikace k instalaci.", "duration_ms": 0}
        pkgs = _winget_search(query)
        pkg_id = pkgs[0]["id"] if pkgs else query
        pkg_name = pkgs[0]["name"] if pkgs else query

        def _approved_exec() -> dict[str, Any]:
            job = _start_winget_job(action, pkg_id, pkg_name)
            return {
                "ok": True,
                "card": build_job_card(job),
                "job": job,
                "summary": f"Spustil jsem {'aktualizaci' if action == 'upgrade_app' else 'instalaci'} {pkg_name} na pozadí. Až bude hotovo, ozvu se ti!",
            }

        apr = create_approval(
            title=f"{'Aktualizovat' if action == 'upgrade_app' else 'Nainstalovat'} {pkg_name}",
            description=f"Spustit winget {'upgrade' if action == 'upgrade_app' else 'install'} pro balíček '{pkg_id}' na tvém PC.",
            action_type=action,
            payload={"package_id": pkg_id, "name": pkg_name},
            executor=_approved_exec,
            risk="medium",
        )
        card = {
            "id": f"card_{apr['id']}",
            "type": "approval",
            "title": "SCHVÁLENÍ INSTALACE",
            "subtitle": pkg_id,
            "size": {"w": 400, "h": 210},
            "data": apr,
        }
        return {
            "ok": True,
            "card": card,
            "approval": apr,
            "summary": f"Připravil jsem {'aktualizaci' if action == 'upgrade_app' else 'instalaci'} {pkg_name}. Potvrď to prosím na obrazovce nebo na mobilu.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action == "list_steam_games":
        games = list_steam_games()
        lines = "\n".join(
            f"- **{g['name']}** (`{g['appid']}`) — {'Stahuje se ' + str(g['percent']) + '%' if g['updating'] else str(g['size_gb']) + ' GB'}"
            for g in games[:14]
        ) or "Nenašel jsem žádnou lokální knihovnu Steam."
        card = {
            "id": "card_steam_lib",
            "type": "briefing",
            "title": "STEAM KNIHOVNA",
            "subtitle": f"{len(games)} her",
            "size": {"w": 420, "h": 290},
            "data": {"content": lines},
        }
        return {
            "ok": True,
            "card": card,
            "summary": f"V tvé Steam knihovně vidím {len(games)} her.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action == "install_steam_game":
        if not query:
            return {"ok": False, "summary": "Řekni název hry na Steamu, kterou chceš stáhnout.", "duration_ms": 0}
        # First check local Steam library, then Steam Store API to get exact AppID
        games = list_steam_games()
        low = query.lower()
        local_hit = next((g for g in games if low in g["name"].lower() or low == g["appid"]), None)
        found = {"appid": local_hit["appid"], "name": local_hit["name"]} if local_hit else search_steam_appid(query)
        if not found or not found.get("appid"):
            return {"ok": False, "summary": f"Hru '{query}' jsem na Steamu nenašel.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        appid, gname = found["appid"], found["name"]

        def _approved_steam_install() -> dict[str, Any]:
            try:
                os.startfile(f"steam://install/{appid}")  # type: ignore[attr-defined]
            except Exception as exc:
                return {"ok": False, "summary": f"Nepodařilo se otevřít instalaci {gname} ve Steamu: {exc}"}
            libs = find_steam_libraries()
            if libs:
                def _watch_new(report, cancel_ev):
                    report(5, f"Otevírám instalaci {gname} ve Steamu a potvrzuji tlačítko Install…")
                    clicked = _auto_click_steam_install_dialog(timeout_sec=12.0)
                    if clicked:
                        report(12, f"Potvrzeno tlačítko Install pro {gname} — čekám na začátek stahování…")
                    else:
                        report(8, f"Čekám na potvrzení instalace {gname} ve Steamu (appid {appid})…")
                    acf_path: Path | None = None
                    deadline = time.time() + 180
                    while not cancel_ev.is_set() and time.time() < deadline:
                        for lib in libs:
                            cand = lib / f"appmanifest_{appid}.acf"
                            if cand.is_file():
                                acf_path = cand
                                break
                        if acf_path:
                            break
                        cancel_ev.wait(2.5)
                    if not acf_path:
                        return {"ok": True, "summary": f"Otevřel jsem instalační okno {gname} ve Steamu — potvrď v něm prosím instalaci."}
                    while not cancel_ev.is_set():
                        cur = parse_steam_acf(acf_path)
                        if cur and cur["installed"]:
                            return {"ok": True, "summary": f"Hra {gname} je kompletně stažená a připravená ke spuštění!"}
                        if cur:
                            report(int(cur["percent"]), f"{gname}: {cur['percent']}%")
                        cancel_ev.wait(3.0)
                    return {"ok": False, "summary": f"Sledování {gname} zrušeno."}

                job = start_background_job(title=f"Steam: {gname}", kind="steam_watch", worker=_watch_new, notify_on_done=True, call_on_done=True)
                return {
                    "ok": True,
                    "card": build_job_card(job),
                    "job": job,
                    "summary": f"Otevřel jsem instalaci {gname} ve Steamu a sleduji stahování. Jakmile bude hotovo, dám ti vědět!",
                }
            return {"ok": True, "summary": f"Otevřel jsem instalaci {gname} ve Steamu (appid {appid})."}

        apr = create_approval(
            title=f"Stáhnout ze Steamu: {gname}",
            description=f"Spustit instalaci hry '{gname}' (Steam AppID {appid}) přes steam://install/{appid} a sledovat dokončení.",
            action_type="install_steam_game",
            payload={"appid": appid, "name": gname},
            executor=_approved_steam_install,
            risk="medium",
        )
        card = {
            "id": f"card_{apr['id']}",
            "type": "approval",
            "title": "SCHVÁLENÍ · STEAM INSTALACE",
            "subtitle": f"{gname} ({appid})",
            "size": {"w": 400, "h": 210},
            "data": apr,
        }
        return {
            "ok": True,
            "card": card,
            "approval": apr,
            "summary": f"Našel jsem na Steamu {gname}. Potvrď prosím spuštění stahování na obrazovce nebo na mobilu.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action == "launch_steam_game":
        games = list_steam_games()
        low = query.lower()
        hit = next((g for g in games if low in g["name"].lower() or low == g["appid"]), None)
        if not hit:
            return {"ok": False, "summary": f"Hru {query} jsem v tvém Steamu nenašel.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        try:
            os.startfile(f"steam://run/{hit['appid']}")  # type: ignore[attr-defined]
        except Exception as exc:
            return {"ok": False, "summary": f"Nepodařilo se spustit {hit['name']}: {exc}", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        return {"ok": True, "summary": f"Spouštím {hit['name']} přes Steam.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if action == "watch_steam_game":
        games = list_steam_games()
        low = query.lower()
        hit = next((g for g in games if (low in g["name"].lower() or low == g["appid"])), None) if low else next((g for g in games if g["updating"]), None)
        if not hit:
            return {"ok": False, "summary": "Nenašel jsem žádnou hru ve Steamu ke sledování.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
        acf_path = Path(hit["acf_path"])
        gname = hit["name"]

        def _watch_worker(report, cancel_ev):
            report(int(hit["percent"]), f"Sleduji Steam: {gname} ({hit['percent']}%)")
            while not cancel_ev.is_set():
                cur = parse_steam_acf(acf_path)
                if not cur:
                    return {"ok": False, "summary": f"Soubor manifestu pro {gname} zmizel."}
                tot_mb = round(cur["bytes_to_download"] / (1024 * 1024), 1)
                done_mb = round(cur["bytes_downloaded"] / (1024 * 1024), 1)
                if cur["installed"]:
                    return {"ok": True, "summary": f"Hra {gname} je kompletně stažená a připravená ke spuštění!"}
                report(int(cur["percent"]), f"{gname}: {cur['percent']}% ({done_mb}/{tot_mb} MB)")
                cancel_ev.wait(3.0)
            return {"ok": False, "summary": f"Sledování {gname} zrušeno."}

        job = start_background_job(title=f"Steam: {gname}", kind="steam_watch", worker=_watch_worker, notify_on_done=True, call_on_done=True)
        return {
            "ok": True,
            "card": build_job_card(job),
            "job": job,
            "summary": f"Sleduji stahování hry {gname}. Jakmile bude hotová, hned ti zavolám a napíšu!",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action == "schedule_reminder":
        secs = max(5, min(86400, int(args.get("delay_seconds") or 60)))
        msg = query or "Připomínka od J.A.R.V.I.S.e"

        def _rem_worker(report, cancel_ev):
            start = time.time()
            while not cancel_ev.is_set():
                elapsed = time.time() - start
                rem = max(0, int(secs - elapsed))
                pct = min(99, int((elapsed / secs) * 100))
                if rem <= 0:
                    return {"ok": True, "summary": f"Připomínka: {msg}"}
                report(pct, f"Zbývá {rem} s · {msg}")
                cancel_ev.wait(min(2.0, rem))
            return {"ok": False, "summary": "Připomínka zrušena."}

        job = start_background_job(title=f"Připomínka: {msg[:30]}", kind="reminder", worker=_rem_worker, notify_on_done=True, call_on_done=True)
        return {
            "ok": True,
            "card": build_job_card(job),
            "job": job,
            "summary": f"Nastavil jsem připomínku za {secs} sekund: {msg}. Až nastane čas, zavolám ti.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    return {"ok": False, "summary": f"Neznámá akce: {action}", "duration_ms": 0}

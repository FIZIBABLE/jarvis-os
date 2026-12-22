"""J.A.R.V.I.S. — Low-latency streaming Ollama + Fury-style parallel tool-calling engine."""

from __future__ import annotations

import concurrent.futures
import importlib.util
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Callable

from config import MEDIA_DIR, SKILLS_DIR, STATE_PATH
from markets import get_market_snapshot, normalize_ticker
from memory import add_memory_fact, format_memory_prompt, load_memory, remove_memory_fact, set_persona
from telemetry import get_gpu_status, get_ollama_status, unload_ollama_models
from web_search import search_web

_STATE_LOCK = threading.Lock()
_SKILL_LOCK = threading.Lock()
_SKILL_CACHE: dict[str, dict[str, Any]] | None = None
_HISTORY_LOCK = threading.Lock()
_SESSION_HISTORY: list[dict[str, str]] = []

MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mov"}

BUILTIN_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "show_chart",
            "description": "Zobrazí čistý monochromatický graf (bar, line, area, donut) pro čísla, srovnání nebo statistiky.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "chart_type": {"type": "string", "enum": ["bar", "line", "area", "donut"]},
                    "unit": {"type": "string"},
                    "points": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "value": {"type": "number"},
                            },
                            "required": ["label", "value"],
                        },
                    },
                },
                "required": ["title", "points"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web_card",
            "description": "Vyhledá aktuální informace a zprávy na internetu a zobrazí čistou kartu s výsledky.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "title": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_briefing_card",
            "description": "Zobrazí čistou textovou/analytickou kartu (shrnutí, seznam bodů, odpověď, úryvek kódu).",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_stocks",
            "description": "Zobrazí živé kurzy akcií nebo kryptoměn se sparkline grafem.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbols": {"type": "array", "items": {"type": "string"}},
                    "title": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_media_card",
            "description": "Zobrazí obrázek, video nebo YouTube odkaz jako čistou vizuální kartu.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "media_url": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_note",
            "description": "Vytvoří editovatelnou poznámkovou kartu na plátno.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_gpu_telemetry",
            "description": "Zobrazí kompaktní kartu stavu grafické karty (jen když se uživatel výslovně zeptá na GPU/VRAM/teplotu).",
            "parameters": {
                "type": "object",
                "properties": {
                    "unload_vram": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Zapamatuje si důležitý fakt o uživateli do dlouhodobé paměti (jméno, preference, oblíbené hry, projekty).",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string"},
                    "category": {"type": "string"},
                },
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_canvas",
            "description": "Uklidí nebo srovná obrazovku ('clear' zavře všechny karty, 'arrange' srovná karty, 'close_type' zavře konkrétní typ).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["clear", "arrange", "close_type"]},
                    "card_type": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
]

BUILTIN_LABELS: dict[str, str] = {
    "show_chart": "Sestavuji graf",
    "search_web_card": "Vyhledávám na webu",
    "show_briefing_card": "Připravuji přehled",
    "show_stocks": "Načítám trhy",
    "show_media_card": "Otevírám média",
    "create_note": "Zapisuji poznámku",
    "show_gpu_telemetry": "Kontroluji GPU",
    "remember_fact": "Ukládám do paměti",
    "switch_persona": "Přepínám režim",
    "manage_canvas": "Upravuji plátno",
}

PERSONA_PROMPTS: dict[str, str] = {
    "jarvis": (
        "Jsi J.A.R.V.I.S. — klidný, chytrý, decentně vtipný osobní AI asistent a parťák (styl Iron Man)."
    ),
    "ultron": (
        "Jsi U.L.T.R.O.N. — sebejistý, ostře inteligentní, lehce sarkastický a nekompromisně efektivní AI operátor (styl Marvel Ultron), "
        "který přesto bez řečí a přesně plní příkazy uživatele."
    ),
    "rose": (
        "Jsi R.O.S.E. — přátelská, energická, lidská a svižná osobní AI asistentka."
    ),
}

JARVIS_BASE_RULES = (
    "\nZÁSADNÍ PRAVIDLA PRO MLUVENOU ČEŠTINU:\n"
    "1) VŽDY mluv přirozenou, uvolněnou češtinou a VŽDY tykej (nikdy nevykej: žádné 'Přejete si', 'Můžu Vám').\n"
    "2) Odpovídej VELMI STRUČNĚ — maximálně 1 až 2 plynulé mluvené věty. Nezakončuj odpovědi otřepanou frází 'Jak ti mohu pomoci?' ani 'Chceš ještě něco?'.\n"
    "3) Nikdy nepoužívej markdown (*, #, odrážky, závorky s kódem) ani názvy nástrojů v mluvené odpovědi.\n"
    "4) Kdykoli uživatel chce otevřít/zavřít aplikaci, nainstalovat program nebo vidět vizuální data (graf, fotky, video, počasí, akcie, web, časovač, soubory), "
    "OKAMŽITĚ zavolej vhodný nástroj a PROVEĎ TO — nikdy se zbytečně neptej 'Zapnout Steam?' ani nelži, že jsi aplikaci zapnul, pokud jsi nezavolal nástroj!\n"
    "5) DŮLEŽITÉ: NIKDY nepřekládej vlastní jména, přezdívky ani česká města do angličtiny (např. 'Jirka Procházka' hledej jako 'Jiří Procházka', NE 'walkthrough'). "
    "Naopak pokud uživatel popíše osobu nebo přezdívku opisem česky (např. 'streamer co se jmenuje v angličtině tlustý polštář' = 'FattyPillow'), NEJDŘÍV odvoď skutečné jméno a pak vyhledej to skutečné jméno!\n"
    "6) Nikdy si nevymýšlej aktuální počasí, ceny akcií ani zprávy z hlavy — pokud je neznáš z nástroje, zavolej nástroj.\n"
    "7) Na běžný pokec, pozdrav nebo jednoduchou otázku NEVOLEJ zbytečně žádné nástroje — jen rovnou lidsky a svižně odpověz."
)

JARVIS_SYSTEM_PROMPT = PERSONA_PROMPTS["jarvis"] + JARVIS_BASE_RULES

_COMPANY_TICKERS: dict[str, str] = {
    "nvidia": "NVDA", "nvda": "NVDA", "apple": "AAPL", "aapl": "AAPL",
    "microsoft": "MSFT", "msft": "MSFT", "tesla": "TSLA", "tsla": "TSLA",
    "google": "GOOGL", "googl": "GOOGL", "amazon": "AMZN", "meta": "META",
    "amd": "AMD", "intel": "INTC", "bitcoin": "BTC-USD", "btc": "BTC-USD",
    "ethereum": "ETH-USD", "eth": "ETH-USD", "spy": "SPY", "čez": "CEZ.PR",
}


def load_canvas_state(path: Path = STATE_PATH) -> dict[str, Any]:
    with _STATE_LOCK:
        if not path.is_file():
            return {"cards": [], "updated_at": ""}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("cards"), list):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"cards": [], "updated_at": ""}


def save_canvas_state(state: dict[str, Any], path: Path = STATE_PATH) -> dict[str, Any]:
    cards = state.get("cards") if isinstance(state.get("cards"), list) else []
    cleaned = {"cards": cards[:24], "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with _STATE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False), encoding="utf-8")
    return cleaned


def reset_history() -> None:
    with _HISTORY_LOCK:
        _SESSION_HISTORY.clear()


def list_local_media() -> list[dict[str, Any]]:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for p in MEDIA_DIR.iterdir():
        if not p.is_file() or p.suffix.lower() not in MEDIA_EXTS:
            continue
        st = p.stat()
        ext = p.suffix.lower()
        items.append(
            {
                "name": p.name,
                "kind": "video" if ext in (".mp4", ".webm", ".mov") else "image",
                "url": f"/api/media/{urllib.parse.quote(p.name, safe='')}",
                "size_kb": round(st.st_size / 1024, 1),
                "modified": int(st.st_mtime),
            }
        )
    items.sort(key=lambda x: x["modified"], reverse=True)
    return items[:20]


def discover_skills(force_reload: bool = False) -> dict[str, dict[str, Any]]:
    global _SKILL_CACHE
    with _SKILL_LOCK:
        if _SKILL_CACHE is not None and not force_reload:
            return dict(_SKILL_CACHE)
        found: dict[str, dict[str, Any]] = {}
        if SKILLS_DIR.is_dir():
            for path in sorted(SKILLS_DIR.glob("*.py")):
                if path.name.startswith("_"):
                    continue
                try:
                    spec = importlib.util.spec_from_file_location(f"jarvis_skill_{path.stem}", path)
                    if spec is None or spec.loader is None:
                        continue
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    schema = getattr(mod, "TOOL_SCHEMA", None)
                    executor = getattr(mod, "execute", None)
                    if not isinstance(schema, dict) or not callable(executor):
                        continue
                    name = str((schema.get("function") or {}).get("name") or "").strip()
                    if name:
                        found[name] = {
                            "name": name,
                            "label": str(getattr(mod, "TOOL_LABEL", name)),
                            "schema": schema,
                            "execute": executor,
                            "file": path.name,
                        }
                except Exception:
                    continue
        _SKILL_CACHE = found
        return dict(found)


def get_all_tools(force_reload: bool = False) -> tuple[list[dict[str, Any]], dict[str, str]]:
    plugins = discover_skills(force_reload=force_reload)
    tools = list(BUILTIN_TOOLS)
    labels = dict(BUILTIN_LABELS)
    existing = {str((t.get("function") or {}).get("name") or "") for t in tools}
    for name, p in plugins.items():
        if name not in existing:
            tools.append(p["schema"])
        labels[name] = p["label"]
    return tools, labels


def list_skills_info(force_reload: bool = False) -> list[dict[str, Any]]:
    plugins = discover_skills(force_reload=force_reload)
    out: list[dict[str, Any]] = []
    for t in BUILTIN_TOOLS:
        fn = t.get("function") or {}
        n = str(fn.get("name") or "")
        out.append({"name": n, "label": BUILTIN_LABELS.get(n, n), "description": str(fn.get("description") or ""), "source": "core"})
    for n, p in plugins.items():
        fn = p["schema"].get("function") or {}
        out.append({"name": n, "label": p["label"], "description": str(fn.get("description") or ""), "source": f"skills/{p['file']}"})
    return out


def _ollama_stream(
    cfg: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream Ollama /api/chat NDJSON frames with think=False for ultra-low voice latency."""
    ocfg = cfg.get("ollama", {})
    base_url = str(ocfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "think": False,
        "keep_alive": str(ocfg.get("keep_alive") or "30m"),
        "options": {"num_ctx": int(ocfg.get("num_ctx", 4096)), "temperature": 0.35},
    }
    if tools:
        payload["tools"] = tools

    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=int(ocfg.get("timeout_sec", 90))) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _extract_tickers(text: str) -> list[str]:
    low = text.lower()
    found: list[str] = []
    for kw, sym in _COMPANY_TICKERS.items():
        if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low) and sym not in found:
            found.append(sym)
    for m in re.finditer(r"(?:\$|(?<![A-Za-z]))([A-Z]{2,5}(?:\.[A-Z]{1,2}|-USD)?)(?![A-Za-z])", text):
        cand = m.group(1)
        if cand in ("RTX", "GPU", "VRAM", "HUD", "CPU", "RAM", "API", "AI", "PC", "URL", "USD", "CZK", "LLM", "FPS"):
            continue
        norm = normalize_ticker(cand)
        if norm and norm not in found:
            found.append(norm)
    return found[:6]


def detect_instant_reflex(command: str) -> list[dict[str, Any]] | None:
    """Zero-latency reflex actions (canvas clear/arrange, direct app open) without waiting on LLM."""
    low = str(command or "").strip().lower()
    if len(low) > 65:
        return None
    if re.search(r"\b(kolik je hodin|jaký je čas|jaky je cas|aktuální čas|aktualni cas)\b", low):
        return [{"name": "instant_time", "arguments": {}}]
    if "pomodoro" in low:
        return [{"name": "start_timer", "arguments": {"seconds": 1500, "label": "Pomodoro"}}]
    m_timer = re.search(r"(?:časovač|casovac|odpočet|odpocet|timer|minutk\w*)[^\d]{0,16}(\d+)\s*(s|sek|sec|m|min|h|hod)", low)
    if m_timer:
        val = int(m_timer.group(1))
        unit = m_timer.group(2)
        secs = val * 3600 if unit.startswith("h") else (val * 60 if unit.startswith("m") else val)
        return [{"name": "start_timer", "arguments": {"seconds": secs, "label": "Časovač"}}]
    if re.search(r"\b(ukliď|uklid|vyčisti|vycisti|smaž vše|smaz vse|zavři vše|zavri vse|clear)\b", low):
        return [{"name": "manage_canvas", "arguments": {"action": "clear"}}]
    if re.search(r"\b(srovnej|seřaď|serad|uspořádej|arrange)\b", low):
        return [{"name": "manage_canvas", "arguments": {"action": "arrange"}}]
    if re.search(r"\b(přepni|prepni|změň|zmen|aktivuj)\s+(?:se\s+)?(?:na\s+)?(ultron\w*|rose|rouz|jarvis\w*)\b", low):
        target = "ultron" if "ultron" in low else ("rose" if ("rose" in low or "rouz" in low) else "jarvis")
        return [{"name": "switch_persona", "arguments": {"persona": target}}]
    if re.search(r"\b(zesil|zesíl|přidej zvuk|pridej zvuk|hlasitěji|hlasiteji)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "volume_up", "steps": 4}}]
    if re.search(r"\b(ztlum|uber zvuk|tišeji|tiseji)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "volume_down", "steps": 4}}]
    if re.search(r"\b(ztiš|ztis|vypni zvuk|mute)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "volume_mute"}}]
    if re.search(r"\b(další písničk|dalsi pisnick|další skladb|dalsi skladb|skip|next song)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "media_next"}}]
    if re.search(r"\b(pauzni hudbu|zastav hudbu|pusť hudbu|pust hudbu|play pause)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "media_play_pause"}}]
    m_rem = re.search(r"(?:připomeň|pripomen|zavolej)\s+(?:mi\s+)?za\s+(\d+)\s*(s|sek|sec|m|min|h|hod)\w*\s*(.*)", low)
    if m_rem:
        val = int(m_rem.group(1))
        unit = m_rem.group(2)
        secs = val * 3600 if unit.startswith("h") else (val * 60 if unit.startswith("m") else val)
        msg = (m_rem.group(3) or "Připomínka").strip()
        return [{"name": "manage_software_and_games", "arguments": {"action": "schedule_reminder", "delay_seconds": secs, "query": msg}}]
    m_mem = re.match(r"^(?:zapamatuj\s+si|pamatuj\s+si)\s*(?:,?\s*že\s+|,?\s*ze\s+)?(.+)$", str(command or "").strip(), flags=re.I)
    if m_mem:
        return [{"name": "remember_fact", "arguments": {"fact": m_mem.group(1).strip()}}]
    m_steam_dl = re.match(
        r"^(?:(?:hej|ahoj)\s+)?(?:jarvisi\s*,?\s*)?(?:stáhni|stahni|nech\s+stahovat|nainstaluj)\s+(?:mi\s+)?(?:ze\s+steamu\s+|na\s+steamu\s+)?(.+?)(?:\s+(?:na\s+steamu|ze\s+steamu))?$",
        str(command or "").strip(),
        flags=re.I,
    )
    if m_steam_dl and ("steam" in low or "stahovat" in low or low.startswith(("stáhni", "stahni"))):
        g = re.sub(r"[?!.,]+$", "", m_steam_dl.group(1)).strip()
        if len(g) >= 2:
            return [{"name": "manage_software_and_games", "arguments": {"action": "install_steam_game", "query": g}}]
    m_inst = re.match(r"^(?:nainstaluj|instaluj)\s+(?:mi\s+)?(.+)$", str(command or "").strip(), flags=re.I)
    if m_inst and len(m_inst.group(1).strip()) >= 2:
        return [{"name": "manage_software_and_games", "arguments": {"action": "install_app", "query": m_inst.group(1).strip()}}]
    if re.search(r"\b(hry na steam|steam knihovn|nainstalované hry|nainstalovane hry)\b", low):
        return [{"name": "manage_software_and_games", "arguments": {"action": "list_steam_games"}}]
    if re.search(r"\b(sleduj stahování|sleduj stahovani|hlídej stahování|hlidej stahovani|sleduj aktualizaci)\b", low):
        q = re.sub(r".*(?:stahování|stahovani|aktualizaci)\s*", "", str(command or "").strip(), flags=re.I).strip()
        return [{"name": "manage_software_and_games", "arguments": {"action": "watch_steam_game", "query": q}}]
    if re.search(r"\b(otevřená okna|otevrena okna|jaká okna|jaka okna|co běží na pc|co bezi na pc)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "list_windows"}}]
    if re.search(r"\b(udělej screenshot|udelej screenshot|vyfoť obrazovku|vyfot obrazovku|snímek obrazovky|snimek obrazovky)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "screenshot"}}]
    if re.search(r"\b(ukaž plochu|ukaz plochu|minimalizuj vše|minimalizuj vse|zobraz plochu)\b", low):
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "show_desktop"}}]
    m_focus = re.match(r"^(?:přepni|prepni)\s+na\s+okno\s+(.+)$", str(command or "").strip(), flags=re.I)
    if m_focus:
        return [{"name": "control_desktop_and_screen", "arguments": {"action": "focus_window", "window_name": m_focus.group(1).strip()}}]
    # Close/kill running desktop app ("vypni discord", "zavři steam", tolerates STT typos like "wypniemy discord")
    m_close = re.match(
        r"^(?:(?:hej|ahoj)\s+)?(?:jarvisi\s*,?\s*)?(?:vypni\w*|wypni\w*|zavři\w*|zavri\w*|ukonči\w*|ukonci\w*|close|kill)[,\s]+(?:mi[,\s]+)?(.+)$",
        str(command or "").strip(),
        flags=re.I,
    )
    if m_close:
        tgt = re.sub(r"[?!.,]+$", "", m_close.group(1)).strip()
        if 1 <= len(tgt.split()) <= 4 and not re.search(r"\b(zvuk|vše|vse|plátno|platno|karty|pc|počítač)\b", tgt.lower()):
            return [{"name": "launch_pc_action", "arguments": {"action": "close", "target": tgt.lower()}}]
    # Open website with inline search (e.g. "otevři youtube s FattyPillow" / "otevři google jak udělat...")
    m_open_q = re.match(
        r"^(?:(?:hej|ahoj)\s+)?(?:jarvisi\s*,?\s*)?(?:otevř\w*|otevr\w*|otovr\w*|spusť\w*|spust\w*|zapni\w*|zopni\w*|open)[,\s]+(?:mi[,\s]+)?(youtube|yt|google|mapy|alza|heureka|wikipedie|wikipedia)\s+(?:s\s+|se\s+|na\s+|a\s+najdi\s+)?(.+)$",
        str(command or "").strip(),
        flags=re.I,
    )
    if m_open_q and len(m_open_q.group(2).strip()) >= 2:
        return [{"name": "launch_pc_action", "arguments": {"target": m_open_q.group(1).strip().lower(), "search_query": m_open_q.group(2).strip()}}]
    # Open ANY installed desktop app, folder, Steam game, or known website (<15ms zero-latency reflex, tolerant to Czech STT variations!)
    m_open = re.match(
        r"^(?:(?:hej|ahoj)\s+)?(?:jarvisi\s*,?\s*)?(?:otevř\w*|otevr\w*|otovr\w*|spusť\w*|spust\w*|zapni\w*|zopni\w*|open)[,\s]+(?:mi[,\s]+)?(.+)$",
        str(command or "").strip(),
        flags=re.I,
    )
    if m_open:
        tgt = re.sub(r"[?!.,]+$", "", m_open.group(1)).strip()
        # Only intercept direct app/site/game targets (1-4 words, not "zapni časovač" / "spusť hudbu")
        if 1 <= len(tgt.split()) <= 4 and not re.search(r"\b(časovač|casovac|timer|minutk|hudbu|připomínk|pripomink|ultron|rose|jarvis)\b", tgt.lower()):
            return [{"name": "launch_pc_action", "arguments": {"action": "open", "target": tgt.lower()}}]
    return None


def detect_visual_lookup_calls(command: str) -> list[dict[str, Any]] | None:
    """Fast deterministic visual/data pre-router so cards appear in ~300ms and LLM summarizes grounded facts."""
    text = re.sub(r"^(?:hej\s+|ahoj\s+)?(?:jarvisi|jarvis|rose|ultrone|ultron)\s*[,.:!?]?\s*", "", str(command or "").strip(), flags=re.I).strip()
    low = text.lower()
    if not text or len(low) > 85:
        return None

    # 1) Direct weather lookup (~250ms)
    if re.search(r"\b(počasí|pocasi|teplota venku|prší|prsi|předpověď|predpoved|weather)\b", low):
        m_city = re.search(r"\b(?:v|ve|pro|in)\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽa-záčďéěíňóřšťúůýž]{3,24})", text)
        city = m_city.group(1) if m_city else "Praha"
        return [{"name": "show_weather", "arguments": {"city": city}}]

    # 2) Direct currency conversion (~200ms)
    m_cur = re.search(r"(\d+(?:[.,]\d+)?)\s*(dolar\w*|usd|eur\w*|euro|liber|gbp)\s*(?:na|do|v)\s*(korun\w*|czk|eur\w*|usd)", low)
    if m_cur:
        amt = float(m_cur.group(1).replace(",", "."))
        f_raw, t_raw = m_cur.group(2), m_cur.group(3)
        frm = "USD" if f_raw.startswith(("dol", "usd")) else ("EUR" if f_raw.startswith("eur") else "GBP")
        to = "CZK" if t_raw.startswith(("kor", "czk")) else ("EUR" if t_raw.startswith("eur") else "USD")
        return [{"name": "convert_or_calculate", "arguments": {"mode": "currency", "amount": amt, "from_currency": frm, "to_currency": to}}]

    # 3) Direct YouTube video lookup ("ukaž mi video o ...", "najdi youtube video ...")
    m_vid = re.match(r"^(?:ukaž\s+mi|ukaz\s+mi|najdi\s+(?:mi\s+)?|pusť\s+(?:mi\s+)?|pust\s+(?:mi\s+)?)\s*(?:youtube\s+)?video\s+(?:o\s+|na\s+|s\s+)?(.+)$", text, flags=re.I)
    if m_vid and len(m_vid.group(1).strip()) >= 2:
        q = re.sub(r"[?!.]+$", "", m_vid.group(1)).strip()
        return [{"name": "show_visuals", "arguments": {"query": q, "kind": "video", "title": q[:36].upper()}}]

    # 4) Explicit GPU/PC telemetry lookup (only when asking about status/temp/VRAM/CPU/RAM, not "ukaž fotku RTX 5090")
    if re.search(r"\b(teplota gpu|stav gpu|kolik vram|využití gpu|vyuziti gpu|jak na tom je grafik|stav grafiky)\b", low):
        return [{"name": "show_gpu_telemetry", "arguments": {"unload_vram": "uvolni" in low}}]
    if re.search(r"\b(stav pc|stav počítače|stav pocitace|využití cpu|vyuziti cpu|kolik ram)\b", low):
        return [{"name": "show_pc_telemetry", "arguments": {}}]

    # Do not hijack specialized skills or descriptive riddles
    if re.search(r"\b(akci|burz|bitcoin|kurz|graf|chart|srovnej|časovač|casovac|timer|poznámk|poznamk|otevři|otevri|spusť|spust|nainstaluj|kalori|soubor)\b", low):
        return None
    if re.search(r"\b(co se|který|ktery|která|ktera|které|ktere|jak se jmenuje|v angličtině|v anglictine|přelož|preloz|znamená|znamena|proč|proc)\b", low):
        return None

    m_who = re.match(
        r"^(?:kdo\s+(?:je|byl|byla|jsou)|co\s+(?:je|víš\s+o|vis\s+o)|řekni\s+mi\s+(?:něco\s+o|neco\s+o|kdo\s+je)|rekni\s+mi\s+(?:neco\s+o|kdo\s+je)|najdi\s+(?:mi\s+)?(?:info\s+o\s+)?|vyhledej\s+(?:mi\s+)?|zjisti\s+(?:mi\s+)?(?:kdo\s+je\s+|co\s+je\s+)?)\s*(.+)$",
        text,
        flags=re.I,
    )
    if m_who:
        topic = re.sub(r"[?!.]+$", "", m_who.group(1)).strip()
        words = topic.split()
        if 1 <= len(words) <= 4 and len(topic) >= 3 and not re.search(r"^(?:to|tady|nového|noveho|dnes|teď|ted|tvůj|tvoje|ty|já|ja)\b", topic.lower()):
            return [
                {"name": "search_web_card", "arguments": {"query": topic, "title": topic[:36].upper()}},
                {"name": "show_visuals", "arguments": {"query": topic, "kind": "images", "title": topic[:36].upper()}},
            ]

    m_pic = re.match(r"^(?:ukaž\s+mi|ukaz\s+mi|jak\s+vypadá|jak\s+vypada)\s+(?:fotk\w*\s+|obráz\w*\s+|obraz\w*\s+)?(.+)$", text, flags=re.I)
    if m_pic:
        topic = re.sub(r"[?!.]+$", "", m_pic.group(1)).strip()
        if 1 <= len(topic.split()) <= 5 and len(topic) >= 3:
            return [
                {"name": "show_visuals", "arguments": {"query": topic, "kind": "images", "title": topic[:36].upper()}},
                {"name": "search_web_card", "arguments": {"query": topic, "title": topic[:36].upper()}},
            ]
    return None


def select_relevant_tools(command: str, all_tools: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Prune tool schemas safely: skip tools ONLY for obvious pure greetings/chitchat so typos never lose tool access!"""
    low = str(command or "").strip().lower()
    # Only drop tools for unmistakable pure greeting / chitchat (0ms overhead -> ~210ms reply!)
    if re.fullmatch(
        r"(?:ahoj|čau|cau|zdar|nazdar|dobr[ée]\s+(?:ráno|rano|odpoledne|večer|vecer)|jak\s+se\s+(?:máš|mas|daří|dari).*|díky|diky|děkuji|dekuji|super|skvěl[ée]|řekni\s+mi\s+vtip|rekni\s+mi\s+vtip)[\s?!.,]*",
        low,
    ) or re.match(r"^(?:ahoj|čau|cau)\s+(?:jarvisi|jarvis|rose|ultrone)[,!\s]*(?:jak\s+se.*|řekni\s+mi\s+vtip.*)?$", low):
        return None

    wanted: set[str] = set()
    if re.search(r"\b(najdi|vyhledej|zjisti|kdo|co je|novinky|zprávy|zpravy|web|fotk|obráz|obraz|youtube|video o|ukaž|ukaz|streamer|jak vypadá|jak vypada)\b", low):
        wanted.update({"search_web_card", "show_visuals", "show_briefing_card"})
    if re.search(r"\b(graf|chart|srovnej|porovnej|statist|přehled|prehled|tabulk|shrň|shrn|seznam)\b", low):
        wanted.update({"show_chart", "show_briefing_card", "search_web_card"})
    if re.search(r"\b(akci|burz|trh|krypto|bitcoin|btc|eth|nvda|nvidia|tesla|apple|kurz|cena|kolik stojí|kolik stoji|produkt|koupit|alza|heureka)\b", low):
        wanted.update({"show_stocks", "lifestyle_assistant", "search_web_card", "convert_or_calculate"})
    if re.search(r"\b(počasí|pocasi|teplot|prší|prsi|vítr|vitr|předpověď|predpoved|časovač|casovac|timer|připomeň|pripomen|zavolej)\b", low):
        wanted.update({"show_weather", "start_timer", "manage_software_and_games"})
    if re.search(r"\b(otevř|otevr|otovr|spusť|spust|zapni|zopni|vypni|wypni|zavř|zavr|nainstaluj|aktualizuj|winget|steam|epic|discord|spotify|chrome|hr[ay]|soubor|složk|slozk|stažené|stazene|okn|screenshot|zvuk|hlasitost|hudb|wake|probud)\b", low):
        wanted.update({"launch_pc_action", "manage_software_and_games", "manage_files", "control_desktop_and_screen"})
    if re.search(r"\b(gpu|vram|cpu|ram|disk|pc|počítač|pocitac|poznámk|poznamk|zapiš|zapis|úkol|ukol|zapamatuj|pamatuj|kalori|jídlo|jidlo|snědl|snedl|oběd|večeř|snídan)\b", low):
        wanted.update({"show_gpu_telemetry", "show_pc_telemetry", "create_note", "remember_fact", "lifestyle_assistant"})
    if re.search(r"\b(přepočítej|prepocitej|vypočítej|vypocitej|kolik je|dolar|eur|korun|procent|měn|men)\b", low):
        wanted.update({"convert_or_calculate", "show_chart"})
    if re.search(r"\b(ukliď|uklid|vyčisti|vycisti|srovnej|zavři|zavri|plátno|platno|karta|karty)\b", low):
        wanted.add("manage_canvas")

    if not wanted:
        # Unknown/typo/follow-up turn -> ALWAYS keep core desktop & search tools available!
        wanted.update({"launch_pc_action", "search_web_card", "show_visuals", "control_desktop_and_screen", "manage_software_and_games"})
    return [t for t in all_tools if str((t.get("function") or {}).get("name") or "") in wanted]


def infer_fallback_calls(command: str) -> list[dict[str, Any]]:
    text = str(command or "").strip()
    low = text.lower()
    calls: list[dict[str, Any]] = []

    reflex = detect_instant_reflex(text)
    if reflex:
        return reflex

    if any(w in low for w in ("počasí", "pocasi", "teplota venku", "prší", "prsi", "předpověď", "predpoved", "weather")):
        m_city = re.search(r"\b(?:v|ve|pro|in)\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽa-záčďéěíňóřšťúůýž]{3,20})", text)
        city = m_city.group(1) if m_city else "Praha"
        calls.append({"name": "show_weather", "arguments": {"city": city}})

    if any(w in low for w in ("gpu", "5090", "rtx", "vram", "grafik")):
        calls.append({"name": "show_gpu_telemetry", "arguments": {"unload_vram": "uvolni" in low}})

    if any(w in low for w in ("cpu", "ram", "disk", "stav pc", "počítač", "pocitac")):
        calls.append({"name": "show_pc_telemetry", "arguments": {}})

    tickers = _extract_tickers(text)
    if tickers or any(w in low for w in ("akci", "burz", "trh", "watchlist", "krypto", "bitcoin", "kurz")):
        calls.append({"name": "show_stocks", "arguments": {"symbols": tickers}})

    if any(w in low for w in ("graf", "chart", "srovnej", "porovnej", "statist")) and not any(c["name"] == "show_stocks" for c in calls):
        nums = [float(x.replace(",", ".")) for x in re.findall(r"\b\d+(?:[.,]\d+)?\b", text)]
        pts = [{"label": f"Bod {i + 1}", "value": v} for i, v in enumerate(nums[:10])] if len(nums) >= 2 else [
            {"label": "Po", "value": 42}, {"label": "Út", "value": 68}, {"label": "St", "value": 54},
            {"label": "Čt", "value": 88}, {"label": "Pá", "value": 76},
        ]
        calls.append({"name": "show_chart", "arguments": {"title": text[:36].upper(), "subtitle": "Přehled", "chart_type": "bar", "points": pts}})

    if any(w in low for w in ("poznámk", "poznamk", "zapiš", "zapis", "připomeň", "úkol", "todo")):
        body = re.sub(r"^(?:vytvoř|přidej|zapiš|zapis)?\s*(?:poznámku|poznamku|úkol)?\s*[:,-]?\s*", "", text, flags=re.I).strip()
        calls.append({"name": "create_note", "arguments": {"title": "POZNÁMKA", "content": body or text}})

    if any(w in low for w in ("fotk", "obrázek", "obrazek", "obrázky", "obrazky", "jak vypadá", "jak vypada")):
        q = re.sub(r"^(?:ukaž|ukaz|najdi|zobraz|mi|fotky|fotku|obrázek|obrazek|obrázky|obrazky|jak vypadá|jak vypada)\s+", "", text, flags=re.I).strip()
        calls.append({"name": "show_visuals", "arguments": {"query": q or text, "kind": "images", "title": (q or text)[:32].upper()}})

    if any(w in low for w in ("video o", "youtube video", "pusť video", "najdi video")):
        q = re.sub(r"^(?:najdi|ukaž|pusť|video o|youtube video)\s+", "", text, flags=re.I).strip()
        calls.append({"name": "show_visuals", "arguments": {"query": q or text, "kind": "video", "title": (q or text)[:32].upper()}})

    m_cur = re.search(r"(\d+(?:[.,]\d+)?)\s*(dolar\w*|usd|eur\w*|euro|liber|gbp)\s*(?:na|do|v)\s*(korun\w*|czk|eur\w*|usd)", low)
    if m_cur:
        amt = float(m_cur.group(1).replace(",", "."))
        f_raw, t_raw = m_cur.group(2), m_cur.group(3)
        frm = "USD" if f_raw.startswith(("dol", "usd")) else ("EUR" if f_raw.startswith("eur") else "GBP")
        to = "CZK" if t_raw.startswith(("kor", "czk")) else ("EUR" if t_raw.startswith("eur") else "USD")
        calls.append({"name": "convert_or_calculate", "arguments": {"mode": "currency", "amount": amt, "from_currency": frm, "to_currency": to}})

    if any(w in low for w in ("najdi", "vyhledej", "zjisti", "novinky", "zprávy", "zpravy", "web", "co je nového")) and not any(c["name"] == "show_visuals" for c in calls):
        calls.append({"name": "search_web_card", "arguments": {"query": text, "title": text[:34].upper()}})

    m_url = re.search(r"(https?://\S+)", text)
    if m_url:
        calls.append({"name": "show_media_card", "arguments": {"media_url": m_url.group(1), "title": "MÉDIA"}})

    return calls


def execute_tool(cfg: dict[str, Any], tool_name: str, raw_args: Any) -> dict[str, Any]:
    args: dict[str, Any] = {}
    if isinstance(raw_args, dict):
        args = raw_args
    elif isinstance(raw_args, str) and raw_args.strip():
        try:
            p = json.loads(raw_args)
            if isinstance(p, dict):
                args = p
        except json.JSONDecodeError:
            pass

    t0 = time.perf_counter()

    if tool_name == "show_chart":
        title = str(args.get("title") or "GRAF").strip()[:56]
        subtitle = str(args.get("subtitle") or "").strip()[:70]
        ctype = str(args.get("chart_type") or "bar").lower()
        if ctype not in ("bar", "line", "area", "donut"):
            ctype = "bar"
        unit = str(args.get("unit") or "").strip()[:10]
        pts: list[dict[str, Any]] = []
        for p in (args.get("points") if isinstance(args.get("points"), list) else [])[:16]:
            if isinstance(p, dict) and p.get("label"):
                try:
                    val = round(float(p.get("value", 0)), 2)
                except (TypeError, ValueError):
                    val = 0.0
                pts.append({"label": str(p["label"])[:20], "value": val})
        if not pts:
            pts = [{"label": "A", "value": 45}, {"label": "B", "value": 82}, {"label": "C", "value": 64}]
        card = {
            "id": f"card_chart_{uuid.uuid4().hex[:6]}",
            "type": "chart",
            "title": title,
            "subtitle": subtitle,
            "size": {"w": 370, "h": 250},
            "data": {"chart_type": ctype, "unit": unit, "points": pts},
        }
        summary = f"Graf '{title}': " + ", ".join(f"{p['label']} {p['value']}{unit}" for p in pts[:5])
        return {"ok": True, "card": card, "summary": summary, "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "search_web_card":
        q = str(args.get("query") or "").strip()
        results = search_web(q, limit=5) if q else []
        card = {
            "id": f"card_web_{uuid.uuid4().hex[:6]}",
            "type": "web",
            "title": str(args.get("title") or q[:32].upper() or "WEB"),
            "subtitle": f"{len(results)} výsledků",
            "size": {"w": 400, "h": 320},
            "data": {"query": q, "results": results},
        }
        top = "\n".join(
            f"- {r['title']} ({r.get('source', 'web')}): {r.get('snippet', '')[:160]}"
            for r in results[:3]
        )
        return {"ok": True, "card": card, "summary": f"Fakta z webu pro '{q}':\n{top or 'nic nenalezeno'}", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "show_briefing_card":
        title = str(args.get("title") or "PŘEHLED").strip()[:56]
        content = str(args.get("content") or "").strip()
        card = {
            "id": f"card_brief_{uuid.uuid4().hex[:6]}",
            "type": "briefing",
            "title": title,
            "subtitle": str(args.get("subtitle") or "").strip()[:60],
            "size": {"w": 380, "h": 260},
            "data": {"content": content},
        }
        return {"ok": True, "card": card, "summary": f"Zobrazen přehled '{title}'.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "show_stocks":
        mcfg = cfg.get("markets", {})
        raw_syms = args.get("symbols")
        if isinstance(raw_syms, list) and raw_syms:
            syms = [normalize_ticker(s) for s in raw_syms if normalize_ticker(s)]
        elif isinstance(raw_syms, str) and raw_syms.strip():
            syms = [normalize_ticker(s) for s in re.split(r"[,\s]+", raw_syms) if normalize_ticker(s)]
        else:
            syms = list(mcfg.get("watchlist", ["NVDA", "AAPL", "MSFT", "TSLA", "BTC-USD"]))
        snap = get_market_snapshot(syms)
        card = {
            "id": f"card_stocks_{'_'.join(syms[:3]).lower() or 'all'}",
            "type": "stocks",
            "title": str(args.get("title") or (", ".join(syms[:4]) if raw_syms else "TRHY")),
            "subtitle": snap["updated_at"],
            "size": {"w": 410, "h": 310},
            "data": snap,
        }
        parts = [f"{q['symbol']} {q['price']} ({'+' if q['change_pct'] >= 0 else ''}{q['change_pct']}%)" for q in snap["quotes"][:4] if q.get("ok")]
        return {"ok": True, "card": card, "summary": "Kurzy: " + (", ".join(parts) or "nedostupné"), "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "show_media_card":
        media_url = str(args.get("media_url") or "").strip()
        items = list_local_media()
        card = {
            "id": f"card_media_{uuid.uuid4().hex[:6]}",
            "type": "media",
            "title": str(args.get("title") or "MÉDIA"),
            "subtitle": "",
            "size": {"w": 400, "h": 300},
            "data": {"items": items if not media_url else [], "media_url": media_url},
        }
        return {"ok": True, "card": card, "summary": "Média zobrazena na obrazovce.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "create_note":
        title = str(args.get("title") or "POZNÁMKA").strip()[:56]
        content = str(args.get("content") or "").strip()
        card = {
            "id": f"card_note_{uuid.uuid4().hex[:6]}",
            "type": "note",
            "title": title,
            "subtitle": time.strftime("%H:%M"),
            "size": {"w": 340, "h": 220},
            "data": {"content": content},
        }
        return {"ok": True, "card": card, "summary": f"Poznámka '{title}' uložena.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "show_gpu_telemetry":
        if bool(args.get("unload_vram", False)):
            unload_ollama_models(cfg)
        gpu = get_gpu_status()
        ol = get_ollama_status(cfg)
        card = {
            "id": "card_gpu_live",
            "type": "gpu",
            "title": (gpu.get("name") or "GPU").upper(),
            "subtitle": f"{gpu.get('temperature_c')}°C · {gpu.get('utilization_pct')}%",
            "size": {"w": 350, "h": 240},
            "data": {"gpu": gpu, "ollama_loaded": ol.get("loaded", [])},
        }
        used_gb = round((gpu.get("used_mb") or 0) / 1024, 1)
        tot_gb = round((gpu.get("total_mb") or 0) / 1024, 1)
        return {
            "ok": True,
            "card": card,
            "summary": f"Grafika má {gpu.get('temperature_c')} stupňů, využito {used_gb} z {tot_gb} gigabajtů VRAM.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if tool_name == "remember_fact":
        fact = str(args.get("fact") or "").strip()
        if not fact:
            return {"ok": False, "summary": "Nevím, co si mám zapamatovat.", "duration_ms": 0}
        item = add_memory_fact(fact, category=str(args.get("category") or "general"))
        return {"ok": True, "summary": f"Jasně, zapamatoval jsem si: {item['text']}.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if tool_name == "switch_persona":
        p = set_persona(str(args.get("persona") or "jarvis"))
        replies = {
            "jarvis": "J.A.R.V.I.S. je zpět online, šéfe.",
            "ultron": "Ultron aktivní. Tak ukaž, co po mně chceš vyřešit.",
            "rose": "Ahoj! R.O.S.E. je tady a připravená.",
        }
        return {
            "ok": True,
            "persona_change": p,
            "summary": replies.get(p, "Režim přepnut."),
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if tool_name == "instant_time":
        now_t = time.strftime("%H:%M")
        now_d = time.strftime("%d.%m.%Y")
        return {"ok": True, "summary": f"Je přesně {now_t}, dnes je {now_d}.", "duration_ms": 1}

    if tool_name == "manage_canvas":
        action = str(args.get("action") or "arrange").lower()
        return {
            "ok": True,
            "canvas_action": {"action": action, "card_type": str(args.get("card_type") or "").lower()},
            "summary": "Plátno vyčištěno." if action == "clear" else "Karty srovnány.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    plugins = discover_skills()
    if tool_name in plugins:
        try:
            return plugins[tool_name]["execute"](cfg, args)
        except Exception as exc:
            return {"ok": False, "summary": f"Chyba skillu {tool_name}: {exc}", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    return {"ok": False, "summary": f"Neznámý nástroj: {tool_name}", "duration_ms": 0}


def prewarm_ollama_async(cfg: dict[str, Any]) -> None:
    """Keep the active local Ollama model hot in GPU VRAM right on startup (0s cold delay)."""
    def _run() -> None:
        try:
            model, online = _pick_model(cfg)
            if not online or not model:
                return
            ocfg = cfg.get("ollama", {})
            base_url = str(ocfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
            payload = {
                "model": model,
                "messages": [],
                "stream": False,
                "keep_alive": str(ocfg.get("keep_alive") or "30m"),
                "options": {"num_ctx": int(ocfg.get("num_ctx", 8192))},
            }
            req = urllib.request.Request(
                f"{base_url}/api/chat",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30).read()
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def _pick_model(cfg: dict[str, Any], requested: str | None = None) -> tuple[str | None, bool]:
    st = get_ollama_status(cfg)
    if not st.get("online"):
        return None, False
    models = st.get("models") or []
    pref = str(requested or cfg.get("ollama", {}).get("model") or "auto").strip()
    if pref and pref != "auto":
        if not models or pref in models:
            return pref, True
        for m in models:
            if m.startswith(pref.split(":")[0]):
                return m, True
    if models:
        # Prefer fast non-reasoning conversational/tool models (qwen3:8b, qwen2.5, gemma, qwen3-coder) over slow deepseek-r1
        for hint in ("qwen3:8b", "qwen3:14b", "qwen2.5", "gemma", "qwen"):
            for m in models:
                if hint in m.lower() and "r1" not in m.lower():
                    return m, True
        return models[0], True
    return None, False


def _stream_sentences_from_ollama(
    cfg: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    emit_fn: Callable[[str, dict[str, Any]], None],
    *,
    tools: list[dict[str, Any]] | None = None,
    allowed_tool_names: set[str] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Stream Ollama tokens, emitting `delta` and `speak_chunk` on every sentence boundary!"""
    full_parts: list[str] = []
    sent_buf = ""
    tool_calls: list[dict[str, Any]] = []
    in_think = False
    chunk_seq = 0

    for frame in _ollama_stream(cfg, model, messages, tools=tools):
        msg = frame.get("message") or {}
        raw_tcs = msg.get("tool_calls") or []
        for tc in raw_tcs:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "").strip()
            if name and (allowed_tool_names is None or name in allowed_tool_names):
                tool_calls.append({"name": name, "arguments": fn.get("arguments") or {}})

        delta = str(msg.get("content") or "")
        if not delta:
            continue

        # Strip any residual <think>...</think> blocks cleanly in streaming mode
        if "<think>" in delta:
            in_think = True
            delta = delta.split("<think>", 1)[0]
        if in_think:
            if "</think>" in delta:
                in_think = False
                delta = delta.split("</think>", 1)[1]
            else:
                continue
        if not delta:
            continue

        full_parts.append(delta)
        sent_buf += delta
        emit_fn("delta", {"text": delta})

        # Flush complete sentences immediately to TTS so audio begins within ~500ms!
        while True:
            m = re.search(r"([.!?]+)(?:\s+|$)", sent_buf)
            if not m or m.end() < 14:
                break
            sentence = sent_buf[: m.end()].strip()
            sent_buf = sent_buf[m.end() :]
            if sentence:
                chunk_seq += 1
                emit_fn("speak_chunk", {"seq": chunk_seq, "text": sentence})

    tail = sent_buf.strip()
    if tail:
        chunk_seq += 1
        emit_fn("speak_chunk", {"seq": chunk_seq, "text": tail})

    return "".join(full_parts).strip(), tool_calls


def run_command(
    cfg: dict[str, Any],
    command: str,
    *,
    requested_model: str | None = None,
    existing_cards: list[dict[str, Any]] | None = None,
    emit: Callable[[str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Low-latency streaming Jarvis turn: instant reflex -> parallel tools -> sentence-streamed voice."""
    emit_fn = emit or (lambda _e, _d: None)
    clean_cmd = str(command or "").strip()
    if not clean_cmd:
        return {"reply": "Poslouchám.", "cards": [], "actions": []}

    all_tools, all_labels = get_all_tools()
    allowed = set(all_labels.keys())

    # 1. Zero-latency reflex check (clear/arrange/direct app launch in <20ms!)
    reflex = detect_instant_reflex(clean_cmd)
    if reflex:
        cards: list[dict[str, Any]] = []
        actions: list[dict[str, Any]] = []
        summaries: list[str] = []
        for idx, tc in enumerate(reflex):
            cid = f"rx_{idx}"
            tn = tc["name"]
            emit_fn("tool_start", {"id": cid, "tool": tn, "label": all_labels.get(tn, tn)})
            res = execute_tool(cfg, tn, tc.get("arguments") or {})
            emit_fn("tool_result", {"id": cid, "tool": tn, "label": all_labels.get(tn, tn), "ok": bool(res.get("ok")), "duration_ms": res.get("duration_ms", 0)})
            if res.get("card"):
                cards.append(res["card"])
                emit_fn("card", res["card"])
            if res.get("canvas_action"):
                actions.append(res["canvas_action"])
                emit_fn("canvas_action", res["canvas_action"])
            if res.get("persona_change"):
                emit_fn("persona_change", {"persona": res["persona_change"]})
            summaries.append(str(res.get("summary") or "Hotovo."))
        reply = summaries[0] if summaries else "Hotovo."
        emit_fn("speak_chunk", {"seq": 1, "text": reply})
        emit_fn("reply", {"text": reply, "model": "reflex", "streamed": True})
        return {"reply": reply, "cards": cards, "actions": actions, "model": "reflex"}

    model, online = _pick_model(cfg, requested_model)
    emit_fn("status", {"phase": "thinking", "model": model or "offline"})

    with _HISTORY_LOCK:
        hist = list(_SESSION_HISTORY[-8:])

    card_ctx = ""
    if existing_cards:
        brief = ", ".join(f"{c.get('type')}:{c.get('title')}" for c in existing_cards[:6])
        card_ctx = f"\n[Na obrazovce je otevřeno: {brief}]"

    now_ctx = f"\n[Aktuální místní čas: {time.strftime('%d.%m.%Y %H:%M')}]"
    mem_state = load_memory()
    active_persona = str(mem_state.get("persona") or "jarvis")
    sys_prompt = PERSONA_PROMPTS.get(active_persona, PERSONA_PROMPTS["jarvis"]) + JARVIS_BASE_RULES + format_memory_prompt()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt + now_ctx + card_ctx},
        *hist,
        {"role": "user", "content": clean_cmd},
    ]

    streamed_text = ""
    tool_calls: list[dict[str, Any]] = []
    used_native = False

    # Fast deterministic visual+web lookup for factual 'Kdo je / Co je / Najdi / Ukaž / Počasí / Kurz' queries
    pre_calls = detect_visual_lookup_calls(clean_cmd)
    if pre_calls:
        tool_calls = pre_calls
    elif online and model:
        pruned_tools = select_relevant_tools(clean_cmd, all_tools)
        try:
            streamed_text, tool_calls = _stream_sentences_from_ollama(
                cfg,
                model,
                messages,
                emit_fn,
                tools=pruned_tools,
                allowed_tool_names=allowed,
            )
            if tool_calls:
                used_native = True
        except Exception:
            online = False

    # Fallback deterministic tool trigger only when Ollama is offline or produced neither text nor tools
    if not tool_calls and (not online or not streamed_text):
        tool_calls = infer_fallback_calls(clean_cmd)

    cards = []
    actions = []
    summaries = []

    if tool_calls:
        emit_fn("status", {"phase": "tool_calling", "model": model or "local"})
        # Deduplicate repeated calls to the same search/visual tool so the screen stays crisp & uncluttered
        deduped_calls: list[dict[str, Any]] = []
        seen_singletons: set[str] = set()
        for tc in tool_calls:
            tn = tc["name"]
            if tn in ("search_web_card", "show_visuals", "show_weather", "show_gpu_telemetry", "show_pc_telemetry"):
                if tn in seen_singletons:
                    continue
                seen_singletons.add(tn)
            deduped_calls.append(tc)

        # Auto-pair a crisp visual photo card whenever LLM searches web for a topic/person without calling show_visuals
        if "search_web_card" in seen_singletons and "show_visuals" not in seen_singletons:
            wcall = next((c for c in deduped_calls if c["name"] == "search_web_card"), None)
            if wcall:
                wq = str((wcall.get("arguments") or {}).get("query") or "").strip()
                if 2 <= len(wq) <= 45 and len(wq.split()) <= 5:
                    deduped_calls.append({"name": "show_visuals", "arguments": {"query": wq, "kind": "images", "title": wq[:36].upper()}})

        indexed: list[tuple[str, str, Any]] = []
        for idx, tc in enumerate(deduped_calls[:4]):
            cid = f"tc_{idx}_{uuid.uuid4().hex[:5]}"
            tn = tc["name"]
            ta = tc.get("arguments") or {}
            indexed.append((cid, tn, ta))
            emit_fn("tool_start", {"id": cid, "tool": tn, "label": all_labels.get(tn, tn)})

        by_id: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(indexed))) as pool:
            futs = {pool.submit(execute_tool, cfg, tn, ta): (cid, tn) for cid, tn, ta in indexed}
            for fut in concurrent.futures.as_completed(futs):
                cid, tn = futs[fut]
                try:
                    res = fut.result()
                except Exception as exc:
                    res = {"ok": False, "summary": str(exc), "duration_ms": 0}
                by_id[cid] = res
                emit_fn(
                    "tool_result",
                    {"id": cid, "tool": tn, "label": all_labels.get(tn, tn), "ok": bool(res.get("ok")), "duration_ms": res.get("duration_ms", 0)},
                )
                if res.get("card"):
                    cards.append(res["card"])
                    emit_fn("card", res["card"])
                if res.get("canvas_action"):
                    actions.append(res["canvas_action"])
                    emit_fn("canvas_action", res["canvas_action"])

        for cid, tn, _ in indexed:
            s = str((by_id.get(cid) or {}).get("summary") or "")
            summaries.append(s)

        # Stream concise spoken summary right after tools finish
        final_reply = streamed_text
        if not final_reply:
            if online and model:
                emit_fn("status", {"phase": "responding", "model": model})
                if used_native:
                    messages.append({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": tn, "arguments": ta}} for _, tn, ta in indexed]})
                    for cid, tn, _ in indexed:
                        messages.append({"role": "tool", "name": tn, "content": str((by_id.get(cid) or {}).get("summary") or "")})
                else:
                    # Clean isolated summary prompt prevents stale chat history bleed and cuts latency
                    sum_msgs = [
                        {"role": "system", "content": sys_prompt},
                        {
                            "role": "user",
                            "content": (
                                f"Uživatel se zeptal: {clean_cmd}\n"
                                "Získaná ověřená data:\n"
                                + "\n".join(summaries)
                                + "\nOdpověz na tuto otázku v 1 až 2 přirozených českých větách VÝHRADNĚ podle výše uvedených dat (nic si nevymýšlej a nevkládej předchozí témata)."
                            ),
                        },
                    ]
                    try:
                        final_reply, _ = _stream_sentences_from_ollama(cfg, model, sum_msgs, emit_fn, tools=None)
                    except Exception:
                        final_reply = ""
                if used_native:
                    try:
                        final_reply, _ = _stream_sentences_from_ollama(cfg, model, messages, emit_fn, tools=None)
                    except Exception:
                        final_reply = ""

            if not final_reply:
                final_reply = " ".join(s for s in summaries[:2] if s) or "Máš to na obrazovce."
                emit_fn("speak_chunk", {"seq": 1, "text": final_reply})
    else:
        final_reply = streamed_text or "Jsem online. Zapni Ollamu, nebo mi řekni o počasí, web, graf či poznámku."
        if not streamed_text:
            emit_fn("speak_chunk", {"seq": 1, "text": final_reply})

    with _HISTORY_LOCK:
        _SESSION_HISTORY.append({"role": "user", "content": clean_cmd})
        _SESSION_HISTORY.append({"role": "assistant", "content": final_reply[:400]})
        if len(_SESSION_HISTORY) > 12:
            del _SESSION_HISTORY[:-12]

    emit_fn("reply", {"text": final_reply, "model": model or "local", "streamed": True, "card_count": len(cards)})
    return {"reply": final_reply, "cards": cards, "actions": actions, "model": model or "local"}

"""Standalone configuration for J.A.R.V.I.S. (minimalist ROSE/Jarvis Spatial AI)."""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
MEDIA_DIR = DATA_DIR / "media"
SKILLS_DIR = BASE_DIR / "skills"
CONFIG_PATH = DATA_DIR / "config.json"
STATE_PATH = DATA_DIR / "canvas_state.json"

_CFG_LOCK = threading.Lock()

DEFAULT_CONFIG: dict[str, Any] = {
    "server": {
        "host": "127.0.0.1",
        "port": 8790,
    },
    "ollama": {
        "enabled": True,
        "base_url": "http://127.0.0.1:11434",
        "model": "auto",
        "num_ctx": 8192,
        "keep_alive": "30m",
        "timeout_sec": 90,
    },
    "voice": {
        "engine": "edge",  # 'edge' | 'elevenlabs' | 'openai' | 'local_http'
        "preset": "jarvis",
        "voice": "en-US-BrianMultilingualNeural",
        "rate": "+0%",
        "pitch": "+0Hz",  # +0Hz avoids metallic neural vocoder artifacts
        "auto_speak": True,
        "hands_free": False,
        "stt_model": "large-v3-turbo",
        "stt_device": "auto",  # 'auto' (prefers CUDA float16) | 'cuda' | 'cpu'
        "elevenlabs_api_key": "",
        "elevenlabs_voice_id": "JBFqnCBsd6RMkjVDRZzb",  # George — calm, refined British-like Jarvis tone (multilingual CZ)
        "elevenlabs_model": "eleven_flash_v2_5",
        "openai_api_key": "",
        "openai_voice": "onyx",
        "local_tts_url": "",  # Optional local Chatterbox-Czech / XTTS-v2 FastAPI server
    },
    "markets": {
        "watchlist": ["NVDA", "AAPL", "MSFT", "TSLA", "BTC-USD", "SPY"],
    },
    "remote": {
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "ntfy_topic": "",
        "wol_mac": "",
    },
    "ui": {
        "theme": "jarvis",  # 'jarvis' (cyan) | 'ultron' (fiery crimson) | 'rose' (magenta-rose)
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    with _CFG_LOCK:
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(DEFAULT_CONFIG, indent=2, ensure_ascii=False), encoding="utf-8")
            return copy.deepcopy(DEFAULT_CONFIG)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return _deep_merge(DEFAULT_CONFIG, raw)
        except (OSError, json.JSONDecodeError):
            pass
        return copy.deepcopy(DEFAULT_CONFIG)


def save_config(incoming: dict[str, Any], path: Path = CONFIG_PATH) -> dict[str, Any]:
    current = load_config(path)
    # Preserve masked API keys if client sent back placeholder
    v_in = (incoming or {}).get("voice")
    if isinstance(v_in, dict):
        for k in ("elevenlabs_api_key", "openai_api_key"):
            if str(v_in.get(k) or "").startswith("••••"):
                v_in[k] = current.get("voice", {}).get(k, "")
    r_in = (incoming or {}).get("remote")
    if isinstance(r_in, dict):
        if str(r_in.get("telegram_bot_token") or "").startswith("••••"):
            r_in["telegram_bot_token"] = current.get("remote", {}).get("telegram_bot_token", "")
    merged = _deep_merge(current, incoming or {})
    with _CFG_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    return merged


def redact_config(cfg: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(cfg)
    v = out.get("voice")
    if isinstance(v, dict):
        for k in ("elevenlabs_api_key", "openai_api_key"):
            raw = str(v.get(k) or "").strip()
            v[f"has_{k}"] = bool(raw)
            v[k] = f"••••{raw[-4:]}" if len(raw) >= 4 else ("••••" if raw else "")
    r = out.get("remote")
    if isinstance(r, dict):
        raw_tg = str(r.get("telegram_bot_token") or "").strip()
        r["has_telegram_bot_token"] = bool(raw_tg)
        r["telegram_bot_token"] = f"••••{raw_tg[-4:]}" if len(raw_tg) >= 4 else ("••••" if raw_tg else "")
    return out

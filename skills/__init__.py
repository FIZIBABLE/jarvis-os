"""Modular Kickflip / J-boy style skills directory for J.A.R.V.I.S. OS.

Any `.py` file dropped here exposing:
- `TOOL_SCHEMA`: dict (Ollama / OpenAI function schema)
- `TOOL_LABEL`: str (short Czech HUD announcement pill label)
- `execute(cfg: dict, args: dict) -> dict` returning `{ok, card?, canvas_action?, summary, duration_ms}`
is automatically discovered and made available to Jarvis!
"""

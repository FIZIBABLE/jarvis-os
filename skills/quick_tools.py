"""Skill: Instant Zero-API-Key Currency Converter & Clean Calculation KPI Card."""

from __future__ import annotations

import ast
import json
import operator
import time
import urllib.request
import uuid
from typing import Any

TOOL_LABEL = "Převodník & Výpočet"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "convert_or_calculate",
        "description": (
            "Převede měnu pomocí živého kurzu (např. USD → CZK, EUR → CZK, GBP → CZK) "
            "nebo bezpečně vypočítá matematický výraz a zobrazí čistou KPI kartu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["currency", "math"]},
                "amount": {"type": "number", "description": "Částka pro převod měny."},
                "from_currency": {"type": "string", "description": "Zdrojová měna (USD, EUR, CZK, GBP, JPY…)."},
                "to_currency": {"type": "string", "description": "Cílová měna (výchozí CZK)."},
                "expression": {"type": "string", "description": "Matematický výraz, např. '4500 * 0.18'."},
                "label": {"type": "string"},
            },
            "required": ["mode"],
        },
    },
}

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
}


def _safe_eval(expr: str) -> float:
    node = ast.parse(expr.replace(",", ".").replace("^", "**"), mode="eval").body

    def _ev(n: ast.AST) -> float:
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return float(_OPS[type(n.op)](_ev(n.operand)))
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return float(_OPS[type(n.op)](_ev(n.left), _ev(n.right)))
        raise ValueError("Nepodporovaný výraz")

    return _ev(node)


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    mode = str(args.get("mode") or "math").lower()

    if mode == "currency":
        try:
            amt = float(args.get("amount", 1))
        except (TypeError, ValueError):
            amt = 1.0
        frm = str(args.get("from_currency") or "USD").upper()[:3]
        to = str(args.get("to_currency") or "CZK").upper()[:3]
        try:
            url = f"https://api.frankfurter.app/latest?amount={amt}&from={frm}&to={to}"
            req = urllib.request.Request(url, headers={"User-Agent": "JarvisOS/2.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            val = round(float((data.get("rates") or {}).get(to, 0)), 2)
            rate = round(val / amt, 4) if amt else 0.0
            card = {
                "id": f"card_kpi_{uuid.uuid4().hex[:6]}",
                "type": "kpi",
                "title": f"{frm} → {to}",
                "subtitle": f"Kurz ECB · 1 {frm} = {rate} {to}",
                "size": {"w": 310, "h": 175},
                "data": {"big": f"{val:,.2f} {to}".replace(",", " "), "detail": f"{amt:g} {frm}"},
            }
            return {
                "ok": True,
                "card": card,
                "summary": f"{amt:g} {frm} je zhruba {val:.2f} {to}.",
                "duration_ms": round((time.perf_counter() - t0) * 1000),
            }
        except Exception as exc:
            return {"ok": False, "summary": f"Kurz {frm} na {to} se nepodařilo načíst: {exc}", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    expr = str(args.get("expression") or "").strip()
    try:
        res = _safe_eval(expr)
        pretty = f"{res:,.4f}".rstrip("0").rstrip(".").replace(",", " ")
        card = {
            "id": f"card_kpi_{uuid.uuid4().hex[:6]}",
            "type": "kpi",
            "title": str(args.get("label") or "VÝPOČET").upper(),
            "subtitle": expr,
            "size": {"w": 300, "h": 170},
            "data": {"big": pretty, "detail": expr},
        }
        return {"ok": True, "card": card, "summary": f"Výsledek je {pretty}.", "duration_ms": round((time.perf_counter() - t0) * 1000)}
    except Exception as exc:
        return {"ok": False, "summary": f"Výraz '{expr}' neumím spočítat: {exc}", "duration_ms": round((time.perf_counter() - t0) * 1000)}

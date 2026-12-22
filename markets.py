"""Zero-API-key live stock/crypto quotes (Yahoo Finance) and RSS financial news."""

from __future__ import annotations

import concurrent.futures
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"
CACHE_TTL_SEC = 180
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, float, Any]] = {}


def _cache_get(key: str, force: bool = False) -> Any | None:
    if force:
        return None
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and time.time() - entry[0] < entry[1]:
            return entry[2]
    return None


def _cache_set(key: str, data: Any, ttl: float = CACHE_TTL_SEC) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (time.time(), ttl, data)


def _fetch(url: str, timeout: float = 4.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def normalize_ticker(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9.\-^=]", "", str(raw or "").strip().upper())[:16]


def fetch_quote(symbol: str, force: bool = False) -> dict[str, Any]:
    sym = normalize_ticker(symbol)
    cached = _cache_get(f"q:{sym}", force=force)
    if cached is not None:
        return cached
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym, safe='')}?range=5d&interval=1h"
    try:
        payload = json.loads(_fetch(url, timeout=4.0).decode("utf-8", errors="replace"))
        res = ((payload.get("chart") or {}).get("result") or [None])[0]
        if not res:
            raise ValueError("not found")
        meta = res.get("meta") or {}
        closes = (((res.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
        spark = [round(float(v), 2) for v in closes if v is not None]
        price = meta.get("regularMarketPrice") if meta.get("regularMarketPrice") is not None else (spark[-1] if spark else 0.0)
        prev = meta.get("chartPreviousClose") or meta.get("previousClose") or (spark[-2] if len(spark) >= 2 else price)
        price_f = round(float(price), 2)
        prev_f = float(prev) if prev else price_f
        chg = round(price_f - prev_f, 2)
        chg_pct = round(((price_f - prev_f) / prev_f) * 100, 2) if prev_f else 0.0
        quote = {
            "symbol": str(meta.get("symbol") or sym).upper(),
            "name": str(meta.get("shortName") or meta.get("longName") or sym),
            "currency": str(meta.get("currency") or "USD"),
            "price": price_f,
            "change": chg,
            "change_pct": chg_pct,
            "sparkline": spark[-22:],
            "ok": True,
        }
        _cache_set(f"q:{sym}", quote)
        return quote
    except Exception as exc:
        err = {
            "symbol": sym,
            "name": sym,
            "currency": "USD",
            "price": None,
            "change": 0.0,
            "change_pct": 0.0,
            "sparkline": [],
            "ok": False,
            "error": str(exc)[:120],
        }
        _cache_set(f"q:{sym}", err, ttl=45)
        return err


def fetch_news(symbol: str, limit: int = 3) -> list[dict[str, str]]:
    sym = normalize_ticker(symbol)
    cached = _cache_get(f"n:{sym}")
    if cached is not None:
        return cached
    urls = [
        f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(sym, safe='')}&region=US&lang=en-US",
        f"https://news.google.com/rss/search?q={urllib.parse.quote(sym + ' stock')}&hl=en-US&gl=US&ceid=US:en",
    ]
    for url in urls:
        try:
            root = ET.fromstring(_fetch(url, timeout=3.5))
            items: list[dict[str, str]] = []
            for item in root.findall(".//item"):
                title = html.unescape((item.findtext("title") or "").strip())
                link = (item.findtext("link") or "").strip()
                src_el = item.find("source")
                src = (src_el.text or "").strip() if src_el is not None and src_el.text else "Market News"
                if title and link:
                    items.append({"ticker": sym, "title": title, "url": link, "source": src})
                if len(items) >= limit:
                    break
            if items:
                _cache_set(f"n:{sym}", items)
                return items
        except Exception:
            continue
    _cache_set(f"n:{sym}", [], ttl=45)
    return []


def get_market_snapshot(symbols: list[str], force: bool = False) -> dict[str, Any]:
    clean: list[str] = []
    for s in symbols:
        n = normalize_ticker(s)
        if n and n not in clean:
            clean.append(n)
    if not clean:
        clean = ["NVDA", "AAPL", "MSFT", "TSLA", "BTC-USD", "SPY"]

    quotes: list[dict[str, Any]] = []
    news: list[dict[str, str]] = []
    seen: set[str] = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        qf = {s: pool.submit(fetch_quote, s, force) for s in clean}
        nf = {s: pool.submit(fetch_news, s, 2) for s in clean[:4]}
        for s in clean:
            quotes.append(qf[s].result())
        for s in clean[:4]:
            for item in nf[s].result():
                key = item["title"].lower()
                if key not in seen:
                    seen.add(key)
                    news.append(item)

    return {
        "watchlist": clean,
        "quotes": quotes,
        "news": news[:8],
        "updated_at": time.strftime("%H:%M:%S"),
    }

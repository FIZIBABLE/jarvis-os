"""Zero-API-key live web search (DuckDuckGo HTML + Wikipedia + Google News RSS)."""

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
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DDG_LINK_RE = re.compile(r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>', re.I)
_DDG_SNIP_RE = re.compile(r'class="[^"]*result__snippet[^"]*"[^>]*>([\s\S]*?)</(?:a|div|span)>', re.I)

_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}


def _strip(raw: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", html.unescape(str(raw or "")))).strip()


def _clean_ddg_url(href: str) -> str:
    raw = html.unescape(str(href or "").strip())
    if "uddg=" in raw:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(raw).query)
        if qs.get("uddg"):
            return qs["uddg"][0]
    return f"https:{raw}" if raw.startswith("//") else raw


def _domain(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower().removeprefix("www.") or "web"
    except ValueError:
        return "web"


def _fetch(url: str, ua: str = USER_AGENT, timeout: float = 3.5) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def search_web(query: str, limit: int = 6) -> list[dict[str, str]]:
    clean = _WS_RE.sub(" ", str(query or "")).strip()[:160]
    if not clean:
        return []
    key = f"{clean.lower()}::{limit}"
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and time.time() - hit[0] < 300:
            return [dict(x) for x in hit[1]]

    enc = urllib.parse.quote(clean)
    results: list[dict[str, str]] = []
    seen_u: set[str] = set()

    def _add(items: list[dict[str, str]]) -> None:
        for it in items:
            u = it.get("url", "").lower()
            if u and u not in seen_u and len(results) < limit:
                seen_u.add(u)
                results.append(it)

    def _ddg() -> list[dict[str, str]]:
        try:
            body = _fetch(f"https://html.duckduckgo.com/html/?q={enc}").decode("utf-8", errors="replace")
            links = list(_DDG_LINK_RE.finditer(body))
            out: list[dict[str, str]] = []
            for i, m in enumerate(links):
                href = _clean_ddg_url(m.group(1))
                title = _strip(m.group(2))
                if not href.startswith("http") or not title:
                    continue
                end = links[i + 1].start() if i + 1 < len(links) else len(body)
                sm = _DDG_SNIP_RE.search(body[m.end() : end])
                out.append({"title": title, "url": href, "snippet": _strip(sm.group(1)) if sm else "", "source": _domain(href)})
                if len(out) >= limit:
                    break
            return out
        except Exception:
            return []

    def _wiki() -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for lang in ("cs", "en"):
            try:
                raw = _fetch(
                    f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={enc}&utf8=1&format=json&srlimit=3",
                    ua="JarvisOS/1.0",
                )
                data = json.loads(raw.decode("utf-8", errors="replace"))
                for item in (data.get("query") or {}).get("search") or []:
                    t = str(item.get("title") or "").strip()
                    if not t:
                        continue
                    slug = urllib.parse.quote(t.replace(" ", "_"), safe="")
                    out.append(
                        {
                            "title": t,
                            "url": f"https://{lang}.wikipedia.org/wiki/{slug}",
                            "snippet": _strip(item.get("snippet") or ""),
                            "source": f"Wikipedia ({lang.upper()})",
                        }
                    )
                if out:
                    break
            except Exception:
                continue
        return out

    def _news() -> list[dict[str, str]]:
        for url in (
            f"https://news.google.com/rss/search?q={enc}&hl=cs&gl=CZ&ceid=CZ:cs",
            f"https://news.google.com/rss/search?q={enc}&hl=en-US&gl=US&ceid=US:en",
        ):
            try:
                root = ET.fromstring(_fetch(url))
                out: list[dict[str, str]] = []
                for it in root.findall(".//item"):
                    t = html.unescape((it.findtext("title") or "").strip())
                    l = (it.findtext("link") or "").strip()
                    src = it.find("source")
                    if t and l:
                        out.append({"title": t, "url": l, "snippet": (it.findtext("pubDate") or "").strip(), "source": (src.text if src is not None and src.text else "Zprávy")})
                    if len(out) >= 3:
                        break
                if out:
                    return out
            except Exception:
                continue
        return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f1, f2, f3 = pool.submit(_ddg), pool.submit(_wiki), pool.submit(_news)
        _add(f1.result())
        _add(f3.result())
        _add(f2.result())

    with _LOCK:
        _CACHE[key] = (time.time(), [dict(x) for x in results])
    return results

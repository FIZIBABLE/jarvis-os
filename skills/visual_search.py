"""Skill: Zero-API-key Visual Photo & YouTube Video Card Search (Wikimedia Commons + Wikipedia + YouTube)."""

from __future__ import annotations

import concurrent.futures
import json
import re
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

TOOL_LABEL = "Vizuály · Fotky & Videa"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "show_visuals",
        "description": (
            "Vyhledá a zobrazí čistou vizuální kartu s reálnými fotkami nebo YouTube videem na libovolné téma "
            "(např. auta, místa, architektura, vesmír, hardware, herní inspirace)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Anglický nebo český vyhledávací dotaz (anglický bývá přesnější pro fotky)."},
                "kind": {
                    "type": "string",
                    "enum": ["images", "video"],
                    "description": "'images' pro fotky/obrázky, 'video' pro YouTube video.",
                },
                "title": {"type": "string"},
            },
            "required": ["query"],
        },
    },
}

_UA = "JarvisOS/2.0 (Spatial Voice AI; https://localhost)"
_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"


def _fetch(url: str, ua: str = _UA, timeout: float = 4.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _search_bing_images(query: str, limit: int = 4) -> list[dict[str, str]]:
    """Zero-API-key real web image lookup (great for streamers like FattyPillow, RTX 5090, games, pop culture)."""
    enc = urllib.parse.quote(query)
    images: list[dict[str, str]] = []
    seen: set[str] = set()
    try:
        req = urllib.request.Request(
            f"https://www.bing.com/images/async?q={enc}&first=1&count=12&mmasync=1",
            headers={"User-Agent": _BROWSER_UA, "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            html_txt = resp.read().decode("utf-8", errors="replace")
        # Prefer reliable Bing CDN thumbnails (never blocked by hotlink protection) + full murl fallback
        pairs = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;[\s\S]{0,400}?turl&quot;:&quot;(https?://[^&]+?)&quot;', html_txt)
        for murl, turl in pairs:
            chosen = turl if "bing.net" in turl else murl
            if chosen and chosen not in seen:
                seen.add(chosen)
                images.append({"url": chosen, "name": query[:48], "kind": "image"})
            if len(images) >= limit:
                break
        if not images:
            for turl in re.findall(r'https://tse\d+\.mm\.bing\.net/th\?id=OIP\.[A-Za-z0-9_-]+', html_txt):
                if turl not in seen:
                    seen.add(turl)
                    images.append({"url": turl + "&w=600&h=400&c=7&rs=1&p=0", "name": query[:48], "kind": "image"})
                if len(images) >= limit:
                    break
        if not images:
            for murl in re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', html_txt):
                if murl not in seen and any(ext in murl.lower() for ext in (".jpg", ".jpeg", ".png", ".webp")):
                    seen.add(murl)
                    images.append({"url": murl, "name": query[:48], "kind": "image"})
                if len(images) >= limit:
                    break
    except Exception:
        pass
    return images


def _search_wiki_images(query: str, limit: int = 4) -> list[dict[str, str]]:
    cleaned = re.sub(
        r"\b(streamer|youtuber|bojovník|bojovnik|herec|zpěvák|zpevak|fotky|fotku|obrázek|obrazek|obrázky|obrazky|photo|photos|picture|images|info|wiki|hledání|hledani)\b",
        " ",
        query,
        flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip() or query
    queries_to_try = [cleaned] if cleaned.lower() == query.lower() else [cleaned, query]
    images: list[dict[str, str]] = []
    seen: set[str] = set()

    # 1) Wikipedia Czech + English exact top-article portrait/photo FIRST
    for q_try in queries_to_try:
        if images:
            break
        enc = urllib.parse.quote(q_try)
        q_tokens = {w for w in re.findall(r"[a-z0-9áčďéěíňóřšťúůýž]{3,}", q_try.lower())}
        for lang in ("cs", "en"):
            if len(images) >= limit:
                break
            try:
                url = (
                    f"https://{lang}.wikipedia.org/w/api.php?action=query&generator=search"
                    f"&gsrsearch={enc}&gsrlimit=3&prop=pageimages&piprop=thumbnail&pithumbsize=900&format=json"
                )
                data = json.loads(_fetch(url).decode("utf-8", errors="replace"))
                pages = (data.get("query") or {}).get("pages") or {}
                ranked = sorted(pages.values(), key=lambda p: int(p.get("index", 999)))
                for page in ranked:
                    idx = int(page.get("index", 999))
                    ptitle = str(page.get("title") or "")
                    if q_tokens and not any(t[:4] in ptitle.lower() for t in q_tokens):
                        continue
                    if idx > 1 and images:
                        continue
                    thumb = str((page.get("thumbnail") or {}).get("source") or "")
                    thumb_key = thumb.split("?", 1)[0]
                    if thumb and ".svg" not in thumb.lower() and thumb_key not in seen:
                        seen.add(thumb_key)
                        images.append({"url": thumb, "name": ptitle[:48], "kind": "image"})
                    if len(images) >= limit:
                        break
            except Exception:
                continue

    # 2) Real web image search (Bing Images) when Wikipedia has no exact match (streamers, RTX 5090, games, etc.)
    if not images:
        images = _search_bing_images(cleaned, limit=limit)

    # 3) Last-resort Wikimedia Commons
    if not images:
        enc = urllib.parse.quote(cleaned)
        try:
            url = (
                "https://commons.wikimedia.org/w/api.php?action=query&generator=search"
                f"&gsrsearch={enc}&gsrnamespace=6&gsrlimit=6&prop=imageinfo&iiprop=url|mime"
                "&iiurlwidth=900&format=json"
            )
            data = json.loads(_fetch(url).decode("utf-8", errors="replace"))
            pages = (data.get("query") or {}).get("pages") or {}
            for page in pages.values():
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime") or "")
                if not mime.startswith("image/") or "svg" in mime or "tiff" in mime:
                    continue
                thumb = str(info.get("thumburl") or info.get("url") or "")
                if thumb and thumb not in seen:
                    seen.add(thumb)
                    title = str(page.get("title") or "").removeprefix("File:")
                    images.append({"url": thumb, "name": title[:48], "kind": "image"})
                if len(images) >= limit:
                    break
        except Exception:
            pass
    return images


def _search_youtube_video(query: str) -> dict[str, str] | None:
    enc = urllib.parse.quote(query)
    try:
        html_txt = _fetch(f"https://www.youtube.com/results?search_query={enc}", ua=_BROWSER_UA, timeout=4.5).decode(
            "utf-8", errors="replace"
        )
        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html_txt)
        if not m:
            return None
        vid = m.group(1)
        t_m = re.search(rf'"videoId":"{vid}"[\s\S]{{0,400}}?"title":\{{"runs":\[\{{"text":"([^"]+)"', html_txt)
        title = t_m.group(1) if t_m else query
        return {"video_id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": title}
    except Exception:
        return None


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    query = str(args.get("query") or "").strip()
    kind = str(args.get("kind") or "images").strip().lower()
    title = str(args.get("title") or query[:36].upper() or "VIZUÁLY").strip()

    if not query:
        return {"ok": False, "summary": "Chybí téma pro vyhledání obrázků nebo videa.", "duration_ms": 0}

    if kind == "video":
        yt = _search_youtube_video(query)
        if yt:
            card = {
                "id": f"card_yt_{uuid.uuid4().hex[:6]}",
                "type": "media",
                "title": (yt["title"][:44] or title).upper(),
                "subtitle": "YouTube",
                "size": {"w": 460, "h": 310},
                "data": {"media_url": yt["url"], "items": []},
            }
            return {
                "ok": True,
                "card": card,
                "summary": f"Našel jsem video {yt['title']}, máš ho na obrazovce.",
                "duration_ms": round((time.perf_counter() - t0) * 1000),
            }
        # Fallback to images if YouTube scrape unavailable
        kind = "images"

    imgs = _search_wiki_images(query, limit=4)
    if not imgs:
        return {
            "ok": False,
            "summary": f"Pro {query} jsem nenašel žádné vhodné fotky.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }
    if len(imgs) == 1:
        card = {
            "id": f"card_img_{uuid.uuid4().hex[:6]}",
            "type": "media",
            "title": title,
            "subtitle": imgs[0]["name"],
            "size": {"w": 420, "h": 310},
            "data": {"media_url": imgs[0]["url"], "items": []},
        }
    else:
        card = {
            "id": f"card_img_{uuid.uuid4().hex[:6]}",
            "type": "media",
            "title": title,
            "subtitle": f"{len(imgs)} vizuálů",
            "size": {"w": 440, "h": 320},
            "data": {"media_url": "", "items": imgs},
        }
    return {
        "ok": True,
        "card": card,
        "summary": f"Našel jsem {len(imgs)} fotek pro {query}, máš je na obrazovce.",
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }

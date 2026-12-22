"""Skill: Safe PC File Manager (search, list, read, and approval-gated organize/move/delete)."""

from __future__ import annotations

import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from approvals import create_approval

TOOL_LABEL = "Správce souborů"

TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "manage_files",
        "description": (
            "Vyhledává soubory v PC (Plocha, Stažené, Dokumenty), zobrazuje obsah složky, čte textové soubory "
            "a po schválení uživatelem umí roztřídit složku Stažené nebo přesunout soubor."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["search", "list", "read_text", "organize_downloads"]},
                "query": {"type": "string", "description": "Název souboru, složky nebo cesta."},
            },
            "required": ["action"],
        },
    },
}

_EXT_CATEGORIES: dict[str, str] = {
    ".png": "Obrázky", ".jpg": "Obrázky", ".jpeg": "Obrázky", ".webp": "Obrázky", ".gif": "Obrázky",
    ".mp4": "Videa", ".mkv": "Videa", ".mov": "Videa", ".webm": "Videa",
    ".mp3": "Audio", ".wav": "Audio", ".flac": "Audio",
    ".pdf": "Dokumenty", ".docx": "Dokumenty", ".xlsx": "Dokumenty", ".txt": "Dokumenty", ".md": "Dokumenty",
    ".zip": "Archivy", ".rar": "Archivy", ".7z": "Archivy",
    ".exe": "Instalátory", ".msi": "Instalátory",
}


def _resolve_folder(raw: str) -> Path:
    home = Path.home()
    low = raw.strip().lower()
    if low in ("", "stažené", "stazene", "downloads"):
        return home / "Downloads"
    if low in ("plocha", "desktop"):
        return home / "Desktop"
    if low in ("dokumenty", "documents"):
        return home / "Documents"
    p = Path(raw).expanduser()
    return p if p.exists() else home / "Downloads"


def execute(cfg: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    action = str(args.get("action") or "search").strip().lower()
    query = str(args.get("query") or "").strip()
    home = Path.home()

    if action == "search":
        if not query:
            return {"ok": False, "summary": "Řekni, jaký soubor mám najít.", "duration_ms": 0}
        needle = query.lower()
        hits: list[Path] = []
        for root in (home / "Desktop", home / "Downloads", home / "Documents"):
            if not root.is_dir():
                continue
            try:
                for p in root.iterdir():
                    if needle in p.name.lower():
                        hits.append(p)
                    elif p.is_dir():
                        try:
                            for sub in p.iterdir():
                                if needle in sub.name.lower():
                                    hits.append(sub)
                                if len(hits) >= 15:
                                    break
                        except OSError:
                            pass
                    if len(hits) >= 15:
                        break
            except OSError:
                continue
        lines = "\n".join(f"- **{p.name}** (`{p.parent.name}` · {round(p.stat().st_size/1024,1)} KB)" if p.is_file() else f"- 📁 **{p.name}** (`{p.parent.name}`)" for p in hits[:12]) or "Žádné soubory nenalezeny."
        card = {
            "id": f"card_files_{uuid.uuid4().hex[:6]}",
            "type": "briefing",
            "title": f"SOUBORY · {query[:24].upper()}",
            "subtitle": f"{len(hits)} nálezů",
            "size": {"w": 420, "h": 270},
            "data": {"content": lines},
        }
        return {
            "ok": True,
            "card": card,
            "summary": f"Našel jsem {len(hits)} souborů odpovídajících '{query}'." if hits else f"Soubor '{query}' jsem v uživatelských složkách nenašel.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action == "list":
        folder = _resolve_folder(query)
        try:
            items = sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:15]
        except OSError as exc:
            return {"ok": False, "summary": f"Nepodařilo se otevřít složku: {exc}", "duration_ms": 0}
        lines = "\n".join(
            f"- {'📁 ' if p.is_dir() else ''}**{p.name}**" + (f" ({round(p.stat().st_size/1024,1)} KB)" if p.is_file() else "")
            for p in items
        ) or "Složka je prázdná."
        card = {
            "id": f"card_dir_{uuid.uuid4().hex[:6]}",
            "type": "briefing",
            "title": f"SLOŽKA · {folder.name.upper()}",
            "subtitle": str(folder),
            "size": {"w": 420, "h": 280},
            "data": {"content": lines},
        }
        return {
            "ok": True,
            "card": card,
            "summary": f"Zobrazuji {len(items)} nejnovějších položek ve složce {folder.name}.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    if action == "read_text":
        p = Path(query).expanduser()
        if not p.is_file():
            return {"ok": False, "summary": f"Soubor '{query}' neexistuje.", "duration_ms": 0}
        try:
            content = p.read_text(encoding="utf-8", errors="replace")[:3500]
        except OSError as exc:
            return {"ok": False, "summary": f"Nelze přečíst soubor: {exc}", "duration_ms": 0}
        card = {
            "id": f"card_txt_{uuid.uuid4().hex[:6]}",
            "type": "briefing",
            "title": p.name[:44].upper(),
            "subtitle": str(p.parent),
            "size": {"w": 440, "h": 300},
            "data": {"content": f"```\n{content[:1800]}\n```"},
        }
        return {"ok": True, "card": card, "summary": f"Přečetl jsem soubor {p.name} ({len(content)} znaků).", "duration_ms": round((time.perf_counter() - t0) * 1000)}

    if action == "organize_downloads":
        dl = home / "Downloads"
        if not dl.is_dir():
            return {"ok": False, "summary": "Složka Stažené nebyla nalezena.", "duration_ms": 0}
        to_move = [p for p in dl.iterdir() if p.is_file() and p.suffix.lower() in _EXT_CATEGORIES]
        if not to_move:
            return {"ok": True, "summary": "Složka Stažené už je čistá, není co třídit.", "duration_ms": round((time.perf_counter() - t0) * 1000)}

        def _do_organize() -> dict[str, Any]:
            moved = 0
            for f in to_move:
                if not f.is_file():
                    continue
                cat = _EXT_CATEGORIES.get(f.suffix.lower())
                if not cat:
                    continue
                dst_dir = dl / cat
                dst_dir.mkdir(exist_ok=True)
                dst = dst_dir / f.name
                if not dst.exists():
                    try:
                        shutil.move(str(f), str(dst))
                        moved += 1
                    except OSError:
                        pass
            return {"ok": True, "summary": f"Roztřídil jsem {moved} souborů ve složce Stažené do podsložek."}

        apr = create_approval(
            title="Roztřídit složku Stažené",
            description=f"Přesunout {len(to_move)} souborů ve složce Downloads do kategorií (Obrázky, Videa, Dokumenty, Archivy, Instalátory).",
            action_type="organize_downloads",
            payload={"count": len(to_move)},
            executor=_do_organize,
            risk="medium",
        )
        card = {
            "id": f"card_{apr['id']}",
            "type": "approval",
            "title": "SCHVÁLENÍ · TŘÍDĚNÍ SOUBORŮ",
            "subtitle": f"{len(to_move)} souborů",
            "size": {"w": 400, "h": 210},
            "data": apr,
        }
        return {
            "ok": True,
            "card": card,
            "approval": apr,
            "summary": f"Našel jsem {len(to_move)} souborů k roztřídění ve složce Stažené. Potvrď to prosím na obrazovce nebo na mobilu.",
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        }

    return {"ok": False, "summary": f"Neznámá akce: {action}", "duration_ms": 0}

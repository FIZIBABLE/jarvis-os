"""J.A.R.V.I.S. — Standalone Minimalist Spatial AI Desktop Server (port 8790)."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from approvals import decide_approval, list_approvals, list_pending_approvals, subscribe as subscribe_approvals
from config import BASE_DIR, CONFIG_PATH, DATA_DIR, MEDIA_DIR, STATE_PATH, load_config, redact_config, save_config
from engine import (
    execute_tool,
    list_local_media,
    list_skills_info,
    load_canvas_state,
    prewarm_ollama_async,
    reset_history,
    run_command,
    save_canvas_state,
)
from jobs import build_job_card, cancel_job, list_jobs, subscribe as subscribe_jobs
from memory import add_memory_fact, clear_memory_facts, load_memory, remove_memory_fact, set_persona
from notify import (
    dismiss_call,
    dispatch_completion_alert,
    get_telegram_status,
    list_notifications,
    list_pending_calls,
    send_approval_to_phone,
    start_telegram_bot_loop,
)
from telemetry import get_gpu_status, get_ollama_status, unload_ollama_models
from voice import (
    VOICE_PRESETS,
    get_stt_device_info,
    get_windows_audio_gen,
    is_stt_available,
    is_tts_available,
    play_audio_windows,
    play_prepared_clip,
    prepare_windows_clip,
    prewarm_stt_async,
    stop_windows_audio,
    synthesize_speech,
    transcribe_audio_bytes,
)

STATIC_DIR = BASE_DIR / "static"
_IMG_CACHE_LOCK = threading.Lock()
_IMG_CACHE: dict[str, tuple[float, bytes, str]] = {}


def create_desktop_shortcut() -> dict[str, Any]:
    bat = (BASE_DIR / "Start-Jarvis.bat").resolve()
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$desk = [Environment]::GetFolderPath('Desktop'); "
        "$lnk = $ws.CreateShortcut((Join-Path $desk 'JARVIS.lnk')); "
        f"$lnk.TargetPath = '{str(bat)}'; "
        f"$lnk.WorkingDirectory = '{str(BASE_DIR.resolve())}'; "
        "$lnk.Description = 'J.A.R.V.I.S. — Standalone Spatial Voice AI'; "
        "$lnk.Save(); "
        "Write-Output $lnk.FullName"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "Nelze vytvořit zástupce").strip())
    return {"ok": True, "path": proc.stdout.strip()}


class JarvisApp:
    def __init__(self, config_path: Path = CONFIG_PATH, state_path: Path = STATE_PATH) -> None:
        self.config_path = config_path
        self.state_path = state_path
        self._ev_lock = threading.Lock()
        self._ev_clients: list[queue.Queue[tuple[str, dict[str, Any]]]] = []
        self._wired = False

    def get_config(self) -> dict[str, Any]:
        return load_config(self.config_path)

    def update_config(self, incoming: dict[str, Any]) -> dict[str, Any]:
        return save_config(incoming, self.config_path)

    def register_event_client(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=64)
        with self._ev_lock:
            self._ev_clients.append(q)
        return q

    def unregister_event_client(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._ev_lock:
            if q in self._ev_clients:
                self._ev_clients.remove(q)

    def broadcast(self, event: str, payload: dict[str, Any]) -> None:
        with self._ev_lock:
            clients = list(self._ev_clients)
        for q in clients:
            try:
                q.put_nowait((event, payload))
            except queue.Full:
                pass

    def wire_background_services(self) -> None:
        if self._wired:
            return
        self._wired = True

        def _on_approval(ev: str, apr: dict[str, Any]) -> None:
            self.broadcast(ev, apr)
            if ev == "approval_created":
                send_approval_to_phone(self.get_config(), apr)

        def _on_job(ev: str, job: dict[str, Any]) -> None:
            self.broadcast(ev, job)
            if ev in ("job_created", "job_updated", "job_finished"):
                self.broadcast("card_upsert", build_job_card(job))
            if ev == "job_finished" and job.get("notify_on_done", True):
                alert = dispatch_completion_alert(
                    self.get_config(),
                    title=str(job.get("title") or "Úkol dokončen"),
                    message=str(job.get("summary") or job.get("message") or "Hotovo."),
                    call_user=bool(job.get("call_on_done", True)),
                    speak_local=True,
                )
                self.broadcast("incoming_call", alert)

        subscribe_approvals(_on_approval)
        subscribe_jobs(_on_job)
        start_telegram_bot_loop(
            get_cfg=self.get_config,
            save_cfg=self.update_config,
            run_cmd_fn=lambda cfg, txt: run_command(cfg, txt),
            decide_approval_fn=decide_approval,
        )


def _make_handler(app: JarvisApp) -> type[BaseHTTPRequestHandler]:
    class JarvisHandler(BaseHTTPRequestHandler):
        server_version = "JarvisOS/2.0"

        def log_message(self, fmt: str, *args: Any) -> None:
            if sys.stderr is not None:
                try:
                    sys.stderr.write(f"[JARVIS] {self.address_string()} - {fmt % args}\n")
                    sys.stderr.flush()
                except Exception:
                    pass

        def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            try:
                parsed = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}

        def _send_sse(self, event: str, payload: dict[str, Any]) -> None:
            frame = f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
            self.wfile.write(frame)
            self.wfile.flush()

        def _serve_file(self, base: Path, rel: str) -> None:
            clean = Path(unquote(rel).lstrip("/")).as_posix()
            target = (base / clean).resolve()
            if not str(target).startswith(str(base.resolve())) or not target.is_file():
                self._send_json({"error": "Soubor nenalezen"}, HTTPStatus.NOT_FOUND)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            raw = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/status":
                cfg = app.get_config()
                mem = load_memory()
                self._send_json(
                    {
                        "ollama": get_ollama_status(cfg),
                        "voice": {
                            "tts_available": is_tts_available(),
                            "stt_available": is_stt_available(),
                            "stt_device": get_stt_device_info(),
                            "presets": list(VOICE_PRESETS.values()),
                        },
                        "persona": mem.get("persona", "jarvis"),
                        "memory_count": len(mem.get("facts") or []),
                        "jobs": list_jobs(10),
                        "pending_approvals": list_pending_approvals(),
                        "telegram": get_telegram_status(),
                        "config": redact_config(cfg),
                        "skills": list_skills_info(),
                    }
                )
                return

            if path == "/api/events":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = app.register_event_client()
                try:
                    self._send_sse("hello", {"jobs": list_jobs(10), "approvals": list_pending_approvals(), "calls": list_pending_calls()})
                    while True:
                        try:
                            ev, payload = q.get(timeout=20.0)
                            self._send_sse(ev, payload)
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
                finally:
                    app.unregister_event_client(q)

            if path == "/api/jobs":
                self._send_json({"jobs": list_jobs(20)})
                return

            if path == "/api/approvals":
                self._send_json({"approvals": list_approvals(), "pending": list_pending_approvals()})
                return

            if path == "/api/memory":
                self._send_json(load_memory())
                return

            if path == "/api/calls":
                self._send_json({"calls": list_pending_calls(), "notifications": list_notifications(15)})
                return

            if path == "/mobile" or path == "/mobile/":
                self._serve_file(STATIC_DIR, "mobile.html")
                return

            if path == "/manifest.json":
                self._serve_file(STATIC_DIR, "manifest.json")
                return

            if path == "/api/state":
                self._send_json(load_canvas_state(app.state_path))
                return

            if path == "/api/skills":
                qs = parse_qs(parsed.query)
                reload_flag = qs.get("reload", ["0"])[0] in ("1", "true", "yes")
                self._send_json({"skills": list_skills_info(force_reload=reload_flag)})
                return

            if path == "/api/config":
                self._send_json(redact_config(app.get_config()))
                return

            if path == "/api/img-proxy":
                qs = parse_qs(parsed.query)
                img_url = str((qs.get("url") or [""])[0]).strip()
                if not img_url.startswith(("http://", "https://")) or len(img_url) > 1200:
                    self._send_json({"error": "Neplatná URL obrázku"}, HTTPStatus.BAD_REQUEST)
                    return
                now = time.time()
                with _IMG_CACHE_LOCK:
                    hit = _IMG_CACHE.get(img_url)
                    if hit and now - hit[0] < 600:
                        raw, ctype = hit[1], hit[2]
                    else:
                        raw, ctype = b"", ""
                if not raw:
                    try:
                        ua = (
                            "JarvisOS/2.0 (https://localhost; desktop-assistant)"
                            if "wikimedia.org" in img_url or "wikipedia.org" in img_url
                            else "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"
                        )
                        req = urllib.request.Request(
                            img_url,
                            headers={
                                "User-Agent": ua,
                                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                            },
                        )
                        with urllib.request.urlopen(req, timeout=8.0) as resp:
                            ctype = str(resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
                            if not ctype.startswith("image/"):
                                self._send_json({"error": "Odpověď není obrázek"}, HTTPStatus.BAD_GATEWAY)
                                return
                            raw = resp.read(6 * 1024 * 1024)
                        with _IMG_CACHE_LOCK:
                            if len(_IMG_CACHE) > 40:
                                for k in list(_IMG_CACHE.keys())[:15]:
                                    _IMG_CACHE.pop(k, None)
                            _IMG_CACHE[img_url] = (now, raw, ctype)
                    except Exception as exc:
                        self._send_json({"error": f"Obrázek nelze načíst: {exc}"}, HTTPStatus.BAD_GATEWAY)
                        return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "public, max-age=600")
                self.end_headers()
                self.wfile.write(raw)
                return

            if path.startswith("/api/media/"):
                fname = Path(unquote(path.split("/api/media/", 1)[1].strip("/"))).name
                self._serve_file(MEDIA_DIR, fname)
                return

            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
                return

            if path == "/" or path.startswith("/static/"):
                rel = "index.html" if path == "/" else path[len("/static/") :]
                self._serve_file(STATIC_DIR, rel)
                return

            self._send_json({"error": "Endpoint nenalezen"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path

            if path == "/api/stt":
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0 or length > 25 * 1024 * 1024:
                    self._send_json({"error": "Neplatná velikost audia"}, HTTPStatus.BAD_REQUEST)
                    return
                raw_audio = self.rfile.read(length)
                vcfg = app.get_config().get("voice", {})
                try:
                    txt = transcribe_audio_bytes(
                        raw_audio,
                        language="cs",
                        model_size=str(vcfg.get("stt_model") or "large-v3-turbo"),
                        device_pref=str(vcfg.get("stt_device") or "auto"),
                    )
                    if sys.stderr is not None:
                        try:
                            sys.stderr.write(f"[JARVIS STT] ({get_stt_device_info()}) -> {txt!r}\n")
                            sys.stderr.flush()
                        except Exception:
                            pass
                    self._send_json({"text": txt, "device": get_stt_device_info()})
                except Exception as exc:
                    if sys.stderr is not None:
                        try:
                            sys.stderr.write(f"[JARVIS STT ERROR] {exc}\n")
                            sys.stderr.flush()
                        except Exception:
                            pass
                    self._send_json({"error": f"Přepis řeči selhal: {exc}"}, HTTPStatus.BAD_GATEWAY)
                return

            body = self._read_json()

            if path == "/api/state":
                self._send_json(save_canvas_state(body, app.state_path))
                return

            if path == "/api/history/reset":
                reset_history()
                self._send_json({"ok": True})
                return

            if path == "/api/config":
                saved = app.update_config(body)
                self._send_json(redact_config(saved))
                return

            if path == "/api/quick-card":
                cfg = app.get_config()
                self._send_json(execute_tool(cfg, str(body.get("tool") or "").strip(), body.get("args") or {}))
                return

            if path == "/api/gpu/unload":
                cfg = app.get_config()
                unloaded = unload_ollama_models(cfg, body.get("model"))
                self._send_json({"unloaded": unloaded, "gpu": get_gpu_status()})
                return

            if path == "/api/media/upload":
                fname = Path(str(body.get("name") or "drop.png")).name
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", fname)[:80] or "drop.png"
                raw_b64 = str(body.get("data_url") or "")
                if "," in raw_b64:
                    raw_b64 = raw_b64.split(",", 1)[1]
                try:
                    raw = base64.b64decode(raw_b64)
                    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
                    (MEDIA_DIR / safe_name).write_bytes(raw)
                    ext = Path(safe_name).suffix.lower()
                    self._send_json(
                        {
                            "ok": True,
                            "name": safe_name,
                            "kind": "video" if ext in (".mp4", ".webm", ".mov") else "image",
                            "url": f"/api/media/{safe_name}",
                            "items": list_local_media(),
                        }
                    )
                except Exception as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/desktop-shortcut":
                try:
                    self._send_json(create_desktop_shortcut())
                except Exception as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
                return

            if path == "/api/approvals/decide":
                aid = str(body.get("id") or "").strip()
                approved = bool(body.get("approved"))
                source = str(body.get("source") or "ui")
                out = decide_approval(aid, approved, source=source)
                self._send_json(out, HTTPStatus.OK if out.get("ok") else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/jobs/cancel":
                jid = str(body.get("id") or "").strip()
                self._send_json({"ok": cancel_job(jid)})
                return

            if path == "/api/memory/add":
                try:
                    item = add_memory_fact(str(body.get("fact") or ""), category=str(body.get("category") or "general"))
                    self._send_json({"ok": True, "item": item, "memory": load_memory()})
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/memory/delete":
                removed = remove_memory_fact(str(body.get("id") or body.get("query") or ""))
                self._send_json({"ok": True, "removed": removed, "memory": load_memory()})
                return

            if path == "/api/memory/clear":
                clear_memory_facts()
                self._send_json({"ok": True, "memory": load_memory()})
                return

            if path == "/api/persona":
                p = set_persona(str(body.get("persona") or "jarvis"))
                app.broadcast("persona_change", {"persona": p})
                self._send_json({"ok": True, "persona": p})
                return

            if path == "/api/calls/dismiss":
                cid = str(body.get("id") or "").strip()
                self._send_json({"ok": dismiss_call(cid)})
                return

            if path == "/api/notify/test":
                cfg = app.get_config()
                alert = dispatch_completion_alert(
                    cfg,
                    title="Test upozornění",
                    message="J.A.R.V.I.S. je připojený k tvému PC a připravený volat po dokončení úkolů.",
                    call_user=True,
                    speak_local=bool(body.get("speak_local", False)),
                )
                app.broadcast("incoming_call", alert)
                self._send_json({"ok": True, "alert": alert})
                return

            if path == "/api/tts/stop":
                stop_windows_audio()
                self._send_json({"ok": True})
                return

            if path == "/api/tts/prepare":
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json({"error": "Chybí text"}, HTTPStatus.BAD_REQUEST)
                    return
                cfg = app.get_config()
                try:
                    clip_id = prepare_windows_clip(cfg, text, override=body)
                    self._send_json({"ok": bool(clip_id), "clip_id": clip_id or ""})
                except Exception as exc:
                    self._send_json({"error": f"TTS příprava selhala: {exc}"}, HTTPStatus.BAD_GATEWAY)
                return

            if path == "/api/tts/play":
                clip_id = str(body.get("clip_id") or "").strip()
                if not clip_id:
                    self._send_json({"ok": False})
                    return
                ok = play_prepared_clip(clip_id)
                self._send_json({"ok": ok})
                return

            if path == "/api/tts/speak":
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json({"error": "Chybí text"}, HTTPStatus.BAD_REQUEST)
                    return
                cfg = app.get_config()
                req_gen = get_windows_audio_gen()
                try:
                    audio_bytes, mime = synthesize_speech(cfg, text, override=body)
                    ext = ".wav" if "wav" in mime else ".mp3"
                    ok = play_audio_windows(audio_bytes, ext=ext, expected_gen=req_gen)
                    self._send_json({"ok": ok})
                except Exception as exc:
                    self._send_json({"error": f"TTS selhalo: {exc}"}, HTTPStatus.BAD_GATEWAY)
                return

            if path == "/api/tts":
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json({"error": "Chybí text"}, HTTPStatus.BAD_REQUEST)
                    return
                cfg = app.get_config()
                try:
                    audio_bytes, mime = synthesize_speech(cfg, text, override=body)
                except Exception as exc:
                    self._send_json({"error": f"TTS selhalo: {exc}"}, HTTPStatus.BAD_GATEWAY)
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(audio_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(audio_bytes)
                return

            if path == "/api/command":
                cmd = str(body.get("command") or "").strip()
                if not cmd:
                    self._send_json({"error": "Zadej příkaz"}, HTTPStatus.BAD_REQUEST)
                    return
                cfg = app.get_config()
                req_model = str(body.get("model") or "").strip() or None
                existing = body.get("existing_cards") if isinstance(body.get("existing_cards"), list) else []

                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()

                lock = threading.Lock()

                def _emit(ev: str, payload: dict[str, Any]) -> None:
                    with lock:
                        self._send_sse(ev, payload)

                try:
                    res = run_command(cfg, cmd, requested_model=req_model, existing_cards=existing, emit=_emit)
                    if sys.stderr is not None:
                        try:
                            cnames = [(c.get("type"), c.get("title")) for c in (res.get("cards") or [])]
                            sys.stderr.write(f"[JARVIS CMD] {cmd!r} -> model={res.get('model')} cards={cnames} reply={str(res.get('reply',''))[:100]!r}\n")
                            sys.stderr.flush()
                        except Exception:
                            pass
                    _emit("done", {"reply": res.get("reply", ""), "model": res.get("model", "")})
                except (BrokenPipeError, ConnectionResetError):
                    return
                except Exception as exc:
                    try:
                        _emit("error", {"error": str(exc)})
                    except (BrokenPipeError, ConnectionResetError):
                        return
                return

            self._send_json({"error": "Endpoint nenalezen"}, HTTPStatus.NOT_FOUND)

    return JarvisHandler


def create_server(host: str = "127.0.0.1", port: int = 8790, app: JarvisApp | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), _make_handler(app or JarvisApp()))


def main() -> None:
    # Under pythonw.exe on Windows, stdout/stderr are None — redirect safely to data/server.log
    if sys.stdout is None or sys.stderr is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log_fh = open(DATA_DIR / "server.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_fh
        if sys.stderr is None:
            sys.stderr = log_fh

    parser = argparse.ArgumentParser(description="J.A.R.V.I.S. — Standalone Spatial Voice AI")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-prewarm", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    jarvis_app = JarvisApp()
    if not args.no_prewarm:
        prewarm_stt_async(cfg)
        prewarm_ollama_async(cfg)
        jarvis_app.wire_background_services()
        try:
            from skills.pc_control import scan_installed_shortcuts

            threading.Thread(target=scan_installed_shortcuts, daemon=True).start()
        except Exception:
            pass
    host = args.host or cfg["server"]["host"]
    port = args.port or int(cfg["server"]["port"])
    server = create_server(host, port, app=jarvis_app)
    print(f"J.A.R.V.I.S. běží na http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nJ.A.R.V.I.S. ukončen.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

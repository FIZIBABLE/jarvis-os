"""Remote Notification, Mobile Callback Ring & Zero-Dependency Telegram Bot for J.A.R.V.I.S. OS."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable

_LOCK = threading.Lock()
_INCOMING_CALLS: list[dict[str, Any]] = []
_NOTIFICATIONS: list[dict[str, Any]] = []
_TG_THREAD: threading.Thread | None = None
_TG_STOP = threading.Event()
_TG_STATUS: dict[str, Any] = {"running": False, "bot_username": "", "last_error": "", "chat_id": ""}


def get_telegram_status() -> dict[str, Any]:
    with _LOCK:
        return dict(_TG_STATUS)


def list_notifications(limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        return list(_NOTIFICATIONS[-limit:])[::-1]


def list_pending_calls() -> list[dict[str, Any]]:
    now = time.time()
    with _LOCK:
        # Expire unanswered incoming calls after 5 minutes
        active = [c for c in _INCOMING_CALLS if not c.get("dismissed") and now - float(c.get("ts", 0)) < 300]
        return list(active)


def dismiss_call(call_id: str) -> bool:
    with _LOCK:
        for c in _INCOMING_CALLS:
            if c.get("id") == call_id:
                c["dismissed"] = True
                return True
    return False


def _tg_api(token: str, method: str, payload: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _tg_send_audio(token: str, chat_id: str, audio_bytes: bytes, caption: str = "", filename: str = "jarvis.mp3") -> bool:
    """Upload MP3 voice alert directly to Telegram using pure stdlib multipart/form-data."""
    boundary = f"----JarvisBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []

    def _field(name: str, value: str) -> None:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )

    _field("chat_id", str(chat_id))
    if caption:
        _field("caption", caption[:900])
    parts.append(
        (
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"audio\"; filename=\"{filename}\"\r\n"
            "Content-Type: audio/mpeg\r\n\r\n"
        ).encode("utf-8")
        + audio_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendAudio",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status == 200
    except Exception:
        return False


def send_telegram_message(
    cfg: dict[str, Any],
    text: str,
    *,
    reply_markup: dict[str, Any] | None = None,
    with_voice: bool = False,
) -> bool:
    rcfg = cfg.get("remote", {})
    token = str(rcfg.get("telegram_bot_token") or "").strip()
    chat_id = str(rcfg.get("telegram_chat_id") or _TG_STATUS.get("chat_id") or "").strip()
    if not token or not chat_id:
        return False
    try:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text[:3800]}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        _tg_api(token, "sendMessage", payload, timeout=10.0)
        if with_voice:
            try:
                from voice import synthesize_speech

                audio_bytes, _ = synthesize_speech(cfg, text[:500])
                _tg_send_audio(token, chat_id, audio_bytes, caption="", filename="jarvis_zprava.mp3")
            except Exception:
                pass
        return True
    except Exception:
        return False


def send_ntfy_push(cfg: dict[str, Any], title: str, message: str, priority: str = "high") -> bool:
    """Optional zero-account push notification via ntfy.sh (works instantly on Android/iOS!)."""
    topic = str((cfg.get("remote") or {}).get("ntfy_topic") or "").strip()
    if not topic:
        return False
    url = topic if topic.startswith("http") else f"https://ntfy.sh/{urllib.parse.quote(topic, safe='')}"
    req = urllib.request.Request(
        url,
        data=message.encode("utf-8"),
        headers={"Title": title.encode("ascii", "ignore").decode("ascii") or "JARVIS", "Priority": priority},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def dispatch_completion_alert(
    cfg: dict[str, Any],
    *,
    title: str,
    message: str,
    call_user: bool = True,
    speak_local: bool = True,
) -> dict[str, Any]:
    """Notify user everywhere: PC speaker + Mobile PWA Incoming Call screen + Telegram voice + ntfy push."""
    cid = f"call_{uuid.uuid4().hex[:8]}"
    entry = {
        "id": cid,
        "title": str(title)[:72],
        "message": str(message)[:500],
        "time": time.strftime("%H:%M:%S"),
        "ts": time.time(),
        "call": bool(call_user),
        "dismissed": False,
    }
    with _LOCK:
        _NOTIFICATIONS.append(entry)
        del _NOTIFICATIONS[:-40]
        if call_user:
            _INCOMING_CALLS.append(entry)
            del _INCOMING_CALLS[:-10]

    # 1) Optional Telegram message + spoken voice note
    threading.Thread(
        target=send_telegram_message,
        args=(cfg, f"📞 {title}\n{message}"),
        kwargs={"with_voice": bool(call_user)},
        daemon=True,
    ).start()

    # 2) Optional ntfy.sh mobile push
    threading.Thread(target=send_ntfy_push, args=(cfg, f"JARVIS: {title}", message), daemon=True).start()

    # 3) Local PC Windows voice announcement
    if speak_local:
        def _speak() -> None:
            try:
                from voice import play_audio_windows, synthesize_speech

                b, mime = synthesize_speech(cfg, f"{title}. {message}")
                play_audio_windows(b, ".wav" if "wav" in mime else ".mp3")
            except Exception:
                pass

        threading.Thread(target=_speak, daemon=True).start()

    return entry


def send_approval_to_phone(cfg: dict[str, Any], approval: dict[str, Any]) -> None:
    """Push interactive Approve / Reject buttons to Telegram + ntfy when a risky PC action waits."""
    aid = approval["id"]
    text = (
        f"🔐 SCHVÁLENÍ AKCE NA PC\n"
        f"Akce: {approval.get('title')}\n"
        f"Detail: {approval.get('description')}\n"
        f"Riziko: {approval.get('risk', 'medium').upper()}"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Povolit", "callback_data": f"apr:yes:{aid}"},
                {"text": "❌ Zamítnout", "callback_data": f"apr:no:{aid}"},
            ]
        ]
    }
    threading.Thread(
        target=send_telegram_message,
        args=(cfg, text),
        kwargs={"reply_markup": markup, "with_voice": False},
        daemon=True,
    ).start()
    threading.Thread(
        target=send_ntfy_push,
        args=(cfg, f"JARVIS Schválení: {approval.get('title')}", approval.get("description") or ""),
        daemon=True,
    ).start()


def start_telegram_bot_loop(
    get_cfg: Callable[[], dict[str, Any]],
    save_cfg: Callable[[dict[str, Any]], dict[str, Any]],
    run_cmd_fn: Callable[[dict[str, Any], str], dict[str, Any]],
    decide_approval_fn: Callable[[str, bool, str], dict[str, Any]],
) -> None:
    """Start background Telegram long-polling bot (auto-activates as soon as bot token is configured)."""
    global _TG_THREAD
    if _TG_THREAD is not None and _TG_THREAD.is_alive():
        return
    _TG_STOP.clear()

    def _loop() -> None:
        offset = 0
        verified_token = ""
        while not _TG_STOP.is_set():
            cfg = get_cfg()
            rcfg = cfg.get("remote", {})
            token = str(rcfg.get("telegram_bot_token") or "").strip()
            allowed_chat = str(rcfg.get("telegram_chat_id") or "").strip()
            if not token:
                with _LOCK:
                    _TG_STATUS["running"] = False
                time.sleep(3.0)
                continue
            try:
                if token != verified_token:
                    me = _tg_api(token, "getMe", {}, timeout=10.0)
                    uname = str((me.get("result") or {}).get("username") or "")
                    verified_token = token
                    with _LOCK:
                        _TG_STATUS.update({"running": True, "bot_username": uname, "last_error": "", "chat_id": allowed_chat})

                res = _tg_api(token, "getUpdates", {"offset": offset, "timeout": 20}, timeout=26.0)
                for upd in res.get("result") or []:
                    offset = max(offset, int(upd.get("update_id", 0)) + 1)

                    # 1) Inline Approval button click
                    cbq = upd.get("callback_query")
                    if isinstance(cbq, dict):
                        cid = str(((cbq.get("message") or {}).get("chat") or {}).get("id") or "")
                        data = str(cbq.get("data") or "")
                        if allowed_chat and cid != allowed_chat:
                            continue
                        if data.startswith("apr:"):
                            _, decision, aid = (data.split(":", 2) + ["", ""])[:3]
                            out = decide_approval_fn(aid, decision == "yes", "telegram")
                            _tg_api(token, "answerCallbackQuery", {"callback_query_id": cbq.get("id"), "text": out.get("summary", "Hotovo")[:180]})
                            _tg_api(token, "sendMessage", {"chat_id": cid, "text": f"{'✅' if decision == 'yes' else '❌'} {out.get('summary', 'Vyřízeno')}"})
                        continue

                    # 2) Text or Voice message from user's phone!
                    msg = upd.get("message")
                    if not isinstance(msg, dict):
                        continue
                    cid = str((msg.get("chat") or {}).get("id") or "")
                    if not cid:
                        continue
                    # Auto-bind first chatting user if chat_id wasn't configured yet
                    if not allowed_chat:
                        allowed_chat = cid
                        save_cfg({"remote": {"telegram_chat_id": cid}})
                        with _LOCK:
                            _TG_STATUS["chat_id"] = cid
                    elif cid != allowed_chat:
                        continue

                    text = str(msg.get("text") or "").strip()
                    # Transcribe Telegram voice note directly via our RTX 5090 Whisper large-v3-turbo!
                    if not text and isinstance(msg.get("voice"), dict):
                        try:
                            fid = str(msg["voice"].get("file_id") or "")
                            finfo = _tg_api(token, "getFile", {"file_id": fid}, timeout=10.0)
                            fpath = str((finfo.get("result") or {}).get("file_path") or "")
                            if fpath:
                                audio_data = urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{fpath}", timeout=15).read()
                                from voice import transcribe_audio_bytes

                                vcfg = cfg.get("voice", {})
                                text = transcribe_audio_bytes(
                                    audio_data,
                                    model_size=str(vcfg.get("stt_model") or "large-v3-turbo"),
                                    device_pref=str(vcfg.get("stt_device") or "auto"),
                                )
                        except Exception:
                            text = ""

                    if not text or text == "/start":
                        _tg_api(token, "sendMessage", {"chat_id": cid, "text": "J.A.R.V.I.S. připojen k tvému PC. Napiš nebo pošli hlasovku!"})
                        continue

                    result = run_cmd_fn(cfg, text)
                    reply = str(result.get("reply") or "Hotovo.")
                    send_telegram_message(cfg, reply, with_voice=bool(msg.get("voice")))
            except Exception as exc:
                with _LOCK:
                    _TG_STATUS["last_error"] = str(exc)[:180]
                time.sleep(4.0)

    _TG_THREAD = threading.Thread(target=_loop, daemon=True, name="jarvis-telegram")
    _TG_THREAD.start()

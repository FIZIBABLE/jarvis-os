"""Low-latency CUDA faster-whisper STT + Multi-engine natural Czech Jarvis TTS."""

from __future__ import annotations

import asyncio
import ctypes
import io
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
_CUDA_DLL_HANDLES: list[Any] = []


def _register_windows_cuda_dlls() -> None:
    """Register CUDA 12/13 DLL folders (e.g. bundled with Ollama or CUDA Toolkit) for CTranslate2."""
    if os.name != "nt":
        return
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    candidates = [
        Path(local_app) / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v12",
        Path(local_app) / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v13",
        Path(local_app) / "Programs" / "Ollama" / "lib" / "ollama",
        Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin"),
        Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.6\bin"),
        Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.4\bin"),
    ]
    current_path = os.environ.get("PATH", "")
    added: list[str] = []
    for folder in candidates:
        if folder.is_dir():
            s = str(folder)
            if hasattr(os, "add_dll_directory"):
                try:
                    _CUDA_DLL_HANDLES.append(os.add_dll_directory(s))
                except OSError:
                    pass
            if s.lower() not in current_path.lower():
                added.append(s)
    if added:
        os.environ["PATH"] = ";".join(added) + ";" + current_path


_register_windows_cuda_dlls()

try:
    import edge_tts  # type: ignore[import-not-found]
except ImportError:
    edge_tts = None

try:
    import av  # type: ignore[import-not-found]
    import ctranslate2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]
except ImportError:
    av = None
    ctranslate2 = None
    np = None
    WhisperModel = None

_STT_LOCK = threading.Lock()
_TRANSCRIBE_LOCK = threading.Lock()
_STT_MODEL: Any = None
_STT_DEVICE_ACTIVE: str = "unloaded"

VOICE_PRESETS: dict[str, dict[str, str]] = {
    "jarvis": {
        "id": "jarvis",
        "label": "J.A.R.V.I.S. HD (Brian — hluboký klidný)",
        "voice": "en-US-BrianMultilingualNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
    },
    "william": {
        "id": "william",
        "label": "J.A.R.V.I.S. Britský HD (William)",
        "voice": "en-AU-WilliamMultilingualNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
    },
    "andrew": {
        "id": "andrew",
        "label": "Andrew HD (přirozený, teplý)",
        "voice": "en-US-AndrewMultilingualNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
    },
    "antonin_cz": {
        "id": "antonin_cz",
        "label": "Antonín CZ (nativní český)",
        "voice": "cs-CZ-AntoninNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
    },
    "ultron": {
        "id": "ultron",
        "label": "U.L.T.R.O.N. HD (hluboký, ostrý)",
        "voice": "en-US-BrianMultilingualNeural",
        "rate": "-4%",
        "pitch": "-8Hz",
    },
    "rose": {
        "id": "rose",
        "label": "R.O.S.E. HD (Ava — přirozený ženský)",
        "voice": "en-US-AvaMultilingualNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
    },
}

_WHISPER_HALLUCINATIONS = re.compile(
    r"^(?:titulky\s+vytvořil.*|děkuji\s+za\s+pozornost\.?|díky\s+za\s+sledování\.?|thank\s+you\s+for\s+watching\.?|thanks\s+for\s+watching\.?|please\s+subscribe\.?|subtitles\s+by.*|\.+|…+)$",
    re.I,
)


def is_tts_available() -> bool:
    return edge_tts is not None


def is_stt_available() -> bool:
    return WhisperModel is not None and av is not None and np is not None


def get_stt_device_info() -> str:
    return _STT_DEVICE_ACTIVE


_LOCAL_TURBO_DIR = Path(__file__).resolve().parent / "data" / "models" / "whisper-large-v3-turbo"


def _local_turbo_ready() -> bool:
    mb = _LOCAL_TURBO_DIR / "model.bin"
    return mb.is_file() and mb.stat().st_size > 1_450_000_000


def _get_stt(model_size: str = "large-v3-turbo", device_pref: str = "auto", *, force_cpu: bool = False) -> Any:
    global _STT_MODEL, _STT_DEVICE_ACTIVE
    if WhisperModel is None:
        raise RuntimeError("faster-whisper není nainstalováno")
    with _STT_LOCK:
        turbo_ready = model_size == "large-v3-turbo" and _local_turbo_ready()
        # Hot-upgrade seamlessly from cached 'small' to 'large-v3-turbo' once local download finishes
        if _STT_MODEL is not None:
            if not (force_cpu and _STT_DEVICE_ACTIVE.startswith("cuda")):
                if not (turbo_ready and not _STT_DEVICE_ACTIVE.endswith("large-v3-turbo")):
                    return _STT_MODEL
        use_cuda = False
        if not force_cpu and device_pref in ("auto", "cuda") and ctranslate2 is not None:
            try:
                use_cuda = ctranslate2.get_cuda_device_count() > 0
            except Exception:
                use_cuda = False
        candidates: list[tuple[str, str]] = []
        if turbo_ready:
            candidates.append((str(_LOCAL_TURBO_DIR), "large-v3-turbo"))
        elif model_size != "large-v3-turbo":
            candidates.append((model_size, model_size))
        candidates.append(("small", "small"))
        if use_cuda:
            _register_windows_cuda_dlls()
            for load_arg, label in candidates:
                try:
                    m = WhisperModel(load_arg, device="cuda", compute_type="float16", local_files_only=(label == "small"))
                    # Self-test transcribe on 0.2s silence so missing cublas64_12.dll is caught immediately
                    if np is not None:
                        segs, _ = m.transcribe(np.zeros(3200, dtype=np.float32), language="cs", vad_filter=False, beam_size=1)
                        list(segs)
                    _STT_MODEL = m
                    _STT_DEVICE_ACTIVE = f"cuda:{label}"
                    return _STT_MODEL
                except Exception:
                    continue
        for load_arg, label in candidates:
            try:
                _STT_MODEL = WhisperModel(
                    load_arg,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=max(4, (os.cpu_count() or 8) // 2),
                    local_files_only=(label == "small"),
                )
                _STT_DEVICE_ACTIVE = f"cpu:{label}"
                return _STT_MODEL
            except Exception:
                continue
        raise RuntimeError(f"Nepodařilo se načíst Whisper model ({model_size})")


def prewarm_stt_async(cfg: dict[str, Any]) -> None:
    """Warm up Whisper CUDA model in background at startup so first voice turn has 0ms cold lag."""
    if not is_stt_available():
        return
    vcfg = cfg.get("voice", {})
    model_size = str(vcfg.get("stt_model") or "large-v3-turbo")
    dev_pref = str(vcfg.get("stt_device") or "auto")

    def _run() -> None:
        try:
            _get_stt(model_size, dev_pref)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


_STT_PHONETIC_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:fet[ýy]\s*p[iíy]lou|faty\s*p[iíy]lou|fati\s*p[iíy]lou|fatih\s*pilov|fatty\s+pillow)\b", re.I), "FattyPillow"),
    (re.compile(r"\b(?:džarvis[iu]?|žarvis[iu]?)\b", re.I), "Jarvisi"),
    (re.compile(r"\b(?:jůťub|jutub|júťub)\b", re.I), "YouTube"),
    (re.compile(r"\b(?:diskord[u]?|diskot[u]?)\b", re.I), "Discord"),
    (re.compile(r"\b(?:epick[áa]\s*mes|epik\s*gejms)\b", re.I), "Epic Games"),
    (re.compile(r"\b(?:spotifaj)\b", re.I), "Spotify"),
    (re.compile(r"\b(?:čat\s*g[eé]p[eé]t[eé])\b", re.I), "ChatGPT"),
]


def _normalize_czech_stt_text(text: str) -> str:
    s = text
    for pat, repl in _STT_PHONETIC_FIXES:
        s = pat.sub(repl, s)
    return s.strip()


def transcribe_audio_bytes(
    audio_bytes: bytes,
    *,
    language: str = "cs",
    model_size: str = "large-v3-turbo",
    device_pref: str = "auto",
) -> str:
    if not audio_bytes or len(audio_bytes) < 1600:
        return ""
    if av is None or np is None:
        raise RuntimeError("Chybí knihovny av / numpy pro dekódování zvuku")
    resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
    chunks: list[Any] = []
    try:
        with av.open(io.BytesIO(audio_bytes), mode="r") as container:
            streams = [s for s in container.streams if s.type == "audio"]
            if not streams:
                return ""
            for frame in container.decode(streams[0]):
                for r in resampler.resample(frame):
                    chunks.append(r.to_ndarray().reshape(-1).astype(np.float32, copy=False))
            for r in resampler.resample(None):
                chunks.append(r.to_ndarray().reshape(-1).astype(np.float32, copy=False))
    except Exception:
        # Truncated or headerless micro-recording from MediaRecorder -> treat as silence instead of HTTP 502
        return ""
    if not chunks:
        return ""
    audio_np = np.concatenate(chunks)
    if audio_np.size < 3200:
        return ""
    # Reject silent/quiet noise clips before invoking Whisper
    rms = float(np.sqrt(np.mean(audio_np * audio_np)))
    if rms < 0.008:
        return ""

    # Pad 250ms silence on both ends & keep vad_filter=False so first Czech consonant ('Otevři', 'Zapni', 'Vypni') is NEVER chopped!
    pad = np.zeros(4000, dtype=np.float32)
    padded_audio = np.concatenate([pad, audio_np, pad])

    transcribe_kwargs = {
        "language": language,
        "vad_filter": False,
        "beam_size": 3,
        "initial_prompt": "Otevři mi Steam, Discord, Epic Games, Spotify, Chrome, YouTube, FattyPillow. Zapni, vypni, zavři, spusť, ukaž mi, najdi, nainstaluj, jo, ano, ne.",
        "no_speech_threshold": 0.65,
        "log_prob_threshold": -0.85,
        "compression_ratio_threshold": 2.2,
        "condition_on_previous_text": False,
    }

    with _TRANSCRIBE_LOCK:
        model = _get_stt(model_size, device_pref)
        try:
            segments, _ = model.transcribe(padded_audio, **transcribe_kwargs)
            text = " ".join(s.text.strip() for s in segments if s.text.strip()).strip()
        except Exception:
            # Seamless permanent hot-fallback to multi-threaded CPU int8 if CUDA runtime fails
            cpu_model = _get_stt(model_size, "cpu", force_cpu=True)
            segments, _ = cpu_model.transcribe(padded_audio, **transcribe_kwargs)
            text = " ".join(s.text.strip() for s in segments if s.text.strip()).strip()

    if not text or len(text) < 2 or _WHISPER_HALLUCINATIONS.match(text):
        return ""
    # Guard against Whisper echoing the prompt itself on low-energy noise
    if "otevři mi steam, discord" in text.lower():
        return ""
    return _normalize_czech_stt_text(text)


def clean_speech_text(text: str, max_chars: int = 800) -> str:
    s = re.sub(r"```[\s\S]*?```", " Kód máš na obrazovce. ", str(text or ""))
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+", " ", s)
    s = re.sub(r"[`*_~#>•⚡✓„“\"]+", " ", s)
    # Clean spoken Czech units while keeping English names/tech terms natural for Multilingual HD voices
    s = re.sub(r"\bkm/h\b", "kilometrů za hodinu", s, flags=re.I)
    s = re.sub(r"\bGB\b", "gigabajtů", s)
    s = re.sub(r"\bMHz\b", "megahertzů", s)
    s = re.sub(r"\bCZK\b", "korun", s)
    s = re.sub(r"\bKč\b", "korun", s)
    s = re.sub(r"\bUSD\b", "dolarů", s)
    s = re.sub(r"\bEUR\b", "eur", s)
    s = re.sub(r"°C", " stupňů Celsia", s)
    s = re.sub(r"%", " procent", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_chars]


async def _edge_synth_async(text: str, voice: str, rate: str, pitch: str) -> bytes:
    if edge_tts is None:
        raise RuntimeError("edge-tts není nainstalováno")
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    out: list[bytes] = []
    async for ch in comm.stream():
        if ch.get("type") == "audio" and isinstance(ch.get("data"), (bytes, bytearray)):
            out.append(bytes(ch["data"]))
    data = b"".join(out)
    if not data:
        raise RuntimeError("edge-tts nevrátilo audio")
    return data


def _elevenlabs_synth(text: str, api_key: str, voice_id: str, model_id: str) -> bytes:
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream?optimize_streaming_latency=4&output_format=mp3_44100_128"
    payload = {
        "text": text,
        "model_id": model_id or "eleven_flash_v2_5",
        "voice_settings": {"stability": 0.45, "similarity_boost": 0.78, "style": 0.18},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read()


def _openai_synth(text: str, api_key: str, voice: str) -> bytes:
    payload = {
        "model": "gpt-4o-mini-tts",
        "voice": voice or "onyx",
        "input": text,
        "instructions": "Mluv přirozenou, klidnou, sebejistou češtinou ve stylu chytrého filmového asistenta J.A.R.V.I.S.e.",
        "response_format": "mp3",
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/speech",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read()


def _local_http_synth(text: str, url: str) -> tuple[bytes, str]:
    payload = {"text": text, "language": "cs"}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=20) as resp:
        ctype = resp.headers.get("Content-Type") or "audio/wav"
        return resp.read(), ctype


_PIPER_VOICE_CACHE: Any = None


def _piper_local_synth(text: str) -> tuple[bytes, str]:
    """100% offline local Czech neural TTS (Piper cs_CZ-jirka-medium) when installed."""
    global _PIPER_VOICE_CACHE
    from piper import PiperVoice  # type: ignore[import-not-found]

    vdir = Path(__file__).resolve().parent / "data" / "voices"
    onnx = vdir / "cs_CZ-jirka-medium.onnx"
    cfg_json = vdir / "cs_CZ-jirka-medium.onnx.json"
    if not onnx.is_file():
        raise FileNotFoundError(f"Chybí Piper hlas: {onnx}")
    if _PIPER_VOICE_CACHE is None:
        _PIPER_VOICE_CACHE = PiperVoice.load(str(onnx), config_path=str(cfg_json) if cfg_json.is_file() else None)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        _PIPER_VOICE_CACHE.synthesize_wav(text, wf)
    return buf.getvalue(), "audio/wav"


def synthesize_speech(cfg: dict[str, Any], text: str, override: dict[str, Any] | None = None) -> tuple[bytes, str]:
    """Return (audio_bytes, mime_type) using the configured engine with automatic clean fallback."""
    vcfg = cfg.get("voice", {})
    ov = override or {}
    cleaned = clean_speech_text(text)
    if not cleaned:
        raise ValueError("Prázdný text")

    engine = str(ov.get("engine") or vcfg.get("engine") or "edge").strip().lower()

    if engine == "piper":
        try:
            return _piper_local_synth(cleaned)
        except Exception:
            pass

    if engine == "elevenlabs" and str(vcfg.get("elevenlabs_api_key") or "").strip():
        try:
            return (
                _elevenlabs_synth(
                    cleaned,
                    str(vcfg["elevenlabs_api_key"]).strip(),
                    str(vcfg.get("elevenlabs_voice_id") or "JBFqnCBsd6RMkjVDRZzb").strip(),
                    str(vcfg.get("elevenlabs_model") or "eleven_flash_v2_5").strip(),
                ),
                "audio/mpeg",
            )
        except Exception:
            pass

    if engine == "openai" and str(vcfg.get("openai_api_key") or "").strip():
        try:
            return (
                _openai_synth(
                    cleaned,
                    str(vcfg["openai_api_key"]).strip(),
                    str(vcfg.get("openai_voice") or "onyx").strip(),
                ),
                "audio/mpeg",
            )
        except Exception:
            pass

    if engine == "local_http" and str(vcfg.get("local_tts_url") or "").strip():
        try:
            return _local_http_synth(cleaned, str(vcfg["local_tts_url"]).strip())
        except Exception:
            pass

    # Clean natural zero-config fallback (no metallic pitch distortion!)
    preset_id = str(ov.get("preset") or vcfg.get("preset") or "jarvis")
    preset = VOICE_PRESETS.get(preset_id, VOICE_PRESETS["jarvis"])
    voice = str(ov.get("voice") or vcfg.get("voice") or preset["voice"])
    rate = str(ov.get("rate") or vcfg.get("rate") or preset["rate"])
    pitch = str(ov.get("pitch") or vcfg.get("pitch") or preset["pitch"])
    return asyncio.run(_edge_synth_async(cleaned, voice, rate, pitch)), "audio/mpeg"


# ==================== NATIVE WINDOWS STUDIO AUDIO PLAYER (48kHz PCM WAV via winmm.dll) ====================
# Decodes MP3/WAV cleanly via PyAV to 48kHz 16-bit PCM WAV with studio warmth + zero-gap prefetch cache.

_WIN_PLAY_LOCK = threading.Lock()
_WIN_STOP_EVENT = threading.Event()
_WIN_PLAY_GEN = 0
_CLIP_LOCK = threading.Lock()
_PREPARED_CLIPS: dict[str, tuple[int, bytes]] = {}


def get_windows_audio_gen() -> int:
    return _WIN_PLAY_GEN


def stop_windows_audio() -> None:
    """Immediately interrupt any active or prefetched Windows speaker playback (instant barge-in)."""
    global _WIN_PLAY_GEN
    _WIN_PLAY_GEN += 1
    _WIN_STOP_EVENT.set()
    with _CLIP_LOCK:
        _PREPARED_CLIPS.clear()


def _decode_to_clean_wav(audio_bytes: bytes) -> bytes | None:
    """Decode MP3/OGG/WAV to studio-mastered 48kHz 16-bit PCM WAV (warm soft limiter, zero pops/clicks)."""
    if av is None or np is None:
        return None
    try:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=48000)
        parts: list[Any] = []
        with av.open(io.BytesIO(audio_bytes), mode="r") as container:
            streams = [s for s in container.streams if s.type == "audio"]
            if not streams:
                return None
            for frame in container.decode(streams[0]):
                for r in resampler.resample(frame):
                    parts.append(r.to_ndarray().reshape(-1).astype(np.float32, copy=False))
            for r in resampler.resample(None):
                parts.append(r.to_ndarray().reshape(-1).astype(np.float32, copy=False))
        if not parts:
            return None
        samples = np.concatenate(parts)
        if samples.size < 200:
            return None
        # Remove DC offset, normalize peak gently, and apply silky analog-style soft limiter
        samples = samples - float(np.mean(samples))
        peak = float(np.max(np.abs(samples)))
        if peak > 0.01:
            gain = min(1.35, 0.88 / peak)
            samples = np.tanh(samples * gain * 1.12) / 1.12
        samples = np.clip(samples * 0.94, -0.98, 0.98)
        # Smooth 8ms fade-in / 16ms fade-out + 30ms natural tail so Windows never clicks or truncates
        fi = min(384, samples.size // 4)
        fo = min(768, samples.size // 4)
        if fi > 0:
            samples[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
        if fo > 0:
            samples[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
        # 25ms clean silence lead-in (prevents Windows/Bluetooth DAC from clipping first syllable) + 30ms tail
        samples = np.concatenate([np.zeros(1200, dtype=np.float32), samples, np.zeros(1440, dtype=np.float32)])
        pcm = (samples * 32767.0).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(48000)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue()
    except Exception:
        return None


def prepare_windows_clip(cfg: dict[str, Any], text: str, override: dict[str, Any] | None = None) -> str | None:
    """Synthesize & studio-master a sentence into RAM ahead of time so playback has 0ms inter-sentence gap."""
    req_gen = _WIN_PLAY_GEN
    audio_bytes, mime = synthesize_speech(cfg, text, override=override)
    if req_gen != _WIN_PLAY_GEN:
        return None
    wav_bytes = _decode_to_clean_wav(audio_bytes) or audio_bytes
    if req_gen != _WIN_PLAY_GEN:
        return None
    clip_id = f"clip_{uuid.uuid4().hex[:10]}"
    with _CLIP_LOCK:
        if len(_PREPARED_CLIPS) > 16:
            for k in list(_PREPARED_CLIPS.keys())[:8]:
                _PREPARED_CLIPS.pop(k, None)
        _PREPARED_CLIPS[clip_id] = (req_gen, wav_bytes)
    return clip_id


def play_prepared_clip(clip_id: str) -> bool:
    """Play a prefetched 48kHz studio WAV clip from RAM immediately (0ms synthesis stall)."""
    with _CLIP_LOCK:
        entry = _PREPARED_CLIPS.pop(clip_id, None)
    if not entry:
        return False
    req_gen, wav_bytes = entry
    return play_audio_windows(wav_bytes, ext=".wav", expected_gen=req_gen, already_wav=True)


def play_audio_windows(
    audio_bytes: bytes,
    ext: str = ".mp3",
    *,
    expected_gen: int | None = None,
    already_wav: bool = False,
) -> bool:
    """Play studio 48kHz PCM WAV on Windows speakers via winmm.dll with zero-race instant stop."""
    if os.name != "nt" or not audio_bytes:
        return False
    my_gen = _WIN_PLAY_GEN if expected_gen is None else expected_gen
    if my_gen != _WIN_PLAY_GEN:
        return False
    wav_bytes = audio_bytes if already_wav else _decode_to_clean_wav(audio_bytes)
    play_bytes = wav_bytes if wav_bytes else audio_bytes
    play_ext = ".wav" if wav_bytes else ext
    if my_gen != _WIN_PLAY_GEN:
        return False
    with _WIN_PLAY_LOCK:
        if my_gen != _WIN_PLAY_GEN:
            return False
        _WIN_STOP_EVENT.clear()
        tmp_path = Path(tempfile.gettempdir()) / f"jarvis_tts_{uuid.uuid4().hex[:8]}{play_ext}"
        alias = f"jtts_{uuid.uuid4().hex[:6]}"
        mci = ctypes.windll.winmm.mciSendStringW  # type: ignore[attr-defined]
        buf = ctypes.create_unicode_buffer(256)
        try:
            tmp_path.write_bytes(play_bytes)
            mtype = "waveaudio" if play_ext.lower() == ".wav" else "mpegvideo"
            if mci(f'open "{tmp_path}" type {mtype} alias {alias}', buf, 256, 0) != 0:
                return False
            if mci(f"play {alias}", buf, 256, 0) != 0:
                mci(f"close {alias}", buf, 256, 0)
                return False
            while not _WIN_STOP_EVENT.is_set() and my_gen == _WIN_PLAY_GEN:
                mci(f"status {alias} mode", buf, 256, 0)
                mode = (buf.value or "").strip().lower()
                if mode != "playing":
                    break
                time.sleep(0.025)
            mci(f"stop {alias}", buf, 256, 0)
            mci(f"close {alias}", buf, 256, 0)
            return True
        except Exception:
            try:
                mci(f"close {alias}", buf, 256, 0)
            except Exception:
                pass
            return False
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

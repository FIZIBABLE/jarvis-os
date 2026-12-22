/* J.A.R.V.I.S. — Minimalist Spatial Voice AI · 3D WebGL Orb · Wake-Word · Full-Stack Barge-In · Huw Cards */

const app = {
  theme: localStorage.getItem("jarvis_theme") || "jarvis",
  handsFree: localStorage.getItem("jarvis_handsfree") === "1",
  wakeWordMode: localStorage.getItem("jarvis_wake") === "1",
  audioOutput: localStorage.getItem("jarvis_audio_output") || "windows", // 'windows' (always audible) | 'browser'
  chimes: localStorage.getItem("jarvis_chimes") !== "0",
  awakeUntil: 0,
  selectedModel: "auto",
  config: null,
  orbState: "idle", // idle | ambient | listening | thinking | tool_calling | speaking
  audioLevel: 0,
  cards: [],
  topZ: 20,
  busy: false,
  cmdAbort: null,
  listening: false,
  speaking: false,
  mediaStream: null,
  mediaRecorder: null,
  micCtx: null,
  micAnalyser: null,
  vadTimer: null,
  audioChunks: [],
  playCtx: null,
  playInput: null,
  playAnalyser: null,
  playSource: null,
  currentAudio: null,
  currentAudioUrl: null,
  ttsQueue: [],
  ttsPlaying: false,
  ttsGenerationId: 0,
  saveTimer: null,
  captionFadeTimer: null,
  streamedReplyBuf: "",
  lastUserText: "",
};

const dom = {
  stage: document.getElementById("stage"),
  dropBanner: document.getElementById("drop-banner"),
  wakeDotBtn: document.getElementById("wake-dot-btn"),
  arrangeBtn: document.getElementById("arrange-btn"),
  clearBtn: document.getElementById("clear-btn"),
  paletteBtn: document.getElementById("palette-btn"),
  orbBtn: document.getElementById("orb-btn"),
  orbCanvas: document.getElementById("orb-canvas"),
  toolWhisper: document.getElementById("tool-whisper"),
  caption: document.getElementById("caption"),
  idleCue: document.getElementById("idle-cue"),
  lightbox: document.getElementById("lightbox"),
  lightboxImg: document.getElementById("lightbox-img"),
  paletteBackdrop: document.getElementById("palette-backdrop"),
  paletteForm: document.getElementById("palette-form"),
  paletteInput: document.getElementById("palette-input"),
  palWakeBtn: document.getElementById("pal-wake-btn"),
  palHandsfreeBtn: document.getElementById("pal-handsfree-btn"),
  palOutputBtn: document.getElementById("pal-output-btn"),
  palChimesBtn: document.getElementById("pal-chimes-btn"),
  palThemeBtn: document.getElementById("pal-theme-btn"),
  palTestVoice: document.getElementById("pal-test-voice"),
  palSaveCfg: document.getElementById("pal-save-cfg"),
  paletteStatus: document.getElementById("palette-status"),
  paletteSkills: document.getElementById("palette-skills"),
  cfgModel: document.getElementById("cfg-model"),
  cfgVoiceEngine: document.getElementById("cfg-voice-engine"),
  cfgVoicePreset: document.getElementById("cfg-voice-preset"),
  cfgSttInfo: document.getElementById("cfg-stt-info"),
  cfgElevenBox: document.getElementById("cfg-eleven-box"),
  cfgElevenKey: document.getElementById("cfg-eleven-key"),
  cfgElevenVoice: document.getElementById("cfg-eleven-voice"),
  cfgOpenaiBox: document.getElementById("cfg-openai-box"),
  cfgOpenaiKey: document.getElementById("cfg-openai-key"),
  cfgOpenaiVoice: document.getElementById("cfg-openai-voice"),
  cfgLocalTtsBox: document.getElementById("cfg-local-tts-box"),
  cfgLocalTtsUrl: document.getElementById("cfg-local-tts-url"),
  cfgTgToken: document.getElementById("cfg-tg-token"),
  cfgNtfyTopic: document.getElementById("cfg-ntfy-topic"),
  cfgWolMac: document.getElementById("cfg-wol-mac"),
  palTestCall: document.getElementById("pal-test-call"),
};

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function applyTheme(t) {
  app.theme = (t === "rose" || t === "ultron") ? t : "jarvis";
  localStorage.setItem("jarvis_theme", app.theme);
  document.documentElement.setAttribute("data-theme", app.theme);
  dom.palThemeBtn.textContent = app.theme === "ultron" ? "Orb: ULTRON" : app.theme === "rose" ? "Orb: ROSE" : "Orb: JARVIS";
}

function syncModeBadges() {
  dom.palWakeBtn.textContent = app.wakeWordMode ? "Wake „Jarvisi“: ZAP" : "Wake „Jarvisi“: VYP";
  dom.palHandsfreeBtn.textContent = app.handsFree ? "Hands-free: ZAP" : "Hands-free: VYP";
  dom.palOutputBtn.textContent = app.audioOutput === "windows" ? "Zvuk: Windows" : "Zvuk: Prohlížeč";
  dom.palChimesBtn.textContent = app.chimes ? "Zvuky UI: ZAP" : "Zvuky UI: VYP";
  dom.wakeDotBtn.classList.toggle("wake-on", app.wakeWordMode);
  dom.idleCue.textContent = app.wakeWordMode
    ? "Řekni „Jarvisi…“ · Mezerník · Ctrl+K"
    : "Mezerník · mluv · Ctrl+K · příkazy";
}

function syncLayoutMode() {
  const hasCards = app.cards.length > 0;
  document.documentElement.setAttribute("data-layout", hasCards ? "cards" : "center");
  dom.arrangeBtn.classList.toggle("hidden", !hasCards);
  dom.clearBtn.classList.toggle("hidden", !hasCards);
}

function showCaption(userText, jarvisText, { persist = false } = {}) {
  clearTimeout(app.captionFadeTimer);
  if (!userText && !jarvisText) {
    dom.caption.classList.add("hidden");
    return;
  }
  dom.caption.innerHTML =
    (userText ? `<span class="cap-user">${esc(userText)}</span>` : "") +
    (jarvisText ? `<span>${esc(jarvisText)}</span>` : "");
  dom.caption.classList.remove("hidden");
  dom.caption.style.opacity = "1";
  dom.idleCue.style.opacity = "0";

  if (!persist) {
    app.captionFadeTimer = setTimeout(() => {
      if (app.orbState === "idle" || app.orbState === "ambient") {
        dom.caption.style.opacity = "0";
        setTimeout(() => {
          if (app.orbState === "idle" || app.orbState === "ambient") {
            dom.caption.classList.add("hidden");
            dom.idleCue.style.opacity = "";
          }
        }, 380);
      }
    }, 6800);
  }
}

function showToolWhisper(text) {
  if (!text) {
    dom.toolWhisper.classList.add("hidden");
    return;
  }
  dom.toolWhisper.textContent = text;
  dom.toolWhisper.classList.remove("hidden");
}

/* ==================== SUBTLE STARK-LAB MICRO-CHIMES ==================== */
function playChime(kind) {
  if (!app.chimes) return;
  try {
    const ctx = ensurePlayContext();
    const now = ctx.currentTime;
    const g = ctx.createGain();
    g.connect(ctx.destination);

    if (kind === "listen") {
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(520, now);
      osc.frequency.exponentialRampToValueAtTime(760, now + 0.09);
      g.gain.setValueAtTime(0.001, now);
      g.gain.linearRampToValueAtTime(0.032, now + 0.015);
      g.gain.exponentialRampToValueAtTime(0.0001, now + 0.13);
      osc.connect(g);
      osc.start(now);
      osc.stop(now + 0.14);
    } else if (kind === "card") {
      const osc = ctx.createOscillator();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(660, now);
      osc.frequency.exponentialRampToValueAtTime(880, now + 0.06);
      g.gain.setValueAtTime(0.001, now);
      g.gain.linearRampToValueAtTime(0.02, now + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, now + 0.09);
      osc.connect(g);
      osc.start(now);
      osc.stop(now + 0.1);
    } else if (kind === "timer") {
      [587.33, 739.99, 880].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gn = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + i * 0.16);
        gn.gain.setValueAtTime(0.001, now + i * 0.16);
        gn.gain.linearRampToValueAtTime(0.065, now + i * 0.16 + 0.02);
        gn.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.16 + 0.45);
        osc.connect(gn);
        gn.connect(ctx.destination);
        osc.start(now + i * 0.16);
        osc.stop(now + i * 0.16 + 0.48);
      });
    }
  } catch {}
}

/* ==================== 3D WEBGL ORB 60FPS ANIMATION LOOP ==================== */
const webglOrb = window.createJarvisWebGLOrb(dom.orbCanvas);
const fftBuf = new Uint8Array(256);

function orbLoop() {
  let lvl = 0;
  if ((app.orbState === "listening" || app.orbState === "ambient") && app.micAnalyser) {
    app.micAnalyser.getByteTimeDomainData(fftBuf);
    let sum = 0;
    for (let i = 0; i < fftBuf.length; i++) {
      const v = (fftBuf[i] - 128) / 128;
      sum += v * v;
    }
    lvl = Math.min(1.0, Math.sqrt(sum / fftBuf.length) * 5.8);
  } else if (app.orbState === "speaking") {
    const t = performance.now() / 1000;
    lvl = 0.34 + Math.abs(Math.sin(t * 9.5)) * 0.32 + Math.abs(Math.sin(t * 15.2)) * 0.18;
  }
  app.audioLevel += (lvl - app.audioLevel) * 0.28;
  webglOrb.render(app.orbState, app.theme, app.audioLevel);
  requestAnimationFrame(orbLoop);
}
requestAnimationFrame(orbLoop);

/* ==================== STUDIO-MASTERED GAPLESS STREAMING TTS ==================== */
function ensurePlayContext() {
  if (!app.playCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    const ctx = new AC();
    const lowShelf = ctx.createBiquadFilter();
    lowShelf.type = "lowshelf";
    lowShelf.frequency.value = 160;
    lowShelf.gain.value = 1.8;

    const presence = ctx.createBiquadFilter();
    presence.type = "peaking";
    presence.frequency.value = 3100;
    presence.Q.value = 1.1;
    presence.gain.value = 1.4;

    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -18;
    comp.ratio.value = 3.2;

    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512;

    lowShelf.connect(presence);
    presence.connect(comp);
    comp.connect(analyser);
    analyser.connect(ctx.destination);

    app.playCtx = ctx;
    app.playInput = lowShelf;
    app.playAnalyser = analyser;
  }
  if (app.playCtx.state === "suspended") app.playCtx.resume().catch(() => {});
  return app.playCtx;
}

function stopSpeaking() {
  const wasActive = app.speaking || app.ttsPlaying || app.ttsQueue.length > 0 || !!app.ttsAbort;
  app.ttsGenerationId += 1;
  app.ttsQueue = [];
  app.ttsPlaying = false;
  app.speaking = false;
  if (app.ttsAbort) {
    try { app.ttsAbort.abort(); } catch {}
    app.ttsAbort = null;
  }
  let stopPromise = Promise.resolve();
  if (wasActive && app.audioOutput === "windows") {
    stopPromise = fetch("/api/tts/stop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
      keepalive: true,
    }).catch(() => {});
  }
  if (app.currentAudio) {
    try { app.currentAudio.pause(); app.currentAudio.src = ""; } catch {}
    app.currentAudio = null;
  }
  if (app.currentAudioUrl) {
    try { URL.revokeObjectURL(app.currentAudioUrl); } catch {}
    app.currentAudioUrl = null;
  }
  if ("speechSynthesis" in window) {
    try { window.speechSynthesis.cancel(); } catch {}
  }
  if (!app.listening && !app.busy) app.orbState = "idle";
  return stopPromise;
}

function enqueueSpeechChunk(text, override = null) {
  const clean = String(text || "").trim();
  if (!clean) return;
  const genId = app.ttsGenerationId;
  if (app.audioOutput === "windows") {
    // Gapless prefetch: immediately synthesize & master into 48kHz RAM WAV while previous sentence plays!
    const preparePromise = fetch("/api/tts/prepare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean, ...(override || {}) }),
    })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null);
    app.ttsQueue.push({ genId, text: clean, override, preparePromise, windowsDirect: true });
    if (!app.ttsPlaying) drainSpeechQueue();
    return;
  }
  const promise = fetch("/api/tts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: clean, ...(override || {}) }),
  })
    .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`TTS ${r.status}`))))
    .catch(() => null);

  app.ttsQueue.push({ genId, text: clean, promise, windowsDirect: false });
  if (!app.ttsPlaying) drainSpeechQueue();
}

async function drainSpeechQueue() {
  app.ttsPlaying = true;
  app.speaking = true;
  app.orbState = "speaking";

  while (app.ttsQueue.length > 0) {
    const item = app.ttsQueue.shift();
    if (!item || item.genId !== app.ttsGenerationId) break;

    if (item.windowsDirect) {
      const prep = item.preparePromise ? await item.preparePromise : null;
      if (item.genId !== app.ttsGenerationId) break;
      const ac = new AbortController();
      app.ttsAbort = ac;
      try {
        if (prep && prep.clip_id) {
          await fetch("/api/tts/play", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: ac.signal,
            body: JSON.stringify({ clip_id: prep.clip_id }),
          });
        } else {
          await fetch("/api/tts/speak", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: ac.signal,
            body: JSON.stringify({ text: item.text, ...(item.override || {}) }),
          });
        }
      } catch {} finally {
        if (app.ttsAbort === ac) app.ttsAbort = null;
      }
      if (item.genId !== app.ttsGenerationId) break;
      continue;
    }

    const blob = await item.promise;
    if (item.genId !== app.ttsGenerationId) break;

    let played = false;
    if (blob && blob.size > 200) {
      const url = URL.createObjectURL(blob);
      app.currentAudioUrl = url;
      const audio = new Audio(url);
      audio.volume = 1.0;
      app.currentAudio = audio;
      try {
        await new Promise((resolve, reject) => {
          audio.onended = resolve;
          audio.onerror = reject;
          const p = audio.play();
          if (p && typeof p.then === "function") p.catch(reject);
        });
        played = true;
      } catch {} finally {
        if (app.currentAudio === audio) app.currentAudio = null;
        if (app.currentAudioUrl === url) {
          URL.revokeObjectURL(url);
          app.currentAudioUrl = null;
        }
      }
    }

    if (!played && "speechSynthesis" in window && item.genId === app.ttsGenerationId) {
      await new Promise((resolve) => {
        const u = new SpeechSynthesisUtterance(item.text);
        u.lang = "cs-CZ";
        u.rate = 1.06;
        u.onend = resolve;
        u.onerror = resolve;
        window.speechSynthesis.speak(u);
      });
    }
  }

  const finishedCleanly = app.ttsPlaying;
  app.ttsPlaying = false;
  app.speaking = false;
  if (!app.busy && !app.listening) {
    app.orbState = "idle";
    if (finishedCleanly) {
      if (app.handsFree) setTimeout(() => { if (app.handsFree && !app.busy && !app.speaking && !app.ttsPlaying && !app.listening) startListening({ ambient: false }); }, 750);
      else if (app.wakeWordMode) {
        app.awakeUntil = Date.now() + 15000;
        setTimeout(() => { if (app.wakeWordMode && !app.busy && !app.speaking && !app.ttsPlaying && !app.listening) startListening({ ambient: true }); }, 900);
      }
    }
  }
}

/* ==================== FAST CUDA WHISPER VOICE INPUT + WAKE WORD + FULL BARGE-IN ==================== */
function stopListening(discard = false) {
  app.listening = false;
  if (app.vadTimer) { clearInterval(app.vadTimer); app.vadTimer = null; }
  if (app.mediaRecorder && app.mediaRecorder.state !== "inactive") {
    app.mediaRecorder._discard = discard;
    try { app.mediaRecorder.stop(); } catch {}
  }
  if (app.micCtx) { try { app.micCtx.close(); } catch {} app.micCtx = null; app.micAnalyser = null; }
  if (app.mediaStream) { app.mediaStream.getTracks().forEach((t) => t.stop()); app.mediaStream = null; }
  if (!app.busy && !app.speaking) app.orbState = "idle";
}

function stripWakeWord(text) {
  const m = text.match(/^(?:hej\s+|ahoj\s+|čau\s+|cau\s+)?(?:jarvisi|jarvis|džarvisi|džarvis|rose|rouz)[\s,.:!?-]*(.*)$/i);
  if (m) return { matched: true, remainder: (m[1] || "").trim() };
  const inside = text.match(/\b(?:jarvisi|jarvis|džarvisi|džarvis)\b[\s,.:!?-]*(.*)$/i);
  if (inside) return { matched: true, remainder: (inside[1] || "").trim() };
  return { matched: false, remainder: text };
}

async function startListening({ ambient = false } = {}) {
  // Never start ambient listening while Jarvis is speaking or busy
  if (ambient && (app.speaking || app.ttsPlaying || app.busy)) return;
  // Full-stack Barge-In: abort any active LLM request AND cut speaking completely BEFORE opening mic!
  const wasSpeaking = app.speaking || app.ttsPlaying || app.ttsQueue.length > 0;
  if (app.cmdAbort) {
    try { app.cmdAbort.abort(); } catch {}
    app.cmdAbort = null;
    app.busy = false;
  }
  await stopSpeaking();
  stopListening(true);
  if (wasSpeaking) {
    // Brief echo-decay wait so zero speaker tail leaks into the microphone
    await new Promise((r) => setTimeout(r, 140));
  }
  ensurePlayContext();
  if (!ambient) playChime("listen");

  if (!navigator.mediaDevices?.getUserMedia) {
    if (!ambient) showCaption("", "Prohlížeč nepovolil mikrofon — stiskni Ctrl+K.");
    return;
  }

  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (err) {
    if (!ambient) showCaption("", `Mikrofon není dostupný: ${err.message || err.name}`);
    return;
  }

  app.mediaStream = stream;
  app.audioChunks = [];
  app.listening = true;
  app.orbState = ambient ? "ambient" : "listening";
  if (!ambient) showCaption("", "Poslouchám…", { persist: true });

  const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m)) || "";
  const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
  rec._discard = false;
  app.mediaRecorder = rec;
  rec.ondataavailable = (e) => { if (e.data?.size) app.audioChunks.push(e.data); };

  rec.onstop = async () => {
    const chunks = app.audioChunks.slice();
    const discard = !!rec._discard;
    app.audioChunks = [];
    app.mediaRecorder = null;
    if (discard || !chunks.length) {
      if (!app.busy && !app.speaking) app.orbState = "idle";
      return;
    }
    const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
    if (blob.size < 1600) {
      if (!app.busy && !app.speaking) app.orbState = "idle";
      if (ambient && app.wakeWordMode) setTimeout(() => { if (app.wakeWordMode && !app.busy && !app.speaking && !app.listening) startListening({ ambient: true }); }, 900);
      return;
    }
    if (!ambient) app.orbState = "thinking";
    try {
      const r = await fetch("/api/stt", {
        method: "POST",
        headers: { "Content-Type": blob.type || "audio/webm" },
        body: blob,
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "STT chyba");
      const rawText = (d.text || "").trim();

      if (ambient) {
        if (!rawText) {
          if (app.wakeWordMode && !app.busy && !app.speaking) startListening({ ambient: true });
          return;
        }
        const wake = stripWakeWord(rawText);
        const withinActiveWindow = Date.now() < app.awakeUntil;
        if (wake.matched) {
          playChime("listen");
          app.awakeUntil = Date.now() + 18000;
          if (wake.remainder) await sendCommand(wake.remainder);
          else {
            showCaption("", "Poslouchám…", { persist: true });
            startListening({ ambient: false });
          }
        } else if (withinActiveWindow) {
          await sendCommand(rawText);
        } else if (app.wakeWordMode) {
          startListening({ ambient: true });
        }
        return;
      }

      if (rawText) {
        const cleaned = stripWakeWord(rawText);
        await sendCommand(cleaned.matched && cleaned.remainder ? cleaned.remainder : rawText);
      } else {
        app.orbState = "idle";
        showCaption("", "");
        if (app.wakeWordMode) startListening({ ambient: true });
      }
    } catch (err) {
      app.orbState = "idle";
      if (!ambient) showCaption("", `Přepis řeči selhal: ${err.message}`);
      else if (app.wakeWordMode) setTimeout(() => { if (app.wakeWordMode && !app.busy && !app.listening) startListening({ ambient: true }); }, 1500);
    }
  };

  rec.start();

  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    const ctx = new AC();
    app.micCtx = ctx;
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    ctx.createMediaStreamSource(stream).connect(analyser);
    app.micAnalyser = analyser;
    const buf = new Uint8Array(analyser.fftSize);
    let speechFrames = 0;
    let heardSpeech = false;
    let lastSpeechAt = Date.now();
    const startedAt = Date.now();

    app.vadTimer = setInterval(() => {
      if (!app.listening) return;
      analyser.getByteTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) {
        const v = (buf[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / buf.length);
      const now = Date.now();
      if (rms > (ambient ? 0.04 : 0.028)) {
        speechFrames += 1;
        lastSpeechAt = now;
        if (speechFrames >= 3) heardSpeech = true; // require >=150ms real speech, ignore clicks/pops
      } else if (!heardSpeech) {
        speechFrames = 0;
      }
      if (heardSpeech && now - lastSpeechAt > (ambient ? 950 : 1400)) {
        stopListening(false);
      } else if (!heardSpeech && now - startedAt > (ambient ? 12000 : 10000)) {
        stopListening(true);
        if (!ambient) showCaption("", "");
        if (ambient && app.wakeWordMode) setTimeout(() => { if (app.wakeWordMode && !app.busy && !app.speaking && !app.listening) startListening({ ambient: true }); }, 600);
      } else if (now - startedAt > 25000) {
        stopListening(false);
      }
    }, 50);
  } catch {}
}

/* ==================== STREAMING COMMAND EXECUTION ==================== */
async function sendCommand(rawText) {
  const cmd = String(rawText || "").trim();
  if (!cmd) return;
  if (app.cmdAbort) { try { app.cmdAbort.abort(); } catch {} }
  const controller = new AbortController();
  app.cmdAbort = controller;
  app.busy = true;
  stopSpeaking();
  ensurePlayContext();
  app.orbState = "thinking";
  app.lastUserText = cmd;
  app.streamedReplyBuf = "";
  showCaption(cmd, "", { persist: true });
  showToolWhisper("");

  let spawnedThisTurn = 0;

  try {
    const res = await fetch("/api/command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        command: cmd,
        model: app.selectedModel,
        existing_cards: app.cards.map((c) => ({ id: c.id, type: c.type, title: c.title })),
      }),
    });
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);

    const reader = res.body.getReader();
    const dec = new TextDecoder("utf-8");
    let buf = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const frames = buf.split("\n\n");
      buf = frames.pop() || "";

      for (const frame of frames) {
        let ev = "message", dataStr = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event:")) ev = line.slice(6).trim();
          else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
        }
        if (!dataStr) continue;
        let payload;
        try { payload = JSON.parse(dataStr); } catch { continue; }

        if (ev === "status") {
          if (!app.speaking) app.orbState = payload.phase || "thinking";
        } else if (ev === "tool_start") {
          if (!app.speaking) app.orbState = "tool_calling";
          showToolWhisper(`${payload.label || payload.tool}…`);
        } else if (ev === "tool_result") {
          showToolWhisper(`${payload.label || payload.tool} · ${payload.duration_ms || 0} ms`);
          setTimeout(() => showToolWhisper(""), 2200);
        } else if (ev === "card") {
          spawnedThisTurn += 1;
          upsertCard(payload);
          playChime("card");
        } else if (ev === "canvas_action") {
          if (payload.action === "clear") clearCanvas();
          else if (payload.action === "arrange") arrangeGrid();
          else if (payload.action === "close_type") app.cards.filter((c) => c.type === payload.card_type).forEach((c) => removeCard(c.id));
        } else if (ev === "persona_change") {
          if (payload.persona) applyTheme(payload.persona);
        } else if (ev === "delta") {
          app.streamedReplyBuf += payload.text || "";
          showCaption(app.lastUserText, app.streamedReplyBuf, { persist: true });
        } else if (ev === "speak_chunk") {
          enqueueSpeechChunk(payload.text);
        } else if (ev === "reply") {
          showCaption(app.lastUserText, payload.text || app.streamedReplyBuf, { persist: false });
        } else if (ev === "error") {
          showCaption("", payload.error || "Chyba příkazu");
        }
      }
    }

    if (spawnedThisTurn >= 1) arrangeGrid();
    app.busy = false;
    app.cmdAbort = null;
    if (!app.speaking && !app.ttsPlaying && !app.listening) {
      app.orbState = "idle";
      if (app.handsFree) startListening({ ambient: false });
      else if (app.wakeWordMode) startListening({ ambient: true });
    }
  } catch (err) {
    app.busy = false;
    app.cmdAbort = null;
    if (err.name === "AbortError") return;
    app.orbState = "idle";
    showToolWhisper("");
    showCaption("", err.message || String(err));
  }
}

/* ==================== SPATIAL CARDS & RICH HUW RENDERERS ==================== */
function stageSize() {
  return { w: window.innerWidth, h: window.innerHeight };
}

function scheduleSave() {
  clearTimeout(app.saveTimer);
  app.saveTimer = setTimeout(() => {
    fetch("/api/state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cards: app.cards }),
    }).catch(() => {});
  }, 300);
}

function findOpenSpot(w, h) {
  const { w: sw, h: sh } = stageSize();
  const pad = 18;
  const cols = Math.max(2, Math.floor((sw - pad * 2) / 340));
  const cellW = Math.floor((sw - pad * (cols + 1)) / cols);
  let best = { x: pad, y: pad, overlap: Infinity };

  for (let row = 0; row < 4; row++) {
    for (let col = 0; col < cols; col++) {
      const cx = pad + col * (cellW + pad);
      const cy = pad + row * (260 + pad);
      if (cx + w > sw - 12 && col > 0) continue;
      if (cy + h > sh - 12 && row > 0) continue;
      const hitsOrb = cx + w > sw - 155 && cy + h > sh - 145;
      let area = hitsOrb ? 140000 : 0;
      for (const c of app.cards) {
        const ox = Math.max(0, Math.min(cx + w, c.x + c.w) - Math.max(cx, c.x));
        const oy = Math.max(0, Math.min(cy + h, c.y + c.h) - Math.max(cy, c.y));
        area += ox * oy;
      }
      if (area < best.overlap) {
        best = { x: cx, y: cy, overlap: area };
        if (area === 0) return { x: Math.min(cx, Math.max(pad, sw - w - pad)), y: Math.min(cy, Math.max(pad, sh - h - pad)) };
      }
    }
  }
  const j = (app.cards.length % 5) * 18;
  return { x: Math.min(Math.max(pad, best.x + j), Math.max(pad, sw - w - pad)), y: Math.min(Math.max(pad, best.y + j), Math.max(pad, sh - h - pad)) };
}

function arrangeGrid() {
  if (!app.cards.length) return;
  const { w: sw, h: sh } = stageSize();
  const pad = 16;
  const n = app.cards.length;
  const cols = n === 1 ? 1 : n <= 2 ? 2 : n <= 4 ? 2 : n <= 6 ? 3 : 4;
  const rows = Math.ceil(n / cols);
  // Always reserve bottom 148px for docked 112px Orb + horizontal caption so cards NEVER overlap them
  const usableH = Math.max(260, sh - 148);
  const maxW = n === 1 ? Math.min(640, sw - 64) : Math.floor((sw - pad * (cols + 1)) / cols);
  const idealH = n <= 2 ? Math.min(460, Math.floor(usableH * 0.78)) : Math.floor((usableH - pad * (rows + 1)) / rows);
  const cardH = Math.max(190, Math.min(460, idealH));
  const startX = n === 1 ? Math.floor((sw - maxW) / 2) : pad;
  const startY = n <= 2 ? Math.max(pad, Math.floor((usableH - cardH) / 2)) : pad;

  app.cards.forEach((c, i) => {
    c.x = n === 1 ? startX : pad + (i % cols) * (maxW + pad);
    c.y = n <= 2 ? startY : pad + Math.floor(i / cols) * (cardH + pad);
    c.w = maxW;
    c.h = cardH;
    const node = dom.stage.querySelector(`.card[data-id="${CSS.escape(c.id)}"]`);
    if (node) {
      node.style.transition = "all 0.4s cubic-bezier(0.22,1,0.36,1)";
      node.style.left = `${c.x}px`;
      node.style.top = `${c.y}px`;
      node.style.width = `${c.w}px`;
      node.style.height = `${c.h}px`;
      setTimeout(() => { node.style.transition = ""; }, 420);
    }
  });
  scheduleSave();
}

function clearCanvas() {
  app.cards = [];
  dom.stage.querySelectorAll(".card").forEach((n) => n.remove());
  syncLayoutMode();
  scheduleSave();
}

function removeCard(id) {
  app.cards = app.cards.filter((c) => c.id !== id);
  dom.stage.querySelector(`.card[data-id="${CSS.escape(id)}"]`)?.remove();
  syncLayoutMode();
  scheduleSave();
}

function renderMarkdownSafe(text) {
  const blocks = [];
  let raw = String(text || "").replace(/```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g, (_, _lang, code) => {
    const idx = blocks.length;
    blocks.push(`<div class="code-box"><button type="button" class="code-copy-btn" data-copy-code="${idx}">Kopírovat</button><pre>${esc(code.trim())}</pre></div>`);
    return `@@CODE_${idx}@@`;
  });
  let html = esc(raw)
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
  const lines = html.split("\n");
  let out = "", inList = false;
  for (const line of lines) {
    const m = line.match(/^\s*[-•*]\s+(.+)$/);
    if (m) {
      if (!inList) { out += "<ul>"; inList = true; }
      out += `<li>${m[1]}</li>`;
    } else {
      if (inList) { out += "</ul>"; inList = false; }
      if (line.trim()) out += `<p>${line}</p>`;
    }
  }
  if (inList) out += "</ul>";
  blocks.forEach((b, idx) => { out = out.replace(`@@CODE_${idx}@@`, b); });
  return out;
}

function weatherIconSvg(icon) {
  const p = 'width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.9)" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"';
  if (icon === "sun") return `<svg ${p}><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>`;
  if (icon === "rain") return `<svg ${p}><path d="M20 16.2A4.5 4.5 0 0 0 17.5 8h-1.8A7 7 0 1 0 4 14.9"/><path d="M8 19v2M12 19v2M16 19v2"/></svg>`;
  if (icon === "snow") return `<svg ${p}><path d="M20 16.2A4.5 4.5 0 0 0 17.5 8h-1.8A7 7 0 1 0 4 14.9"/><path d="M8 19h.01M12 20h.01M16 19h.01"/></svg>`;
  if (icon === "storm") return `<svg ${p}><path d="M20 16.2A4.5 4.5 0 0 0 17.5 8h-1.8A7 7 0 1 0 4 14.9"/><polyline points="13 14 10 19 14 19 11 23"/></svg>`;
  return `<svg ${p}><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>`;
}

function renderChartSvg(d, { hideHeader = false } = {}) {
  const type = d?.chart_type || "bar";
  const unit = d?.unit || "";
  const pts = Array.isArray(d?.points) && d.points.length ? d.points : [{ label: "A", value: 1 }];
  const maxVal = Math.max(...pts.map((p) => Number(p.value) || 0), 1);
  const peak = pts.reduce((b, p) => ((Number(p.value) || 0) > (Number(b.value) || 0) ? p : b), pts[0]);
  const W = 360, H = hideHeader ? 120 : 150, padL = 8, padR = 8, padT = 16, padB = 24;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const gradId = `ag_${Math.random().toString(36).slice(2, 8)}`;
  let inner = `<defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="rgba(255,255,255,0.22)"/><stop offset="100%" stop-color="rgba(255,255,255,0.0)"/></linearGradient></defs>`;

  for (let i = 0; i <= 3; i++) {
    const y = padT + (innerH * i) / 3;
    inner += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.07)" stroke-width="1"/>`;
  }

  if (type === "donut") {
    const total = pts.reduce((s, p) => s + Math.max(0, Number(p.value) || 0), 0) || 1;
    const pal = ["#ffffff", "#cbd5e1", "#94a3b8", "#64748b", "#38bdf8", "#fb7185"];
    const cx = 82, cy = H / 2, r = 48, circ = 2 * Math.PI * r;
    let off = 0;
    pts.slice(0, 6).forEach((p, idx) => {
      const dash = (Math.max(0, Number(p.value) || 0) / total) * circ;
      const col = pal[idx % pal.length];
      inner += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${col}" stroke-width="14" stroke-dasharray="${dash} ${circ - dash}" stroke-dashoffset="${-off}" transform="rotate(-90 ${cx} ${cy})"/>`;
      off += dash;
      inner += `<g transform="translate(158, ${20 + idx * 21})"><rect width="7" height="7" rx="1" fill="${col}"/><text x="12" y="7" fill="rgba(255,255,255,0.75)" font-size="10" font-family="monospace">${esc(p.label)}: ${esc(p.value)}${esc(unit)}</text></g>`;
    });
  } else if (type === "line" || type === "area") {
    const step = pts.length > 1 ? innerW / (pts.length - 1) : innerW;
    const minVal = Math.min(...pts.map((p) => Number(p.value) || 0));
    const low = minVal < 0 ? minVal - 1 : Math.min(0, minVal);
    const span = maxVal - low || 1;
    const coords = pts.map((p, i) => ({ x: padL + i * step, y: padT + innerH - (((Number(p.value) || 0) - low) / span) * innerH, p }));
    const lp = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
    if (type === "area") inner += `<polygon points="${padL},${padT + innerH} ${lp} ${padL + innerW},${padT + innerH}" fill="url(#${gradId})"/>`;
    inner += `<polyline points="${lp}" fill="none" stroke="#ffffff" stroke-width="2" stroke-linejoin="round"/>`;
    coords.forEach((c) => {
      inner += `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="2.8" fill="#000" stroke="#fff" stroke-width="1.8"><title>${esc(c.p.label)}: ${esc(c.p.value)}${esc(unit)}</title></circle>`;
      inner += `<text x="${c.x.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="rgba(255,255,255,0.48)" font-size="9" font-family="monospace">${esc(String(c.p.label).slice(0, 8))}</text>`;
    });
  } else {
    const gap = Math.max(6, Math.min(18, innerW / (pts.length * 4)));
    const barW = Math.max(10, (innerW - gap * (pts.length + 1)) / pts.length);
    pts.forEach((p, i) => {
      const val = Math.max(0, Number(p.value) || 0);
      const h = Math.max(3, (val / maxVal) * innerH);
      const x = padL + gap + i * (barW + gap);
      const y = padT + innerH - h;
      inner += `<rect class="chart-bar" style="animation-delay:${i * 45}ms" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="1.5" fill="#ffffff"><title>${esc(p.label)}: ${esc(val)}${esc(unit)}</title></rect>`;
      inner += `<text x="${(x + barW / 2).toFixed(1)}" y="${Math.max(10, y - 4).toFixed(1)}" text-anchor="middle" fill="rgba(255,255,255,0.68)" font-size="9" font-family="monospace">${esc(val)}${esc(unit)}</text>`;
      inner += `<text x="${(x + barW / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="rgba(255,255,255,0.48)" font-size="9" font-family="monospace">${esc(String(p.label).slice(0, 9))}</text>`;
    });
  }

  return `
    <div class="chart-wrap">
      ${hideHeader ? "" : `<div class="chart-kpi-row"><span class="chart-kpi">${esc(peak.value)}${esc(unit)}</span><span class="chart-label">${esc(peak.label)}</span></div>`}
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${inner}</svg>
    </div>
  `;
}

function renderSparkline(pts, up, big = false) {
  if (!Array.isArray(pts) || pts.length < 2) return "";
  const W = big ? 340 : 110, H = big ? 84 : 24;
  const min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1;
  const coords = pts.map((v, i) => `${((i / (pts.length - 1)) * W).toFixed(1)},${(H - 4 - ((v - min) / span) * (H - 10)).toFixed(1)}`).join(" ");
  const col = up ? "#34d399" : "#fb7185";
  const area = big ? `<polygon points="0,${H} ${coords} ${W},${H}" fill="${up ? "rgba(52,211,153,0.12)" : "rgba(251,113,133,0.12)"}"/>` : "";
  return `<svg width="100%" height="${H}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${area}<polyline points="${coords}" fill="none" stroke="${col}" stroke-width="${big ? 2 : 1.6}" stroke-linecap="round"/></svg>`;
}

function formatTimerStr(sec) {
  const s = Math.max(0, Math.ceil(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(r)}` : `${pad(m)}:${pad(r)}`;
}

function renderCardBody(c) {
  const d = c.data || {};
  if (c.type === "chart") return { html: renderChartSvg(d), flush: false };
  if (c.type === "briefing") return { html: `<div class="briefing-text">${renderMarkdownSafe(d.content || "")}</div>`, flush: false };
  if (c.type === "note") return { html: `<textarea class="note-editor" placeholder="Poznámka…">${esc(d.content || "")}</textarea>`, flush: false };
  if (c.type === "kpi") return { html: `<div class="kpi-hero"><div class="kpi-big">${esc(d.big || "")}</div><div class="chart-label">${esc(d.detail || "")}</div></div>`, flush: false };

  if (c.type === "weather") {
    return {
      flush: false,
      html: `<div class="weather-wrap">
        <div class="weather-top">
          <div>
            <div class="weather-temp">${esc(d.temp)}°C</div>
            <div class="weather-meta" style="margin-top:6px;">
              <span>Pocitově ${esc(d.feels)}°</span>
              <span>Vítr ${esc(d.wind)} km/h</span>
              ${d.humidity ? `<span>Vlhkost ${esc(d.humidity)}%</span>` : ""}
            </div>
          </div>
          ${weatherIconSvg(d.icon)}
        </div>
        ${renderChartSvg({ chart_type: "area", unit: "°", points: d.points || [] }, { hideHeader: true })}
      </div>`,
    };
  }

  if (c.type === "timer") {
    const rem = d.paused ? (d.remaining_sec ?? d.total_seconds) : Math.max(0, ((d.ends_at_ms || Date.now()) - Date.now()) / 1000);
    const frac = d.total_seconds ? Math.max(0, Math.min(1, rem / d.total_seconds)) : 0;
    const r = 64, circ = 2 * Math.PI * r;
    return {
      flush: false,
      html: `<div class="timer-wrap" data-timer-card="${esc(c.id)}">
        <div class="timer-ring-box">
          <svg width="148" height="148" viewBox="0 0 148 148">
            <circle cx="74" cy="74" r="${r}" fill="none" stroke="rgba(255,255,255,0.09)" stroke-width="4"/>
            <circle class="timer-arc" cx="74" cy="74" r="${r}" fill="none" stroke="#ffffff" stroke-width="4" stroke-linecap="round"
              stroke-dasharray="${circ}" stroke-dashoffset="${(circ * (1 - frac)).toFixed(2)}" transform="rotate(-90 74 74)"/>
          </svg>
          <span class="timer-digits">${formatTimerStr(rem)}</span>
        </div>
        <div class="timer-actions">
          <button type="button" class="pal-chip" data-timer-toggle="${esc(c.id)}">${d.paused ? "Pokračovat" : "Pauza"}</button>
          <button type="button" class="pal-chip" data-timer-reset="${esc(c.id)}">Reset</button>
        </div>
      </div>`,
    };
  }

  if (c.type === "stocks") {
    const quotes = Array.isArray(d.quotes) ? d.quotes : [];
    const news = Array.isArray(d.news) ? d.news : [];
    if (quotes.length === 1) {
      const q = quotes[0];
      const up = Number(q.change_pct || 0) >= 0;
      return {
        flush: false,
        html: `<div class="stock-hero">
          <div class="stock-hero-top">
            <div>
              <div class="stock-hero-price">${q.ok ? `${esc(q.price)} ${esc(q.currency || "USD")}` : "N/A"}</div>
              <div class="stock-name">${esc(q.name || q.symbol)}</div>
            </div>
            <span class="stock-chg ${up ? "up" : "down"}" style="font-size:13px;">${q.ok ? `${up ? "+" : ""}${esc(q.change_pct)}%` : ""}</span>
          </div>
          ${renderSparkline(q.sparkline, up, true)}
          ${news.slice(0, 2).map((n) => `<a class="web-snip" style="color:rgba(255,255,255,0.68);text-decoration:none;display:block;" href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">• ${esc(n.title)}</a>`).join("")}
        </div>`,
      };
    }
    return {
      flush: false,
      html: `<div class="stock-list">${quotes.map((q) => {
        const up = Number(q.change_pct || 0) >= 0;
        return `<div class="stock-row">
          <div><div class="stock-sym">${esc(q.symbol)}</div><div class="stock-name">${esc(q.name || q.symbol)}</div></div>
          <div>${renderSparkline(q.sparkline, up, false)}</div>
          <div class="stock-right"><div class="stock-price">${q.ok ? `${esc(q.price)}` : "N/A"}</div><div class="stock-chg ${up ? "up" : "down"}">${q.ok ? `${up ? "+" : ""}${esc(q.change_pct)}%` : ""}</div></div>
        </div>`;
      }).join("")}</div>`,
    };
  }

  if (c.type === "web") {
    const res = Array.isArray(d.results) ? d.results : [];
    return {
      flush: false,
      html: res.length
        ? `<div class="web-list">${res.map((r) => `<a class="web-item" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer"><div class="web-src">${esc(r.source || "WEB")}</div><div class="web-title">${esc(r.title)}</div>${r.snippet ? `<div class="web-snip">${esc(r.snippet)}</div>` : ""}</a>`).join("")}</div>`
        : `<div class="chart-label">Žádné výsledky.</div>`,
    };
  }

  if (c.type === "media") {
    const direct = d.media_url || "";
    const items = Array.isArray(d.items) ? d.items : [];
    const imgSrc = (u) => (String(u || "").startsWith("http") ? `/api/img-proxy?url=${encodeURIComponent(u)}` : u);
    if (direct) {
      const yt = direct.match(/(?:youtube\.com\/watch\?v=|youtu\.be\/)([A-Za-z0-9_-]{6,})/);
      if (yt) return { flush: true, html: `<iframe src="https://www.youtube.com/embed/${esc(yt[1])}?autoplay=1" style="width:100%;height:100%;border:none;" allow="autoplay; encrypted-media" allowfullscreen></iframe>` };
      if (/\.(mp4|webm|mov)(\?|$)/i.test(direct)) return { flush: true, html: `<video src="${esc(direct)}" class="media-full" controls autoplay muted loop></video>` };
      const psrc = imgSrc(direct);
      return { flush: true, html: `<img src="${esc(psrc)}" onerror="if(this.src!==this.dataset.raw){this.src=this.dataset.raw;}" data-raw="${esc(direct)}" class="media-full" data-lightbox="${esc(psrc)}" alt="" />` };
    }
    return {
      flush: true,
      html: items.length
        ? `<div class="media-grid">${items.map((it) => {
            if (it.kind === "video") return `<video class="media-thumb" src="${esc(it.url)}" controls muted loop></video>`;
            const psrc = imgSrc(it.url);
            return `<img class="media-thumb" src="${esc(psrc)}" onerror="if(this.src!==this.dataset.raw){this.src=this.dataset.raw;}" data-raw="${esc(it.url)}" data-lightbox="${esc(psrc)}" alt="" />`;
          }).join("")}</div>`
        : `<div style="padding:12px;" class="chart-label">Přetáhni obrázek nebo video na obrazovku.</div>`,
    };
  }

  if (c.type === "gpu") {
    const g = d.gpu || {};
    const pct = g.total_mb ? Math.min(100, Math.round((g.used_mb / g.total_mb) * 100)) : 0;
    return {
      flush: false,
      html: `<div class="kpi-grid">
        <div class="kpi-box"><div class="chart-label">VRAM</div><div class="kpi-val">${((g.used_mb || 0) / 1024).toFixed(1)}/${((g.total_mb || 0) / 1024).toFixed(0)} GB</div><div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div></div>
        <div class="kpi-box"><div class="chart-label">Teplota · Load</div><div class="kpi-val">${g.temperature_c ?? "--"}°C · ${g.utilization_pct ?? "--"}%</div><div class="bar-track"><div class="bar-fill" style="width:${g.utilization_pct || 0}%"></div></div></div>
        <div class="kpi-box wide"><div class="chart-label">Spotřeba</div><div class="kpi-val">${g.power_draw_w ?? 0} W · ${g.clock_mhz ?? 0} MHz</div></div>
      </div>`,
    };
  }

  if (c.type === "system") {
    const ram = d.ram || {};
    return {
      flush: false,
      html: `<div class="kpi-grid">
        <div class="kpi-box"><div class="chart-label">CPU</div><div class="kpi-val">${d.cpu_pct ?? 0}%</div><div class="bar-track"><div class="bar-fill" style="width:${d.cpu_pct || 0}%"></div></div></div>
        <div class="kpi-box"><div class="chart-label">RAM</div><div class="kpi-val">${ram.used_gb ?? 0}/${ram.total_gb ?? 0} GB</div><div class="bar-track"><div class="bar-fill" style="width:${ram.percent || 0}%"></div></div></div>
      </div>`,
    };
  }

  if (c.type === "approval") {
    const st = d.status || "pending";
    const controls = st === "pending"
      ? `<div class="apr-actions"><button type="button" class="apr-btn ok" data-apr-yes="${esc(d.id)}">✓ Povolit</button><button type="button" class="apr-btn no" data-apr-no="${esc(d.id)}">✕ Zamítnout</button></div>`
      : `<div class="apr-done">${st === "approved" ? "✓ Schváleno" : "✕ Zamítnuto"} · ${esc(d.result?.summary || "")}</div>`;
    return {
      flush: false,
      html: `<div class="approval-wrap">
        <div>
          <div class="apr-risk">Riziko: ${esc((d.risk || "medium").toUpperCase())} · Čeká na potvrzení</div>
          <div class="apr-desc" style="margin-top:6px;">${esc(d.description || d.title || "")}</div>
        </div>
        ${controls}
      </div>`,
    };
  }

  if (c.type === "job") {
    const pct = Math.max(0, Math.min(100, Number(d.progress || 0)));
    const st = String(d.status || "running");
    const cancelHtml = st === "running" ? `<button type="button" class="job-cancel" data-job-cancel="${esc(d.id)}">Zrušit</button>` : `<span class="chart-label">${esc(st.toUpperCase())}</span>`;
    return {
      flush: false,
      html: `<div class="job-wrap">
        <div class="job-row"><span class="job-pct">${pct}%</span>${cancelHtml}</div>
        <div class="bar-track" style="height:6px;"><div class="bar-fill" style="width:${pct}%;transition:width 0.3s ease;"></div></div>
        <div class="job-msg">${esc(d.summary || d.message || "")}</div>
      </div>`,
    };
  }

  if (c.type === "action") {
    return { flush: false, html: `<div class="briefing-text">${d.ok ? `Otevřeno: ${esc(d.launched)}` : `Nenalezeno: ${esc(d.target)}`}</div>` };
  }

  return { flush: false, html: `<pre class="mono" style="font-size:11px;white-space:pre-wrap;margin:0;">${esc(JSON.stringify(d, null, 2))}</pre>` };
}

function upsertCard(raw, { persist = true, silent = false } = {}) {
  if (!raw || !raw.id) return;
  const idx = app.cards.findIndex((c) => c.id === raw.id);
  const dw = raw.w || raw.size?.w || 380;
  const dh = raw.h || raw.size?.h || 260;
  let card;

  if (idx >= 0) {
    card = { ...app.cards[idx], ...raw, w: app.cards[idx].w || dw, h: app.cards[idx].h || dh, z: ++app.topZ };
    app.cards[idx] = card;
  } else {
    const pos = typeof raw.x === "number" && typeof raw.y === "number" ? { x: raw.x, y: raw.y } : findOpenSpot(dw, dh);
    card = {
      id: raw.id,
      type: raw.type || "briefing",
      title: raw.title || "",
      subtitle: raw.subtitle || "",
      data: raw.data || {},
      x: pos.x,
      y: pos.y,
      w: dw,
      h: dh,
      z: ++app.topZ,
    };
    app.cards.push(card);
  }

  let node = dom.stage.querySelector(`.card[data-id="${CSS.escape(card.id)}"]`);
  if (!node) {
    node = document.createElement("article");
    node.className = "card";
    node.dataset.id = card.id;
    if (silent) node.style.animation = "none";
    dom.stage.appendChild(node);
    bindCardEvents(node, card.id);
  }

  node.style.left = `${card.x}px`;
  node.style.top = `${card.y}px`;
  node.style.width = `${card.w}px`;
  node.style.height = `${card.h}px`;
  node.style.zIndex = String(card.z);

  const rendered = renderCardBody(card);
  node.innerHTML = `
    <header class="card-head">
      <div class="card-title-wrap">
        <div class="card-title">${esc(card.title)}</div>
        ${card.subtitle ? `<div class="card-sub">${esc(card.subtitle)}</div>` : ""}
      </div>
      <div class="card-controls">
        <button type="button" class="card-ctrl" data-close="${esc(card.id)}" title="Zavřít">×</button>
      </div>
    </header>
    <div class="card-body ${rendered.flush ? "flush" : ""}">${rendered.html}</div>
    <div class="resize-handle"></div>
  `;

  syncLayoutMode();
  if (persist) scheduleSave();
}

function bindCardEvents(node, cardId) {
  node.addEventListener("dblclick", (e) => {
    if (!e.target.closest(".card-head") || e.target.closest("button")) return;
    const card = app.cards.find((c) => c.id === cardId);
    if (!card) return;
    const { w: sw, h: sh } = stageSize();
    if (card._prevRect) {
      Object.assign(card, card._prevRect);
      delete card._prevRect;
    } else {
      card._prevRect = { x: card.x, y: card.y, w: card.w, h: card.h };
      card.w = Math.min(760, sw - 64);
      card.h = Math.min(540, sh - 120);
      card.x = Math.floor((sw - card.w) / 2);
      card.y = Math.floor((sh - card.h - 40) / 2);
    }
    node.style.transition = "all 0.34s cubic-bezier(0.22,1,0.36,1)";
    node.style.left = `${card.x}px`;
    node.style.top = `${card.y}px`;
    node.style.width = `${card.w}px`;
    node.style.height = `${card.h}px`;
    setTimeout(() => { node.style.transition = ""; }, 360);
    scheduleSave();
  });

  node.addEventListener("pointerdown", (e) => {
    const card = app.cards.find((c) => c.id === cardId);
    if (!card) return;
    card.z = ++app.topZ;
    node.style.zIndex = String(card.z);

    if (e.target.closest(".card-head") && !e.target.closest("button")) {
      e.preventDefault();
      const sx = e.clientX, sy = e.clientY, ox = card.x, oy = card.y;
      node.classList.add("dragging");
      const onMove = (ev) => {
        const { w: sw, h: sh } = stageSize();
        card.x = Math.max(8, Math.min(sw - 70, ox + (ev.clientX - sx)));
        card.y = Math.max(8, Math.min(sh - 45, oy + (ev.clientY - sy)));
        node.style.left = `${card.x}px`;
        node.style.top = `${card.y}px`;
      };
      const onUp = () => {
        node.classList.remove("dragging");
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        scheduleSave();
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      return;
    }

    if (e.target.closest(".resize-handle")) {
      e.preventDefault();
      const sx = e.clientX, sy = e.clientY, ow = card.w, oh = card.h;
      node.classList.add("dragging");
      const onMove = (ev) => {
        card.w = Math.max(220, Math.min(920, ow + (ev.clientX - sx)));
        card.h = Math.max(140, Math.min(760, oh + (ev.clientY - sy)));
        node.style.width = `${card.w}px`;
        node.style.height = `${card.h}px`;
      };
      const onUp = () => {
        node.classList.remove("dragging");
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        scheduleSave();
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    }
  });

  node.addEventListener("click", async (e) => {
    if (e.target.closest("[data-close]")) return removeCard(cardId);
    const lb = e.target.closest("[data-lightbox]");
    if (lb) {
      dom.lightboxImg.src = lb.dataset.lightbox;
      dom.lightbox.classList.remove("hidden");
      return;
    }
    const copyBtn = e.target.closest("[data-copy-code]");
    if (copyBtn) {
      const pre = copyBtn.parentElement?.querySelector("pre");
      if (pre) {
        try {
          await navigator.clipboard.writeText(pre.textContent || "");
          copyBtn.textContent = "Hotovo";
          setTimeout(() => { copyBtn.textContent = "Kopírovat"; }, 1200);
        } catch {}
      }
      return;
    }
    const tTog = e.target.closest("[data-timer-toggle]");
    if (tTog) {
      const card = app.cards.find((c) => c.id === cardId);
      if (card) {
        if (card.data.paused) {
          card.data.paused = false;
          card.data.ends_at_ms = Date.now() + (card.data.remaining_sec || 0) * 1000;
        } else {
          card.data.paused = true;
          card.data.remaining_sec = Math.max(0, (card.data.ends_at_ms - Date.now()) / 1000);
        }
        upsertCard(card, { silent: true });
      }
      return;
    }
    const aprYes = e.target.closest("[data-apr-yes]");
    const aprNo = e.target.closest("[data-apr-no]");
    if (aprYes || aprNo) {
      const aid = aprYes ? aprYes.dataset.aprYes : aprNo.dataset.aprNo;
      const approved = !!aprYes;
      try {
        const r = await fetch("/api/approvals/decide", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: aid, approved, source: "desktop" }),
        });
        const out = await r.json();
        const card = app.cards.find((c) => c.id === cardId);
        if (card && out.approval) {
          card.data = out.approval;
          upsertCard(card, { silent: true });
        }
        if (out.result?.card) upsertCard(out.result.card);
        if (out.summary) {
          showCaption("", out.summary);
          enqueueSpeechChunk(out.summary);
        }
      } catch {}
      return;
    }
    const jCan = e.target.closest("[data-job-cancel]");
    if (jCan) {
      await fetch("/api/jobs/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: jCan.dataset.jobCancel }),
      }).catch(() => {});
      return;
    }
    const tRes = e.target.closest("[data-timer-reset]");
    if (tRes) {
      const card = app.cards.find((c) => c.id === cardId);
      if (card) {
        card.data.paused = false;
        card.data.finished = false;
        card.data.ends_at_ms = Date.now() + (card.data.total_seconds || 300) * 1000;
        upsertCard(card, { silent: true });
      }
    }
  });

  node.addEventListener("input", (e) => {
    const ta = e.target.closest(".note-editor");
    if (!ta) return;
    const card = app.cards.find((c) => c.id === cardId);
    if (card) {
      card.data = { ...(card.data || {}), content: ta.value };
      scheduleSave();
    }
  });
}

// Live 250ms tick for all active Timer cards
setInterval(() => {
  const r = 64, circ = 2 * Math.PI * r;
  for (const c of app.cards) {
    if (c.type !== "timer" || c.data?.paused) continue;
    const rem = Math.max(0, ((c.data.ends_at_ms || 0) - Date.now()) / 1000);
    const wrap = dom.stage.querySelector(`[data-timer-card="${CSS.escape(c.id)}"]`);
    if (wrap) {
      const dig = wrap.querySelector(".timer-digits");
      const arc = wrap.querySelector(".timer-arc");
      if (dig) dig.textContent = formatTimerStr(rem);
      if (arc && c.data.total_seconds) {
        const frac = Math.max(0, Math.min(1, rem / c.data.total_seconds));
        arc.setAttribute("stroke-dashoffset", (circ * (1 - frac)).toFixed(2));
      }
    }
    if (rem <= 0 && !c.data.finished) {
      c.data.finished = true;
      playChime("timer");
      enqueueSpeechChunk(`Časovač ${c.data.label || ""} vypršel, šéfe.`);
    }
  }
}, 250);

/* ==================== COMMAND PALETTE (CTRL+K) ==================== */
function syncVoiceEngineFields() {
  const eng = dom.cfgVoiceEngine.value;
  dom.cfgElevenBox.classList.toggle("hidden", eng !== "elevenlabs");
  dom.cfgOpenaiBox.classList.toggle("hidden", eng !== "openai");
  dom.cfgLocalTtsBox.classList.toggle("hidden", eng !== "local_http");
}

function openPalette() {
  dom.paletteBackdrop.classList.remove("hidden");
  dom.paletteStatus.textContent = "";
  refreshStatus();
  setTimeout(() => dom.paletteInput.focus(), 20);
}

function closePalette() {
  dom.paletteBackdrop.classList.add("hidden");
}

async function refreshStatus() {
  try {
    const r = await fetch("/api/status");
    const d = await r.json();
    app.config = d.config;
    const v = d.config?.voice || {};
    const ol = d.ollama || {};

    dom.cfgModel.innerHTML = `<option value="auto">${ol.online ? "Auto (nejrychlejší)" : "Ollama OFFLINE"}</option>` +
      (ol.models || []).map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join("");
    const want = d.config?.ollama?.model || app.selectedModel;
    if ([...dom.cfgModel.options].some((o) => o.value === want)) dom.cfgModel.value = want;
    app.selectedModel = dom.cfgModel.value;

    dom.cfgVoiceEngine.value = v.engine || "edge";
    dom.cfgVoicePreset.value = v.preset || "jarvis";
    dom.cfgElevenKey.value = v.elevenlabs_api_key || "";
    dom.cfgElevenVoice.value = v.elevenlabs_voice_id || "JBFqnCBsd6RMkjVDRZzb";
    dom.cfgOpenaiKey.value = v.openai_api_key || "";
    dom.cfgOpenaiVoice.value = v.openai_voice || "onyx";
    dom.cfgLocalTtsUrl.value = v.local_tts_url || "";
    const rem = d.config?.remote || {};
    dom.cfgTgToken.value = rem.telegram_bot_token || "";
    dom.cfgNtfyTopic.value = rem.ntfy_topic || "";
    dom.cfgWolMac.value = rem.wol_mac || "";
    if (d.persona && d.persona !== app.theme) applyTheme(d.persona);
    dom.cfgSttInfo.value = d.voice?.stt_device || (d.voice?.stt_available ? "CUDA připraveno" : "Nedostupné");
    syncVoiceEngineFields();

    dom.paletteSkills.innerHTML = (d.skills || []).map((s) => `<span class="skill-tag" title="${esc(s.description)}">${esc(s.label)}</span>`).join("");
  } catch {}
}

/* ==================== DRAG & DROP MEDIA ==================== */
async function handleDropFiles(files, x, y) {
  for (const file of files) {
    if (!file.type.startsWith("image/") && !file.type.startsWith("video/")) continue;
    const dataUrl = await new Promise((res) => { const rd = new FileReader(); rd.onload = () => res(rd.result); rd.readAsDataURL(file); });
    const r = await fetch("/api/media/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: file.name, data_url: dataUrl }),
    });
    const d = await r.json();
    if (d.ok) {
      upsertCard({
        id: `card_media_${Date.now().toString(36)}`,
        type: "media",
        title: d.name.toUpperCase(),
        x: Math.max(12, x - 180),
        y: Math.max(12, y - 130),
        w: 380,
        h: 290,
        data: { media_url: d.url, items: [] },
      });
      playChime("card");
    }
  }
}

/* ==================== BOOT & EVENTS ==================== */
applyTheme(app.theme);
syncModeBadges();
refreshStatus();

fetch("/api/state").then((r) => r.json()).then((d) => {
  (d.cards || []).forEach((c) => upsertCard(c, { persist: false, silent: true }));
  syncLayoutMode();
}).catch(() => {});

function toggleWakeMode() {
  app.wakeWordMode = !app.wakeWordMode;
  localStorage.setItem("jarvis_wake", app.wakeWordMode ? "1" : "0");
  syncModeBadges();
  if (app.wakeWordMode) startListening({ ambient: true });
  else stopListening(true);
}

dom.orbBtn.addEventListener("click", () => {
  if (app.speaking || app.busy) startListening({ ambient: false });
  else if (app.listening && app.orbState === "listening") stopListening(false);
  else startListening({ ambient: false });
});

dom.wakeDotBtn.addEventListener("click", toggleWakeMode);
dom.arrangeBtn.addEventListener("click", arrangeGrid);
dom.clearBtn.addEventListener("click", clearCanvas);
dom.paletteBtn.addEventListener("click", openPalette);
dom.lightbox.addEventListener("click", () => dom.lightbox.classList.add("hidden"));
dom.paletteBackdrop.addEventListener("click", (e) => { if (e.target === dom.paletteBackdrop) closePalette(); });

dom.paletteForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const q = dom.paletteInput.value.trim();
  if (!q) return;
  dom.paletteInput.value = "";
  closePalette();
  sendCommand(q);
});

dom.cfgVoiceEngine.addEventListener("change", syncVoiceEngineFields);

dom.palSaveCfg.addEventListener("click", async () => {
  const preset = dom.cfgVoicePreset.value || "jarvis";
  const presets = {
    jarvis: { voice: "en-US-BrianMultilingualNeural", rate: "+0%", pitch: "+0Hz" },
    william: { voice: "en-AU-WilliamMultilingualNeural", rate: "+0%", pitch: "+0Hz" },
    andrew: { voice: "en-US-AndrewMultilingualNeural", rate: "+0%", pitch: "+0Hz" },
    ultron: { voice: "en-US-BrianMultilingualNeural", rate: "-4%", pitch: "-8Hz" },
    antonin_cz: { voice: "cs-CZ-AntoninNeural", rate: "+0%", pitch: "+0Hz" },
    rose: { voice: "en-US-AvaMultilingualNeural", rate: "+0%", pitch: "+0Hz" },
  };
  app.selectedModel = dom.cfgModel.value;
  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ollama: { model: app.selectedModel },
      voice: {
        engine: dom.cfgVoiceEngine.value,
        preset,
        ...(presets[preset] || presets.jarvis),
        elevenlabs_api_key: dom.cfgElevenKey.value.trim(),
        elevenlabs_voice_id: dom.cfgElevenVoice.value.trim() || "JBFqnCBsd6RMkjVDRZzb",
        openai_api_key: dom.cfgOpenaiKey.value.trim(),
        openai_voice: dom.cfgOpenaiVoice.value || "onyx",
        local_tts_url: dom.cfgLocalTtsUrl.value.trim(),
      },
      remote: {
        telegram_bot_token: dom.cfgTgToken.value.trim(),
        ntfy_topic: dom.cfgNtfyTopic.value.trim(),
        wol_mac: dom.cfgWolMac.value.trim(),
      },
    }),
  });
  dom.paletteStatus.textContent = "Nastavení uloženo.";
  await refreshStatus();
});

dom.palTestVoice.addEventListener("click", () => {
  stopSpeaking();
  ensurePlayContext();
  enqueueSpeechChunk("Jarvis online, šéfe. Všechny systémy běží na sto procent.", {
    engine: dom.cfgVoiceEngine.value,
    preset: dom.cfgVoicePreset.value,
  });
});

dom.palTestCall.addEventListener("click", async () => {
  await fetch("/api/notify/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ speak_local: true }) });
  dom.paletteStatus.textContent = "Testovací upozornění/hovor odesláno (PC + /mobile + Telegram).";
});

// Real-time background SSE channel (live job progress bars, phone approvals, persona sync)
try {
  const liveEs = new EventSource("/api/events");
  liveEs.addEventListener("card_upsert", (e) => {
    try { upsertCard(JSON.parse(e.data), { persist: false, silent: true }); } catch {}
  });
  liveEs.addEventListener("approval_decided", (e) => {
    try {
      const apr = JSON.parse(e.data);
      const card = app.cards.find((c) => c.id === `card_${apr.id}`);
      if (card) { card.data = apr; upsertCard(card, { silent: true }); }
    } catch {}
  });
  liveEs.addEventListener("persona_change", (e) => {
    try { applyTheme(JSON.parse(e.data).persona); } catch {}
  });
} catch {}

document.querySelectorAll("[data-pal-action]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const act = btn.dataset.palAction;
    if (act === "voice") { closePalette(); startListening({ ambient: false }); }
    else if (act === "wake") toggleWakeMode();
    else if (act === "handsfree") {
      app.handsFree = !app.handsFree;
      localStorage.setItem("jarvis_handsfree", app.handsFree ? "1" : "0");
      syncModeBadges();
    } else if (act === "output") {
      app.audioOutput = app.audioOutput === "windows" ? "browser" : "windows";
      localStorage.setItem("jarvis_audio_output", app.audioOutput);
      syncModeBadges();
    } else if (act === "chimes") {
      app.chimes = !app.chimes;
      localStorage.setItem("jarvis_chimes", app.chimes ? "1" : "0");
      syncModeBadges();
    } else if (act === "theme") {
      const order = ["jarvis", "ultron", "rose"];
      const next = order[(order.indexOf(app.theme) + 1) % order.length];
      applyTheme(next);
      fetch("/api/persona", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ persona: next }) }).catch(() => {});
    } else if (act === "arrange") { closePalette(); arrangeGrid(); }
    else if (act === "clear") { closePalette(); clearCanvas(); }
    else if (act === "reset") {
      await fetch("/api/history/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      dom.paletteStatus.textContent = "Paměť vyčištěna.";
    } else if (act === "fullscreen") {
      closePalette();
      if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
      else document.exitFullscreen?.().catch(() => {});
    } else if (act === "shortcut") {
      const r = await fetch("/api/desktop-shortcut", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const d = await r.json();
      dom.paletteStatus.textContent = d.ok ? "Zástupce JARVIS vytvořen na Ploše!" : (d.error || "Chyba");
    }
  });
});

let dragDepth = 0;
window.addEventListener("dragenter", (e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); dragDepth++; dom.dropBanner.classList.remove("hidden"); } });
window.addEventListener("dragover", (e) => { if (e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) dom.dropBanner.classList.add("hidden"); });
window.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  dom.dropBanner.classList.add("hidden");
  if (e.dataTransfer?.files?.length) handleDropFiles(e.dataTransfer.files, e.clientX, e.clientY);
});

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (dom.paletteBackdrop.classList.contains("hidden")) openPalette();
    else closePalette();
    return;
  }
  if (e.key === "Escape") {
    if (!dom.lightbox.classList.contains("hidden")) { dom.lightbox.classList.add("hidden"); return; }
    if (!dom.paletteBackdrop.classList.contains("hidden")) { closePalette(); return; }
    if (app.cmdAbort) { try { app.cmdAbort.abort(); } catch {} app.busy = false; app.orbState = "idle"; showToolWhisper(""); return; }
    if (app.listening) { stopListening(true); showCaption("", ""); return; }
    if (app.speaking) { stopSpeaking(); return; }
    if (app.cards.length) { clearCanvas(); return; }
    return;
  }
  const tag = (document.activeElement?.tagName || "").toLowerCase();
  if (e.code === "Space" && tag !== "input" && tag !== "textarea" && tag !== "select" && dom.paletteBackdrop.classList.contains("hidden")) {
    e.preventDefault();
    if (app.speaking || app.busy) startListening({ ambient: false });
    else if (app.listening && app.orbState === "listening") stopListening(false);
    else startListening({ ambient: false });
  }
});

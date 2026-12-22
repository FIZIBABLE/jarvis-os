# J.A.R.V.I.S. — Minimalistický samostatný Spatial Voice AI asistent

Čistá černá OLED plocha, **3D WebGL Shader Orb uprostřed** (který při výsledcích plynule odpluje do pravého dolního rohu jako u Huwa Prossera), **CUDA `faster-whisper`** (~100 ms přepis češtiny na RTX 5090), **streaming Ollama po větách** a **vylepšený český hlas** s podporou **ElevenLabs Flash v2.5 / OpenAI `gpt-4o-mini-tts` / lokálního TTS**.

## Ovládání
- **`Start-Jarvis.bat`** — spustí čisté samostatné desktopové okno bez lišt prohlížeče.
- **`Mezerník`** nebo **klik na Orb** — mluvení i okamžité skákání do řeči (*barge-in*).
- **`Ctrl + K`** — skrytá příkazová paleta (psaní příkazů, volba modelu Ollamy, přepnutí hlasového enginu, styl orbu JARVIS/ROSE, Hands-free, vytvoření zástupce na Ploše).
- **`Esc`** — zavření palety / utišení / vyčištění karet (orb se vrátí doprostřed).
- **Drag & Drop** — přetáhni jakýkoli obrázek nebo video přímo na černou obrazovku.

## Tip pro maximální rychlost na RTX 5090
Pro nejrychlejší hlasovou odezvu (pod ~0,7 s) doporučujeme stáhnout rychlý český + tool-calling model:
```powershell
ollama pull qwen3:8b
```
A v `Ctrl + K` nastavit model `qwen3:8b` (a případně klíč pro **ElevenLabs Flash v2.5** pro filmovou češtinu).

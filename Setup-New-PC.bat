@echo off
title J.A.R.V.I.S. — Instalace na novem PC
cd /d "%~dp0"
echo [1/3] Instaluji Python knihovny...
python -m pip install -r requirements.txt
echo.
echo [2/3] Stahuji offline cesky hlas Piper (60 MB)...
if not exist "data\voices" mkdir "data\voices"
curl -sSL "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/cs/cs_CZ/jirka/medium/cs_CZ-jirka-medium.onnx" -o "data\voices\cs_CZ-jirka-medium.onnx"
curl -sSL "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/cs/cs_CZ/jirka/medium/cs_CZ-jirka-medium.onnx.json" -o "data\voices\cs_CZ-jirka-medium.onnx.json"
echo.
echo [3/3] Stahuji cesky AI model qwen3:8b do Ollamy...
where ollama >nul 2>nul
if %ERRORLEVEL%==0 (
  ollama pull qwen3:8b
) else (
  echo Ollama neni nainstalovana — stahni ji na https://ollama.com a pak spust Install-Czech-Model.bat
)
echo.
echo Hotovo! Spust J.A.R.V.I.S. pres Start-Jarvis.bat
pause

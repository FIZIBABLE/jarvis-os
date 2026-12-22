@echo off
setlocal
echo ============================================================
echo   J.A.R.V.I.S. — Stahovani rychleho ceskeho modelu (qwen3:8b)
echo   (Nativni paralelni tool-calling + bleskova cestina ~220 tok/s na RTX 5090)
echo ============================================================
echo.
ollama pull qwen3:8b
echo.
echo Hotovo! J.A.R.V.I.S. ho automaticky uprednostni po spusteni Start-Jarvis.bat.
pause
endlocal

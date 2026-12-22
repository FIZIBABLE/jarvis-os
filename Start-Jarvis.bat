@echo off
setlocal
cd /d "%~dp0"
if not exist "data" mkdir "data"

REM Always restart backend cleanly on port 8790 so latest code & CUDA Whisper pre-warm load cleanly
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 8790 -State Listen -ErrorAction SilentlyContinue; foreach ($c in $conns) { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue }" >nul 2>&1

where pythonw >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start "" /min pythonw "%~dp0server.py"
) else (
    start "JARVIS Backend" /min python "%~dp0server.py"
)

REM Wait up to 8s for backend to accept connections
powershell -NoProfile -Command "for ($i=0; $i -lt 32; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8790/api/state' -TimeoutSec 1; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Milliseconds 250 }" >nul 2>&1

set "APP_URL=http://127.0.0.1:8790"
set "APP_PROFILE=%~dp0data\app-profile"

if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --app=%APP_URL% --user-data-dir="%APP_PROFILE%" --window-size=1540,900
    goto :eof
)
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" --app=%APP_URL% --user-data-dir="%APP_PROFILE%" --window-size=1540,900
    goto :eof
)
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --app=%APP_URL% --user-data-dir="%APP_PROFILE%" --window-size=1540,900
    goto :eof
)

start "" "%APP_URL%"
endlocal

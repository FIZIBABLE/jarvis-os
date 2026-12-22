@echo off
setlocal
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 8790 -State Listen -ErrorAction SilentlyContinue; foreach ($c in $conns) { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue }"
echo J.A.R.V.I.S. OS backend na portu 8790 byl zastaven.
endlocal

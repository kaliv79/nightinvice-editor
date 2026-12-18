@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if %errorlevel%==0 (
  start "" http://127.0.0.1:8765/
  py -3 server.py
  goto :done
)

where python >nul 2>&1
if %errorlevel%==0 (
  start "" http://127.0.0.1:8765/
  python server.py
  goto :done
)

echo.
echo ViceCut ha bisogno di Python 3.
echo Installalo da https://www.python.org/downloads/ e riprova.
echo.
pause

:done
endlocal
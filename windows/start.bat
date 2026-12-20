@echo off
setlocal
cd /d "%~dp0"

if exist "vendor\python\windows-x64\python\python.exe" (
  echo ViceCut si apre nel browser su http://127.0.0.1:8765
  start "" http://127.0.0.1:8765/
  "vendor\python\windows-x64\python\python.exe" server.py
  goto :done
)
if exist "vendor\python\python.exe" (
  echo ViceCut si apre nel browser su http://127.0.0.1:8765
  start "" http://127.0.0.1:8765/
  "vendor\python\python.exe" server.py
  goto :done
)
if exist "python\python.exe" (
  echo ViceCut si apre nel browser su http://127.0.0.1:8765
  start "" http://127.0.0.1:8765/
  "python\python.exe" server.py
  goto :done
)

where py >nul 2>&1
if %errorlevel%==0 (
  echo ViceCut si apre nel browser su http://127.0.0.1:8765
  echo Se manca ffmpeg, ViceCut usa la copia inclusa oppure lo cerca nel PATH.
  start "" http://127.0.0.1:8765/
  py -3 server.py
  goto :done
)

where python >nul 2>&1
if %errorlevel%==0 (
  echo ViceCut si apre nel browser su http://127.0.0.1:8765
  echo Se manca ffmpeg, ViceCut usa la copia inclusa oppure lo cerca nel PATH.
  start "" http://127.0.0.1:8765/
  python server.py
  goto :done
)

echo.
echo Python 3 non e installato. ViceCut non puo partire senza Python.
echo Windows: installa Python 3 da https://www.python.org/downloads/ e riprova con py -3
echo Mac: xcode-select --install    oppure    brew install python
echo Linux: sudo apt install python3
echo Installa anche ffmpeg se non e gia nel pacchetto:
echo Windows: winget install ffmpeg
echo Mac: brew install ffmpeg
echo Linux: sudo apt install ffmpeg
echo.
pause

:done
endlocal

#!/bin/bash
cd "$(dirname "$0")"
echo ""
echo "ViceCut"
echo "Se il browser non si apre, vai su http://127.0.0.1:8765"
echo "Per chiudere l'app: Ctrl+C"
echo ""

python_ok() {
  local bin="$1"
  "$bin" -c "import cgi,sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1
}

machine="$(uname -m)"
if [[ "$machine" == "arm64" ]]; then
  bundled="vendor/python/macos-arm64/python/bin/python3"
else
  bundled="vendor/python/macos-x64/python/bin/python3"
fi
if [[ -x "$bundled" ]] && python_ok "$bundled"; then
  exec "$bundled" server.py
fi
if [[ -x vendor/python/bin/python3 ]] && python_ok vendor/python/bin/python3; then
  exec vendor/python/bin/python3 server.py
fi
if [[ -x /usr/bin/python3 ]] && python_ok /usr/bin/python3; then
  exec /usr/bin/python3 server.py
fi
if command -v python3 >/dev/null 2>&1 && python_ok python3; then
  exec python3 server.py
fi

echo "Python 3 non è installato. ViceCut non può partire senza Python."
echo "Mac: xcode-select --install    oppure    brew install python"
echo "Windows: installa Python 3 da https://www.python.org/downloads/ e usa py -3"
echo "Linux: sudo apt install python3"
exit 1

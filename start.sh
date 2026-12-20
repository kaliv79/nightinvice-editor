#!/bin/bash
# Avvia ViceCut nel browser. Non serve la finestra nativa.
cd "$(dirname "$0")"
echo ""
echo "ViceCut"
echo "Se il browser non si apre, vai su http://127.0.0.1:8765"
echo "Per chiudere: Ctrl+C"
echo ""

python_ok() {
  local bin="$1"
  "$bin" -c "import cgi,sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1
}

bundled_python() {
  local machine
  machine="$(uname -m)"
  local candidates=()
  if [[ "$(uname -s)" == "Darwin" ]]; then
    if [[ "$machine" == "arm64" ]]; then
      candidates+=("vendor/python/macos-arm64/python/bin/python3")
    else
      candidates+=("vendor/python/macos-x64/python/bin/python3")
    fi
  else
    candidates+=("vendor/python/linux-x64/python/bin/python3")
  fi
  candidates+=("vendor/python/bin/python3" "python/bin/python3")
  local item
  for item in "${candidates[@]}"; do
    if [[ -x "$item" ]] && python_ok "$item"; then
      printf '%s\n' "$item"
      return 0
    fi
  done
  return 1
}

if bundled="$(bundled_python)"; then
  exec "$bundled" server.py
fi
if command -v python3 >/dev/null 2>&1 && python_ok python3; then
  exec python3 server.py
fi
if command -v python >/dev/null 2>&1 && python_ok python; then
  exec python server.py
fi

echo "Python 3 non è installato. ViceCut non può partire senza Python."
echo "Mac: xcode-select --install    oppure    brew install python"
echo "Windows: installa Python 3 da https://www.python.org/downloads/ e usa py -3"
echo "Linux: sudo apt install python3"
echo "Poi riesegui: ./start.sh"
exit 1

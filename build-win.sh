#!/bin/bash
# Impacchetta ViceCut per Windows: cartella in dist/, zip portatile, script Inno Setup.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
STAGE="$ROOT/dist/ViceCut-win"
ZIP="$ROOT/dist/ViceCut-win.zip"
ISS="$ROOT/windows/ViceCut.iss"

rm -rf "$STAGE"
mkdir -p "$STAGE/helpers" "$STAGE/exports" "$STAGE/imports" "$STAGE/tmp"

cp "$ROOT/server.py" "$ROOT/index.html" "$ROOT/icon.png" "$ROOT/README.md" "$STAGE/"
cp "$ROOT/windows/start.bat" "$STAGE/start.bat"
if [[ -f "$ROOT/helpers/transcribe.swift" ]]; then
  cp "$ROOT/helpers/transcribe.swift" "$STAGE/helpers/"
fi

# Inno Setup: solo su Windows (o con wine + ISCC non presente su questo Mac).
if command -v iscc >/dev/null 2>&1; then
  iscc "$ISS"
elif [[ -f "/c/Program Files (x86)/Inno Setup 6/ISCC.exe" ]]; then
  "/c/Program Files (x86)/Inno Setup 6/ISCC.exe" "$ISS"
else
  echo "ISCC non trovato: su Windows apri windows/ViceCut.iss con Inno Setup 6; l'exe finirà in dist/ViceCut-Setup.exe"
fi

xattr -cr "$STAGE" 2>/dev/null || true
rm -f "$ZIP"
(
  cd "$STAGE/.."
  COPYFILE_DISABLE=1 zip -r -X "$(basename "$ZIP")" "$(basename "$STAGE")"
)

echo "STAGE=$STAGE"
echo "ZIP=$ZIP"
if [[ -f "$ROOT/dist/ViceCut-Setup.exe" ]]; then
  echo "SETUP=$ROOT/dist/ViceCut-Setup.exe"
fi
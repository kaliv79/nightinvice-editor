#!/bin/bash
# Impacchetta ViceCut per Linux: cartella in dist/ e zip con Python e ffmpeg inclusi.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
STAGE="$ROOT/dist/ViceCut-linux"
ZIP="$ROOT/dist/ViceCut-linux.zip"

if [[ ! -x "$ROOT/vendor/python/linux-x64/python/bin/python3" || ! -x "$ROOT/vendor/ffmpeg/linux-x64/ffmpeg" ]]; then
  "$ROOT/scripts/fetch-vendor.sh"
fi

rm -rf "$STAGE"
mkdir -p "$STAGE/helpers" "$STAGE/exports" "$STAGE/imports" "$STAGE/tmp" "$STAGE/vendor/python" "$STAGE/vendor/ffmpeg"
cp "$ROOT/server.py" "$ROOT/index.html" "$ROOT/icon.png" "$ROOT/README.md" "$ROOT/start.sh" "$STAGE/"
chmod +x "$STAGE/start.sh"
if [[ -d "$ROOT/fonts" ]]; then
  mkdir -p "$STAGE/fonts"
  cp -R "$ROOT/fonts/." "$STAGE/fonts/"
fi
cp -R "$ROOT/vendor/python/linux-x64" "$STAGE/vendor/python/"
cp -R "$ROOT/vendor/ffmpeg/linux-x64" "$STAGE/vendor/ffmpeg/"
if [[ -d "$ROOT/vendor/licenses" ]]; then
  mkdir -p "$STAGE/vendor/licenses"
  cp -R "$ROOT/vendor/licenses/." "$STAGE/vendor/licenses/"
fi
chmod +x "$STAGE/vendor/python/linux-x64/python/bin/python3" "$STAGE/vendor/ffmpeg/linux-x64/ffmpeg" "$STAGE/vendor/ffmpeg/linux-x64/ffprobe"

rm -f "$ZIP"
(
  cd "$STAGE/.."
  zip -r -X "$(basename "$ZIP")" "$(basename "$STAGE")"
)
echo "STAGE=$STAGE"
echo "ZIP=$ZIP"

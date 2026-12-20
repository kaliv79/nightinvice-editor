#!/bin/bash
# Scarica Python 3.12 e ffmpeg/ffprobe redistribuibili in vendor/.
# I binari non vanno in git: restano nei pacchetti di rilascio.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENDOR="$ROOT/vendor"
CACHE="$VENDOR/cache"
mkdir -p "$CACHE" "$VENDOR/licenses"

PY_TAG="20261215"
PY_VER="3.12.16"
PY_BASE="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_TAG}"

fetch() {
  local url="$1"
  local dest="$2"
  if [[ -f "$dest" ]]; then
    return 0
  fi
  echo "Scarico $url"
  curl -fL --retry 4 --retry-delay 2 -o "$dest.part" "$url"
  mv "$dest.part" "$dest"
}

extract_python() {
  local archive="$1"
  local dest="$2"
  rm -rf "$dest"
  mkdir -p "$dest"
  tar -xzf "$archive" -C "$dest"
  if [[ -d "$dest/python" ]]; then
    # install_only estrae già la cartella python/
    :
  fi
}

place_unix_ffmpeg() {
  local zip="$1"
  local dest_dir="$2"
  local name="$3"
  local tmp
  tmp="$(mktemp -d)"
  unzip -qo "$zip" -d "$tmp"
  local found
  found="$(find "$tmp" -type f -name "$name" | head -n 1)"
  if [[ -z "$found" ]]; then
    echo "Manca $name in $zip" >&2
    exit 1
  fi
  mkdir -p "$dest_dir"
  cp "$found" "$dest_dir/$name"
  chmod +x "$dest_dir/$name"
  rm -rf "$tmp"
}

# Python
for spec in \
  "macos-arm64:cpython-${PY_VER}+${PY_TAG}-aarch64-apple-darwin-install_only_stripped.tar.gz" \
  "macos-x64:cpython-${PY_VER}+${PY_TAG}-x86_64-apple-darwin-install_only_stripped.tar.gz" \
  "linux-x64:cpython-${PY_VER}+${PY_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz" \
  "windows-x64:cpython-${PY_VER}+${PY_TAG}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
do
  key="${spec%%:*}"
  file="${spec#*:}"
  fetch "$PY_BASE/$file" "$CACHE/$file"
  extract_python "$CACHE/$file" "$VENDOR/python/$key"
done

# ffmpeg Windows / Linux: BtbN GPL static builds (libx264). Solo binari, niente sorgenti.
BTBN="https://github.com/BtbN/FFmpeg-Builds/releases/download/latest"
fetch "$BTBN/ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz" "$CACHE/ffmpeg-linux64-gpl.tar.xz"
fetch "$BTBN/ffmpeg-n8.1-latest-win64-gpl-8.1.zip" "$CACHE/ffmpeg-win64-gpl.zip"

tmp="$(mktemp -d)"
tar -xJf "$CACHE/ffmpeg-linux64-gpl.tar.xz" -C "$tmp"
linux_ff="$(find "$tmp" -type f -name ffmpeg | head -n 1)"
linux_fp="$(find "$tmp" -type f -name ffprobe | head -n 1)"
mkdir -p "$VENDOR/ffmpeg/linux-x64"
cp "$linux_ff" "$VENDOR/ffmpeg/linux-x64/ffmpeg"
cp "$linux_fp" "$VENDOR/ffmpeg/linux-x64/ffprobe"
chmod +x "$VENDOR/ffmpeg/linux-x64/ffmpeg" "$VENDOR/ffmpeg/linux-x64/ffprobe"
rm -rf "$tmp"

tmp="$(mktemp -d)"
unzip -qo "$CACHE/ffmpeg-win64-gpl.zip" -d "$tmp"
win_ff="$(find "$tmp" -type f -name ffmpeg.exe | head -n 1)"
win_fp="$(find "$tmp" -type f -name ffprobe.exe | head -n 1)"
mkdir -p "$VENDOR/ffmpeg/windows-x64"
cp "$win_ff" "$VENDOR/ffmpeg/windows-x64/ffmpeg.exe"
cp "$win_fp" "$VENDOR/ffmpeg/windows-x64/ffprobe.exe"
rm -rf "$tmp"

# ffmpeg Mac: build statiche firmate di Martin Riedl, release 9.1, con libx264.
for spec in "macos-arm64:arm64" "macos-x64:amd64"; do
  key="${spec%%:*}"
  arch="${spec#*:}"
  fetch "https://ffmpeg.martin-riedl.de/redirect/latest/macos/${arch}/release/ffmpeg.zip" "$CACHE/ffmpeg-${key}.zip"
  fetch "https://ffmpeg.martin-riedl.de/redirect/latest/macos/${arch}/release/ffprobe.zip" "$CACHE/ffprobe-${key}.zip"
  place_unix_ffmpeg "$CACHE/ffmpeg-${key}.zip" "$VENDOR/ffmpeg/$key" ffmpeg
  place_unix_ffmpeg "$CACHE/ffprobe-${key}.zip" "$VENDOR/ffmpeg/$key" ffprobe
done

# Licenze accanto ai binari.
if [[ -f "$VENDOR/python/macos-arm64/python/lib/python3.12/LICENSE.txt" ]]; then
  cp "$VENDOR/python/macos-arm64/python/lib/python3.12/LICENSE.txt" "$VENDOR/licenses/PYTHON-LICENSE.txt"
elif [[ -f "$VENDOR/python/macos-arm64/python/LICENSE.txt" ]]; then
  cp "$VENDOR/python/macos-arm64/python/LICENSE.txt" "$VENDOR/licenses/PYTHON-LICENSE.txt"
fi
# Testo GPL per ffmpeg (binario GPL). Non copiamo i sorgenti.
fetch "https://www.gnu.org/licenses/gpl-3.0.txt" "$VENDOR/licenses/FFMPEG-GPL-3.0.txt"
fetch "https://raw.githubusercontent.com/astral-sh/python-build-standalone/main/LICENSE" "$VENDOR/licenses/PYTHON-BUILD-STANDALONE-LICENSE.txt"

cat > "$VENDOR/licenses/NOTICE.txt" <<'EOF'
ViceCut vendor notice

Python 3.12.16
- Build: python-build-standalone 20261215 (Astral), install_only_stripped
- License: Python Software Foundation License
- Build scripts: Mozilla Public License 2.0
- Files: PYTHON-LICENSE.txt, PYTHON-BUILD-STANDALONE-LICENSE.txt
- Source: https://github.com/astral-sh/python-build-standalone/releases/tag/20261215

ffmpeg / ffprobe 8.1 (Windows, Linux)
- Build: BtbN FFmpeg-Builds, gpl static
- License: GPL-3.0-or-later because the build includes libx264 and other GPL libraries
- File: FFMPEG-GPL-3.0.txt
- Corresponding source: https://github.com/BtbN/FFmpeg-Builds and https://ffmpeg.org/releases/
- ViceCut does not ship the GPL sources in the git repository.

ffmpeg / ffprobe 9.1 (macOS)
- Build: Martin Riedl static release builds
- License: GPL-3.0-or-later (--enable-gpl --enable-version3, includes x264)
- File: FFMPEG-GPL-3.0.txt
- Corresponding source: https://ffmpeg.org/releases/ and https://ffmpeg.martin-riedl.de/
- ViceCut does not ship the GPL sources in the git repository.
EOF

# Copia le licenze dentro ogni albero piattaforma.
for key in macos-arm64 macos-x64 linux-x64 windows-x64; do
  mkdir -p "$VENDOR/python/$key/licenses" "$VENDOR/ffmpeg/$key/licenses"
  cp "$VENDOR/licenses/"* "$VENDOR/python/$key/licenses/"
  cp "$VENDOR/licenses/"* "$VENDOR/ffmpeg/$key/licenses/"
done

echo "Vendor pronto in $VENDOR"
du -sh "$VENDOR"/python/* "$VENDOR"/ffmpeg/* 2>/dev/null || true

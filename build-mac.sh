#!/bin/bash
# Costruisce ViceCut.app (finestra nativa) e ViceCut.dmg.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
SDK="$(xcrun --show-sdk-path)"
DIST="$ROOT/dist"
APP="$DIST/ViceCut.app"
STAGE="$DIST/dmg-root"

rm -rf "$APP"
# dmg-root/Applications è un collegamento a /Applications: si toglie il link, mai la cartella vera.
if [[ -L "$STAGE/Applications" ]]; then
  rm -f "$STAGE/Applications"
fi
rm -rf "$STAGE"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$DIST"

compile() {
  local arch="$1"
  local out="$2"
  swiftc -target "${arch}-apple-macosx11.0" -sdk "$SDK" -O \
    -framework Cocoa -framework WebKit \
    -o "$out" "$ROOT/macos/ViceCut.swift"
}

HOST="$(uname -m)"
if [[ "$HOST" != "arm64" && "$HOST" != "x86_64" ]]; then
  HOST="arm64"
fi
COMPAT="/Library/Developer/CommandLineTools/usr/lib/swift/macosx/libswiftCompatibilityConcurrency.a"
ARCH="$HOST"
if [[ -f "$COMPAT" ]] && lipo -info "$COMPAT" 2>/dev/null | grep -q "arm64" && lipo -info "$COMPAT" 2>/dev/null | grep -q "x86_64"; then
  compile arm64 "$DIST/ViceCut-arm64"
  compile x86_64 "$DIST/ViceCut-x64"
  lipo -create -output "$APP/Contents/MacOS/ViceCut" "$DIST/ViceCut-arm64" "$DIST/ViceCut-x64"
  ARCH="universal"
  rm -f "$DIST/ViceCut-arm64" "$DIST/ViceCut-x64"
else
  echo "Binario $HOST: queste librerie Swift non collegano un'app universale."
  compile "$HOST" "$APP/Contents/MacOS/ViceCut"
fi
chmod +x "$APP/Contents/MacOS/ViceCut"

cp "$ROOT/macos/Info.plist" "$APP/Contents/Info.plist"
mkdir -p "$APP/Contents/Resources/it.lproj"
cp "$ROOT/macos/it.lproj/InfoPlist.strings" "$APP/Contents/Resources/it.lproj/InfoPlist.strings"
cp "$ROOT/server.py" "$ROOT/index.html" "$ROOT/icon.png" "$ROOT/README.md" "$APP/Contents/Resources/"
if [[ -d "$ROOT/fonts" ]]; then
  mkdir -p "$APP/Contents/Resources/fonts"
  cp -R "$ROOT/fonts/." "$APP/Contents/Resources/fonts/"
fi
if [[ ! -x "$ROOT/vendor/python/macos-arm64/python/bin/python3" || ! -x "$ROOT/vendor/ffmpeg/macos-arm64/ffmpeg" ]]; then
  "$ROOT/scripts/fetch-vendor.sh"
fi
HOST_KEY="macos-arm64"
if [[ "$(uname -m)" != "arm64" ]]; then
  HOST_KEY="macos-x64"
fi
if [[ ! -x "$ROOT/vendor/python/$HOST_KEY/python/bin/python3" || ! -x "$ROOT/vendor/ffmpeg/$HOST_KEY/ffmpeg" ]]; then
  echo "Manca Python o ffmpeg incluso per $HOST_KEY." >&2
  exit 1
fi
mkdir -p "$APP/Contents/Resources/vendor/python" "$APP/Contents/Resources/vendor/ffmpeg"
cp -R "$ROOT/vendor/python/$HOST_KEY" "$APP/Contents/Resources/vendor/python/"
cp -R "$ROOT/vendor/ffmpeg/$HOST_KEY" "$APP/Contents/Resources/vendor/ffmpeg/"
if [[ -d "$ROOT/vendor/licenses" ]]; then
  mkdir -p "$APP/Contents/Resources/vendor/licenses"
  cp -R "$ROOT/vendor/licenses/." "$APP/Contents/Resources/vendor/licenses/"
fi
cp "$ROOT/icon.icns" "$APP/Contents/Resources/icon.icns"
mkdir -p "$APP/Contents/Resources/helpers" "$APP/Contents/Resources/exports" "$APP/Contents/Resources/tmp" "$APP/Contents/Resources/imports"
if [[ ! -x "$ROOT/helpers/ViceTranscribe.app/Contents/MacOS/transcribe" ]]; then
  echo "Manca helpers/ViceTranscribe.app: i sottotitoli non possono partire." >&2
  exit 1
fi
cp "$ROOT/helpers/transcribe.swift" "$APP/Contents/Resources/helpers/"
cp -R "$ROOT/helpers/ViceTranscribe.app" "$APP/Contents/Resources/helpers/"
touch "$APP/Contents/Resources/helpers/ViceTranscribe.app/Contents/MacOS/transcribe"
codesign --force --deep --sign - "$APP"

# Smonta i volumi Vice / ViceCut (anche "ViceCut 1") prima di sostituire i dmg.
detach_named_volumes() {
  local vol base lower try
  while IFS= read -r vol; do
    [[ -n "$vol" ]] || continue
    base="${vol##*/}"
    lower="$(printf '%s' "$base" | tr '[:upper:]' '[:lower:]')"
    case "$lower" in
      vice|vicecut|vice\ *|vicecut\ *)
        for try in 1 2 3 4 5 6 7 8; do
          [[ -d "$vol" ]] || break
          hdiutil detach -force "$vol" >/dev/null 2>&1 \
            || diskutil unmount force "$vol" >/dev/null 2>&1 \
            || diskutil eject force "$vol" >/dev/null 2>&1 \
            || true
          [[ -d "$vol" ]] || break
          sleep 1
        done
        if [[ -d "$vol" ]]; then
          echo "Non riesco a smontare $vol" >&2
          exit 1
        fi
        ;;
    esac
  done < <(find /Volumes -mindepth 1 -maxdepth 1 2>/dev/null)
}

mount_image() {
  local img="$1"
  local mode="$2"
  local attached mount
  attached="$(hdiutil attach "$mode" -noverify -noautoopen "$img")"
  mount="$(printf '%s\n' "$attached" | sed -n 's/.*\(\/Volumes\/.*\)$/\1/p')"
  mount="${mount%%$'\n'*}"
  if [[ -z "$mount" || ! -d "$mount" ]]; then
    echo "Non riesco a montare $img" >&2
    printf '%s\n' "$attached" >&2
    exit 1
  fi
  printf '%s\n' "$mount"
}

# Icona del file .dmg (Scrivania). Il logo del disco, una volta aperto, è .VolumeIcon.icns.
set_dmg_file_icon() {
  local target="$1"
  [[ -f "$target" ]] || return 0
  osascript <<EOF
use framework "AppKit"
set iconImage to current application's NSImage's alloc()'s initWithContentsOfFile:"${ROOT}/icon.icns"
if iconImage is missing value then error "icona illeggibile"
set ok to current application's NSWorkspace's sharedWorkspace()'s setIcon:iconImage forFile:"${target}" options:0
if (ok as boolean) is false then error "icona del file non impostata"
EOF
}

command -v SetFile >/dev/null
command -v GetFileInfo >/dev/null

# Solo ViceCut.app nello staging: il collegamento a /Applications si crea sul volume montato,
# così hdiutil non può copiare il contenuto di /Applications.
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/ViceCut.app"

detach_named_volumes
RW="$DIST/ViceCut-rw.dmg"
rm -f "$RW"
hdiutil create -volname ViceCut -srcfolder "$STAGE" -ov -format UDRW "$RW"
MOUNT="$(mount_image "$RW" -readwrite)"
ln -s /Applications "$MOUNT/Applications"
cp "$ROOT/icon.icns" "$MOUNT/.VolumeIcon.icns"
SetFile -c icnC "$MOUNT/.VolumeIcon.icns"
SetFile -a V "$MOUNT/.VolumeIcon.icns"
SetFile -a C "$MOUNT"
sync
hdiutil detach -force "$MOUNT"

rm -f "$DIST/ViceCut.dmg"
hdiutil convert "$RW" -format UDZO -ov -o "$DIST/ViceCut.dmg"
rm -f "$RW"

detach_named_volumes
MOUNT="$(mount_image "$DIST/ViceCut.dmg" -readonly)"
if [[ ! -L "$MOUNT/Applications" || "$(readlink "$MOUNT/Applications")" != "/Applications" ]]; then
  echo "Il collegamento Applications nel DMG non è valido." >&2
  exit 1
fi
if [[ -e "$MOUNT/ViceTranscribe.app" ]]; then
  echo "ViceTranscribe.app non deve stare accanto a ViceCut.app." >&2
  exit 1
fi
APP_COUNT="$(find "$MOUNT" -mindepth 1 -maxdepth 1 -name '*.app' -print | wc -l | tr -d ' ')"
if [[ "$APP_COUNT" != "1" || ! -d "$MOUNT/ViceCut.app" ]]; then
  echo "Il DMG deve contenere una sola ViceCut.app in cima (trovate: $APP_COUNT)." >&2
  exit 1
fi
if [[ ! -f "$MOUNT/.VolumeIcon.icns" ]]; then
  echo "Manca .VolumeIcon.icns sul volume." >&2
  exit 1
fi
if ! cmp -s "$ROOT/icon.icns" "$MOUNT/.VolumeIcon.icns"; then
  echo "L'icona del volume non coincide con icon.icns." >&2
  exit 1
fi
VOL_FLAGS="$(GetFileInfo -a "$MOUNT")"
if [[ "$VOL_FLAGS" != *C* ]]; then
  echo "Manca il flag dell'icona personalizzata sul volume ($VOL_FLAGS)." >&2
  exit 1
fi
if ! cmp -s "$ROOT/server.py" "$MOUNT/ViceCut.app/Contents/Resources/server.py"; then
  echo "server.py nel DMG non coincide con il repo." >&2
  exit 1
fi
if ! grep -q -- '--no-simulate' "$MOUNT/ViceCut.app/Contents/Resources/server.py"; then
  echo "server.py nel DMG non contiene --no-simulate." >&2
  exit 1
fi
if [[ ! -x "$MOUNT/ViceCut.app/Contents/Resources/helpers/ViceTranscribe.app/Contents/MacOS/transcribe" ]]; then
  echo "Manca il trascrittore dentro ViceCut.app." >&2
  exit 1
fi
if [[ ! -f "$MOUNT/ViceCut.app/Contents/Resources/icon.icns" ]]; then
  echo "Manca icon.icns dentro ViceCut.app." >&2
  exit 1
fi
hdiutil detach -force "$MOUNT"

detach_named_volumes
if [[ -d "$HOME/Desktop" ]]; then
  cp -f "$DIST/ViceCut.dmg" "$HOME/Desktop/ViceCut.dmg"
  set_dmg_file_icon "$HOME/Desktop/ViceCut.dmg"
fi
if [[ -d "$HOME/Desktop/twitch" ]]; then
  cp -f "$DIST/ViceCut.dmg" "$HOME/Desktop/twitch/ViceCut.dmg"
  set_dmg_file_icon "$HOME/Desktop/twitch/ViceCut.dmg"
fi
set_dmg_file_icon "$DIST/ViceCut.dmg"
echo "ARCH=$ARCH"
echo "DMG=$DIST/ViceCut.dmg"
lipo -info "$APP/Contents/MacOS/ViceCut" || true

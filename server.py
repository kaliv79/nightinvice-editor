#!/usr/bin/env python3
"""ViceCut — server locale. Solo libreria standard di Python.

I segni sul ritmo usano librosa, se è installato. Senza, il resto funziona.
"""

import base64
import cgi
import ctypes
import json
import mimetypes
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPORTS = ROOT / "exports"
TMP = ROOT / "tmp"
IMPORTS = ROOT / "imports"
BAD_LINK = "Incolla un link http o https del video."
BAD_SCHEME = "Il link deve iniziare con http o https."
YTDLP_MISSING = "Per importare i link serve yt-dlp. Installalo e riprova (su Mac: brew install yt-dlp)."
NIV_DESKTOP_LOGO = Path.home() / "Desktop" / "niv-logo.png"
LEGACY_DESKTOP_LOGO = Path.home() / "Desktop" / "Logo angolo NightInVice.png"


def default_logo_path():
    if NIV_DESKTOP_LOGO.is_file():
        return str(NIV_DESKTOP_LOGO)
    if LEGACY_DESKTOP_LOGO.is_file():
        return str(LEGACY_DESKTOP_LOGO)
    return str(NIV_DESKTOP_LOGO)
MUSIC_FILENAMES = (
    "ViceCut 120 BPM export.mp3",
    "ViceCut 120 BPM copia.mp3",
    "ViceCut 120 BPM.mp3",
    "Flour on the Handle.mp3",
)
SESSION_FILE = ROOT / "autosave.vicecut.json"
UI_PREFS_FILE = ROOT / "ui-prefs.json"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
FORMATS = {
    "youtube": (1920, 1080),
    "youtube_long": (1920, 1080),
    "youtube_short": (1080, 1920),
    "instagram": (1080, 1920),
    "facebook_long": (1080, 1080),
    "facebook_short": (1080, 1920),
    "tiktok": (1080, 1920),
    "short": (1080, 1920),
    "square": (1080, 1080),
    "classic": (1440, 1080),
}
LOGO_MARGIN = 0.03
LOGO_CORNERS = frozenset({"tl", "tr", "bl", "br"})
QUALITY_CRF = {"low": "28", "medium": "23", "high": "20", "very_high": "16"}
FONT_FILENAMES = (
    "LiberationSans-Regular.ttf",
    "Arial.ttf",
    "arial.ttf",
    "Arial Unicode.ttf",
    "segoeui.ttf",
    "SegoeUI.ttf",
    "DejaVuSans.ttf",
    "FreeSans.ttf",
    "NotoSans-Regular.ttf",
    "Helvetica.ttc",
    "Times New Roman.ttf",
)

JOBS = {}
JOBS_LOCK = threading.Lock()
PENDING_MUSIC = None
PENDING_MUSIC_LOCK = threading.Lock()
MUSIC_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".m4a",
    ".aac",
    ".flac",
    ".ogg",
    ".aiff",
    ".aif",
    ".caf",
    ".wma",
}
_FFMPEG = None
_HAS_DRAWTEXT = None


def bundled_ffmpeg_candidates():
    names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",)
    roots = [
        ROOT / "vendor" / "ffmpeg",
        ROOT / "ffmpeg",
        ROOT.parent / "vendor" / "ffmpeg",
    ]
    machine = (os.uname().machine if hasattr(os, "uname") else "").lower()
    if sys.platform == "darwin":
        keys = ["macos-arm64" if machine in {"arm64", "aarch64"} else "macos-x64", "macos-arm64", "macos-x64"]
    elif sys.platform.startswith("linux"):
        keys = ["linux-x64", "linux-arm64"]
    elif os.name == "nt":
        keys = ["windows-x64"]
    else:
        keys = []
    found = []
    for root in roots:
        for name in names:
            found.append(str(root / name))
        for key in keys:
            for name in names:
                found.append(str(root / key / name))
    return found


def find_ffmpeg():
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG
    candidates = []
    candidates.extend(bundled_ffmpeg_candidates())
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)
    candidates.extend(
        [
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "/usr/bin/ffmpeg",
            "C:\\ffmpeg\\bin\\ffmpeg.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe"),
        ]
    )
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            _FFMPEG = candidate
            return candidate
    raise RuntimeError(FFMPEG_MISSING)


FFMPEG_MISSING = (
    "ffmpeg non è installato. "
    "Mac: brew install ffmpeg. "
    "Windows: winget install ffmpeg. "
    "Linux: sudo apt install ffmpeg."
)


def find_ffprobe():
    ffmpeg = find_ffmpeg()
    folder = os.path.dirname(ffmpeg)
    for name in (("ffprobe.exe", "ffprobe") if os.name == "nt" else ("ffprobe",)):
        sibling = os.path.join(folder, name)
        if os.path.isfile(sibling) and os.access(sibling, os.X_OK):
            return sibling
    found = shutil.which("ffprobe")
    if found:
        return found
    raise RuntimeError("ffprobe non trovato accanto a ffmpeg.")


_FILTER_CACHE = {}


def ffmpeg_has_filter(name):
    global _HAS_DRAWTEXT
    if name == "drawtext" and _HAS_DRAWTEXT is not None:
        return _HAS_DRAWTEXT
    if name in _FILTER_CACHE:
        return _FILTER_CACHE[name]
    result = subprocess.run(
        [find_ffmpeg(), "-hide_banner", "-filters"],
        capture_output=True,
        text=True,
    )
    found = False
    for line in result.stdout.splitlines():
        bits = line.split()
        if len(bits) >= 2 and bits[1] == name:
            found = True
            break
    _FILTER_CACHE[name] = found
    if name == "drawtext":
        _HAS_DRAWTEXT = found
    return found


def music_search_dirs():
    home = Path.home()
    dirs = [
        ROOT / "mp3",
        home / "mp3",
        home / "Desktop" / "mp3",
        home / "Music" / "mp3",
        home / "Music",
        home / "Scrivania" / "mp3",
    ]
    extra = os.environ.get("VICECUT_MUSIC_DIR", "").strip()
    if extra:
        dirs.insert(0, Path(extra).expanduser())
    seen = set()
    out = []
    for folder in dirs:
        try:
            resolved = folder.expanduser().resolve()
        except OSError:
            resolved = folder
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        out.append(folder)
    return out


def find_music_file(names=None):
    wanted = tuple(names) if names else MUSIC_FILENAMES
    for folder in music_search_dirs():
        for name in wanted:
            path = folder / name
            try:
                if path.is_file() and path.stat().st_size > 0:
                    return str(path)
            except OSError:
                continue
    return None


def default_music_path():
    return find_music_file() or ""


def desktop_music_bin_path():
    return find_music_file(("ViceCut 120 BPM copia.mp3", "ViceCut 120 BPM export.mp3", "ViceCut 120 BPM.mp3"))


def font_search_dirs():
    home = Path.home()
    dirs = []
    if sys.platform == "darwin":
        dirs.extend(
            [
                Path("/System/Library/Fonts/Supplemental"),
                Path("/System/Library/Fonts"),
                Path("/Library/Fonts"),
                home / "Library" / "Fonts",
            ]
        )
    elif sys.platform == "win32":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    else:
        dirs.extend(
            [
                Path("/usr/share/fonts/truetype/liberation"),
                Path("/usr/share/fonts/truetype/dejavu"),
                Path("/usr/share/fonts/truetype/freefont"),
                Path("/usr/share/fonts/truetype"),
                Path("/usr/share/fonts"),
                Path("/usr/local/share/fonts"),
                home / ".fonts",
                home / ".local" / "share" / "fonts",
            ]
        )
    dirs.append(ROOT / "fonts")
    extra = os.environ.get("VICECUT_FONT_DIR", "").strip()
    if extra:
        dirs.insert(0, Path(extra).expanduser())
    return dirs


def find_font():
    names = []
    for name in FONT_FILENAMES:
        if name not in names:
            names.append(name)
    walk_roots = {
        ROOT / "fonts",
        Path("/usr/share/fonts"),
        Path("/usr/share/fonts/truetype"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".fonts",
        Path.home() / ".local" / "share" / "fonts",
    }
    for folder in font_search_dirs():
        try:
            if not folder.is_dir():
                continue
        except OSError:
            continue
        for name in names:
            path = folder / name
            try:
                if path.is_file():
                    return str(path)
            except OSError:
                continue
        if folder in walk_roots:
            try:
                for child in folder.rglob("*"):
                    if child.is_file() and child.name in names:
                        return str(child)
            except OSError:
                continue
    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            result = subprocess.run(
                [fc_list, "-f", "%{file}\n", ":family=Sans"],
                capture_output=True,
                text=True,
                timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result:
            for line in result.stdout.splitlines():
                path = line.strip()
                if path and os.path.isfile(path) and path.lower().endswith((".ttf", ".otf", ".ttc")):
                    return path
    bundled = ROOT / "fonts" / "LiberationSans-Regular.ttf"
    if bundled.is_file():
        return str(bundled)
    return None


def open_local_path(path, reveal=False):
    target = os.path.abspath(str(path))
    if sys.platform == "darwin":
        if reveal and os.path.isfile(target):
            subprocess.run(["open", "-R", target], check=False)
        else:
            subprocess.run(["open", target], check=False)
        return True
    if sys.platform == "win32":
        if reveal and os.path.isfile(target):
            subprocess.run(["explorer", "/select,", target], check=False)
        else:
            folder = target if os.path.isdir(target) else os.path.dirname(target)
            try:
                os.startfile(folder)  # type: ignore[attr-defined]
            except OSError:
                subprocess.run(["explorer", folder], check=False)
        return True
    folder = target if os.path.isdir(target) else os.path.dirname(target)
    opener = shutil.which("xdg-open") or shutil.which("gio")
    if opener:
        args = [opener, "open", folder] if os.path.basename(opener) == "gio" else [opener, folder]
        subprocess.run(args, check=False)
        return True
    return False


def open_external_url(url):
    target = str(url or "").strip()
    if not target:
        return False
    if sys.platform == "darwin":
        subprocess.run(["open", target], check=False)
        return True
    if sys.platform == "win32":
        try:
            os.startfile(target)  # type: ignore[attr-defined]
            return True
        except OSError:
            subprocess.run(["cmd", "/c", "start", "", target], check=False)
            return True
    opener = shutil.which("xdg-open") or shutil.which("gio")
    if opener:
        args = [opener, "open", target] if os.path.basename(opener) == "gio" else [opener, target]
        subprocess.run(args, check=False)
        return True
    try:
        webbrowser.open(target)
        return True
    except webbrowser.Error:
        return False


def bulk_automation_supported():
    return sys.platform == "darwin"


def num(raw, key, default, lo, hi):
    try:
        value = float(raw.get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    if value != value:
        value = float(default)
    return max(lo, min(hi, value))


def clean_logo_corner(raw):
    corner = str(raw.get("logoCorner") or "br").strip().lower()
    if corner in LOGO_CORNERS or corner == "custom":
        return corner
    return "br"


def raster_dimensions(path):
    """Larghezza e altezza per PNG o JPEG."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(24)
    except OSError:
        return None
    if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", head[16:24])
        if width > 0 and height > 0:
            return width, height
        return None
    if head[:2] != b"\xff\xd8":
        return None
    try:
        with open(path, "rb") as handle:
            handle.seek(2)
            while True:
                marker_prefix = handle.read(1)
                if not marker_prefix:
                    return None
                if marker_prefix != b"\xff":
                    continue
                marker = handle.read(1)
                if not marker or marker == b"\xff":
                    continue
                if marker in (b"\xc0", b"\xc2"):
                    handle.read(3)
                    data = handle.read(4)
                    if len(data) < 4:
                        return None
                    height, width = struct.unpack(">HH", data)
                    if width > 0 and height > 0:
                        return width, height
                    return None
                if marker == b"\xd9":
                    return None
                size_bytes = handle.read(2)
                if len(size_bytes) < 2:
                    return None
                size = struct.unpack(">H", size_bytes)[0]
                if size < 2:
                    return None
                handle.seek(size - 2, 1)
    except OSError:
        return None
    return None


def logo_aspect_ratio(settings, logo_path=None):
    try:
        aspect = float(settings.get("logoAspect") or 0)
    except (TypeError, ValueError):
        aspect = 0
    if aspect > 0:
        return aspect
    if logo_path:
        dims = raster_dimensions(logo_path)
        if dims:
            width, height = dims
            if width > 0:
                return height / width
    return 1.0


def logo_corner_fractions(corner, logo_w, width, height, aspect):
    height_frac = (logo_w * width * aspect) / max(1, height)
    margin = LOGO_MARGIN
    clamp = lambda value: max(0.0, min(0.92, value))
    if corner == "tl":
        return clamp(margin), clamp(margin)
    if corner == "tr":
        return clamp(1.0 - logo_w - margin), clamp(margin)
    if corner == "bl":
        return clamp(margin), clamp(1.0 - height_frac - margin)
    return clamp(1.0 - logo_w - margin), clamp(1.0 - height_frac - margin)


def logo_xy_for_output(settings, width, height, logo_path=None):
    corner = settings.get("logoCorner") or "br"
    if corner not in LOGO_CORNERS:
        return settings["logoX"], settings["logoY"]
    aspect = logo_aspect_ratio(settings, logo_path)
    return logo_corner_fractions(corner, settings["logoW"], width, height, aspect)


def clean_name(name):
    base = os.path.basename(str(name or "").strip()) or "nightinvice.mp4"
    base = re.sub(r"[^A-Za-z0-9._ ()-]+", "_", base)
    if not base.lower().endswith(".mp4"):
        base += ".mp4"
    if base.strip("._ ") in {"", "mp4"}:
        base = "nightinvice.mp4"
    return base


def clean_settings(raw):
    if not isinstance(raw, dict):
        raise ValueError("Impostazioni non valide.")
    fmt = raw.get("format") or "youtube"
    if fmt not in FORMATS:
        raise ValueError("Formato non valido.")
    fit = raw.get("fit") or ("blur" if raw.get("blurBg") else "crop")
    if fit not in {"crop", "blur", "color"}:
        raise ValueError("Adattamento non valido.")
    quality = raw.get("quality") or "high"
    if quality not in QUALITY_CRF:
        raise ValueError("Qualità non valida.")
    scope = raw.get("exportScope") or "social"
    if scope not in {"social", "canvas"}:
        raise ValueError("Esportazione non valida.")
    container = raw.get("container") or "mp4"
    if container not in {"mp4", "webm"}:
        raise ValueError("Contenitore non valido.")
    color = raw.get("color") or "none"
    if color not in {"none", "bw", "warm", "cool"}:
        raise ValueError("Filtro colore non valido.")
    effects = raw.get("effects") or {}
    if not isinstance(effects, dict):
        effects = {}
    text = str(raw.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
    text = text[:160]
    clip_raw = raw.get("clipSeconds", None)
    if clip_raw in (None, "", "full", "intero", 0, "0"):
        clip_seconds = None
    else:
        try:
            clip_seconds = int(clip_raw)
        except (TypeError, ValueError):
            raise ValueError("Lunghezza clip non valida.")
        if clip_seconds not in (30, 60):
            raise ValueError("Lunghezza clip non valida.")
    trim_start = num(raw, "trimStart", 0, 0, 24 * 3600)
    trim_end = raw.get("trimEnd", None)
    if trim_end in ("", None):
        trim_end = None
    else:
        trim_end = float(trim_end)
        if trim_end <= trim_start:
            raise ValueError("La fine del ritaglio deve essere dopo l'inizio.")
        if trim_end - trim_start < 0.2:
            raise ValueError("Il ritaglio è troppo corto.")
    return {
        "format": fmt,
        "logoX": num(raw, "logoX", 0.79, 0, 0.95),
        "logoY": num(raw, "logoY", 0.65, 0, 0.95),
        "logoW": num(raw, "logoW", 0.18, 0.05, 0.7),
        "logoCorner": clean_logo_corner(raw),
        "logoAspect": num(raw, "logoAspect", 0, 0, 20),
        "useDefaultLogo": bool(raw.get("useDefaultLogo")),
        "coverLogo": raw.get("coverLogo") is True,
        "coverLogoX": num(raw, "coverLogoX", 0.02, 0, 0.95),
        "coverLogoY": num(raw, "coverLogoY", 0.02, 0, 0.95),
        "coverLogoW": num(raw, "coverLogoW", 0.18, 0.04, 0.8),
        "coverLogoH": num(raw, "coverLogoH", 0.12, 0.04, 0.8),
        "coverLogoColor": clean_hex_color(raw.get("coverLogoColor"), "000000"),
        "trimStart": trim_start,
        "trimEnd": trim_end,
        "text": text,
        "textX": num(raw, "textX", 0.08, 0, 0.95),
        "textY": num(raw, "textY", 0.72, 0, 0.95),
        "textSize": num(raw, "textSize", 0.06, 0.02, 0.2),
        "gameVol": num(raw, "gameVol", 0.9, 0, 1),
        "musicVol": num(raw, "musicVol", 0.16, 0, 1),
        "gameMuted": raw.get("gameMuted") is True,
        "musicMuted": raw.get("musicMuted") is True,
        "useDefaultMusic": bool(raw.get("useDefaultMusic")),
        "musicImportId": clean_import_id(raw.get("musicImportId") or "") if raw.get("musicImportId") else "",
        "musicStart": num(raw, "musicStart", 0, 0, 24 * 3600),
        "musicEnd": raw.get("musicEnd"),
        "musicSrcIn": num(raw, "musicSrcIn", 0, 0, 24 * 3600),
        "musicDelay": num(raw, "musicDelay", 0, 0, 24 * 3600),
        "musicDur": raw.get("musicDur"),
        "musicClips": normalize_music_clips_raw(raw),
        "speed": num(raw, "speed", 1, 0.5, 2),
        "hflip": bool(raw.get("hflip")),
        "fadeIn": num(raw, "fadeIn", 0, 0, 30),
        "fadeOut": num(raw, "fadeOut", 0, 0, 30),
        "brightness": num(raw, "brightness", 0, -1, 1),
        "contrast": num(raw, "contrast", 1, 0, 3),
        "saturation": num(raw, "saturation", 1, 0, 3),
        "gradeLift": num(raw, "gradeLift", 0, -1, 1),
        "gradeGamma": num(raw, "gradeGamma", 0, -1, 1),
        "gradeGain": num(raw, "gradeGain", 0, -1, 1),
        "gradeTemp": num(raw, "gradeTemp", 0, -1, 1),
        "gradeTint": num(raw, "gradeTint", 0, -1, 1),
        "color": color,
        "blurBg": fit == "blur",
        "fit": fit,
        "bgColor": clean_hex_color(raw.get("bgColor"), "111111"),
        "textColor": clean_hex_color(raw.get("textColor"), "ffffff"),
        "effects": {
            "vignette": bool(effects.get("vignette")),
            "sharp": bool(effects.get("sharp")),
            "grain": bool(effects.get("grain")),
            "cinema": bool(effects.get("cinema")),
            "glitch": bool(effects.get("glitch")),
            "flash": bool(effects.get("flash")),
            "stabilize": bool(effects.get("stabilize")),
            "blur": bool(effects.get("blur")),
        },
        "outputName": clean_name(raw.get("outputName")),
        "clipSeconds": clip_seconds,
        "importId": clean_import_id(raw.get("importId")),
        "clips": clean_clip_list(raw.get("clips")),
        "captions": clean_captions(raw.get("captions")),
        "texts": clean_overlay_list(raw.get("texts"), "text"),
        "shapes": clean_overlay_list(raw.get("shapes"), "shape"),
        "markers": clean_markers(raw.get("markers")),
        "angleImports": clean_angle_imports(raw.get("angleImports")),
        "quality": quality,
        "exportScope": scope,
        "container": container,
        "canvasW": even_canvas(raw.get("canvasW")),
        "canvasH": even_canvas(raw.get("canvasH")),
        "crossfade": num(raw, "crossfade", 0, 0, 2),
        "maintainPitch": raw.get("maintainPitch", True) is not False,
        "includeAudio": raw.get("includeAudio", True) is not False,
        "youtubeLoud": raw.get("youtubeLoud", True) is not False,
        "duckMusic": raw.get("duckMusic", True) is not False,
        "limiterOn": raw.get("limiterOn", True) is not False,
        "limiterCeiling": num(raw, "limiterCeiling", -1.5, -6, -0.5),
    }


def clean_effects_dict(raw):
    if not isinstance(raw, dict):
        return None
    cleaned = {
        "vignette": bool(raw.get("vignette")),
        "sharp": bool(raw.get("sharp")),
        "grain": bool(raw.get("grain")),
        "cinema": bool(raw.get("cinema")),
        "glitch": bool(raw.get("glitch")),
        "flash": bool(raw.get("flash")),
        "stabilize": bool(raw.get("stabilize")),
        "blur": bool(raw.get("blur")),
    }
    if not any(cleaned.values()):
        return None
    return cleaned


def clean_clip_list(raw):
    """Tagli in ordine di timeline. None lascia il vecchio ritaglio unico."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("Timeline non valida.")
    cleaned = []
    for item in raw[:240]:
        if not isinstance(item, dict):
            raise ValueError("Timeline non valida.")
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            raise ValueError("Timeline non valida.")
        if start != start or end != end or start < 0 or end > 24 * 3600 or end <= start:
            raise ValueError("Timeline non valida.")
        try:
            source = int(item.get("source") or 0)
        except (TypeError, ValueError):
            raise ValueError("Timeline non valida.")
        if source < 0 or source > 8:
            raise ValueError("Angolo non valido.")
        if end - start < 0.05:
            continue
        entry = {"start": round(start, 3), "end": round(end, 3), "source": source}
        effects = clean_effects_dict(item.get("effects"))
        if effects:
            entry["effects"] = effects
        cleaned.append(entry)
    if not cleaned:
        raise ValueError("La timeline è vuota.")
    return cleaned


def clean_hex_color(raw, default):
    text = str(raw or "").strip().lstrip("#")
    if len(text) == 3 and re.fullmatch(r"[0-9A-Fa-f]{3}", text):
        text = "".join(ch * 2 for ch in text)
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", text):
        return default
    return text.lower()


def even_canvas(raw):
    if raw in (None, "", 0, "0"):
        return 0
    try:
        number = int(float(raw))
    except (TypeError, ValueError):
        raise ValueError("Misura della tela non valida.")
    if number < 256 or number > 3840:
        raise ValueError("La tela deve stare fra 256 e 3840 pixel.")
    if number % 2:
        number -= 1
    return number


def clean_overlay_list(raw, kind):
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("Livelli non validi.")
    items = []
    for item in raw[:80]:
        if not isinstance(item, dict):
            raise ValueError("Livelli non validi.")
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            raise ValueError("Livelli non validi.")
        if start < 0 or end > 24 * 3600 or end - start < 0.05:
            continue
        entry = {
            "start": round(start, 3),
            "end": round(end, 3),
            "x": num(item, "x", 0.08, 0, 1),
            "y": num(item, "y", 0.7, 0, 1),
            "color": clean_hex_color(item.get("color"), "ffffff" if kind == "text" else "e6c27a"),
        }
        if kind == "text":
            text = str(item.get("text") or "").replace("\r", " ").replace("\n", " ").strip()[:160]
            if not text:
                continue
            entry["text"] = text
            entry["size"] = num(item, "size", 0.06, 0.02, 0.2)
        else:
            shape = item.get("kind") if item.get("kind") in {"rect", "ellipse"} else "rect"
            entry["kind"] = shape
            entry["w"] = num(item, "w", 0.22, 0.02, 1)
            entry["h"] = num(item, "h", 0.14, 0.02, 1)
        items.append(entry)
    return items


def clean_markers(raw):
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("Segni non validi.")
    markers = []
    for item in raw[:480]:
        if not isinstance(item, dict):
            continue
        try:
            stamp = float(item.get("time"))
        except (TypeError, ValueError):
            continue
        if stamp < 0 or stamp > 24 * 3600:
            continue
        name = str(item.get("name") or "Segno").replace("\r", " ").replace("\n", " ").strip()[:80] or "Segno"
        markers.append({
            "time": round(stamp, 3),
            "name": name,
            "color": clean_hex_color(item.get("color"), "e6c27a"),
        })
    return markers


def clean_captions(raw):
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("Sottotitoli non validi.")
    cues = []
    for item in raw[:400]:
        if not isinstance(item, dict):
            raise ValueError("Sottotitoli non validi.")
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            raise ValueError("Sottotitoli non validi.")
        text = str(item.get("text") or "").replace("\r", " ").replace("\n", " ").strip()[:180]
        if start < 0 or end > 24 * 3600 or end - start < 0.05 or not text:
            continue
        cues.append({"start": round(start, 3), "end": round(end, 3), "text": text})
    return cues


def clean_angle_imports(raw):
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("Angoli non validi.")
    return [clean_import_id(item) for item in raw[:8]]


def clip_parts(clip):
    if isinstance(clip, dict):
        start = float(clip["start"])
        end = None if clip.get("end") is None else float(clip["end"])
        source = int(clip.get("source") or 0)
        return start, end, source
    start = float(clip[0])
    end = None if clip[1] is None else float(clip[1])
    source = int(clip[2]) if len(clip) > 2 and clip[2] is not None else 0
    return start, end, source


def clip_piece_dict(start, end, source, effects=None):
    piece = {"start": start, "end": end, "source": source}
    if effects:
        piece["effects"] = effects
    return piece


def segment_effects_list(segments):
    out = []
    for segment in segments or []:
        if isinstance(segment, dict):
            out.append(clean_effects_dict(segment.get("effects")))
        else:
            out.append(None)
    return out


def slice_sequence(clips, clip_len, speed):
    """Spezza la sequenza montata. Ogni gruppo è una lista di pezzi del file originale."""
    if not clips:
        raise ValueError("La timeline è vuota.")
    speed = float(speed) if speed else 1.0
    if clip_len is None:
        return [list(clips)]
    normalized = [clip_parts(clip) for clip in clips]
    total_out = sum(end - start for start, end, _source in normalized) / speed
    groups = []
    for window_start, window_end in plan_segments(0, total_out, clip_len):
        pieces = []
        cursor = 0.0
        for clip in clips:
            start, end, source = clip_parts(clip)
            effects = clip.get("effects") if isinstance(clip, dict) else None
            dur_out = (end - start) / speed
            lo = max(cursor, window_start)
            hi = min(cursor + dur_out, window_end)
            if hi - lo >= 0.05:
                pieces.append(
                    clip_piece_dict(
                        round(start + (lo - cursor) * speed, 3),
                        round(start + (hi - cursor) * speed, 3),
                        source,
                        effects,
                    )
                )
            cursor += dur_out
        if pieces:
            groups.append(pieces)
    if not groups:
        raise ValueError("La timeline è vuota.")
    return groups


def pieces_output_duration(pieces, speed, video_path):
    total = 0.0
    full = None
    for clip in pieces:
        start, end, _source = clip_parts(clip)
        if end is None:
            if full is None:
                full = probe_duration(video_path)
            if full is None:
                return None
            end = full
        total += max(0.0, float(end) - float(start))
    if total <= 0:
        return None
    return total / float(speed or 1)


def clean_import_id(raw):
    text = str(raw or "").strip().lower()
    if not text:
        return ""
    if not re.fullmatch(r"[a-f0-9]{32}", text):
        raise ValueError("Importazione non valida.")
    return text


def validate_import_url(raw):
    """Accetta qualsiasi link http(s): siti di yt-dlp e file diretti. Non scarica nulla."""
    text = str(raw or "").strip()
    if not text or any(char.isspace() for char in text):
        raise ValueError(BAD_LINK)
    parts = urllib.parse.urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(BAD_SCHEME)
    try:
        host = (parts.hostname or "").lower().rstrip(".")
        parts.port
    except ValueError:
        raise ValueError(BAD_LINK)
    if not host:
        raise ValueError(BAD_LINK)
    return urllib.parse.urlunsplit((scheme, parts.netloc, parts.path, parts.query, ""))


def is_youtube_host(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")
    if host.startswith("www.") or host.startswith("m."):
        host = host.split(".", 1)[1]
    return host in {"youtube.com", "youtu.be", "youtube-nocookie.com"} or host.endswith(".youtube.com")


def find_ytdlp():
    # Homebrew first: a newer binary must win over an old yt-dlp earlier on PATH
    # and over the outdated Python module, which YouTube now rejects.
    for candidate in ("/opt/homebrew/bin/yt-dlp", "/usr/local/bin/yt-dlp"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return [candidate]
    found = shutil.which("yt-dlp")
    if found and os.path.isfile(found) and os.access(found, os.X_OK):
        return [found]
    try:
        probe = subprocess.run(
            [sys.executable, "-c", "import yt_dlp"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if probe.returncode == 0:
        return [sys.executable, "-m", "yt_dlp"]
    return None


def latest_import():
    """Ultimo video già scaricato, così riaprendo l'app non si riscarica."""
    if not IMPORTS.is_dir():
        return None
    best = None
    best_mtime = -1
    for folder in IMPORTS.iterdir():
        if not folder.is_dir() or not re.fullmatch(r"[a-f0-9]{32}", folder.name):
            continue
        video = folder / "video.mp4"
        try:
            if not video.is_file() or video.stat().st_size < 1000:
                continue
            mtime = video.stat().st_mtime
        except OSError:
            continue
        if mtime <= best_mtime:
            continue
        best_mtime = mtime
        title = "Video importato"
        title_file = folder / "title.txt"
        if title_file.is_file():
            try:
                title = title_file.read_text(encoding="utf-8").strip() or title
            except OSError:
                pass
        best = {"id": folder.name, "name": title[:180], "media": "/media/" + folder.name}
    return best


def resolve_import(import_id):
    if not import_id:
        return None
    folder = (IMPORTS / import_id).resolve()
    if folder.parent != IMPORTS.resolve() or not folder.is_dir():
        return None
    video = folder / "video.mp4"
    if video.is_file() and video.stat().st_size > 0:
        return str(video)
    return None


def ensure_video_thumb(import_id):
    video = resolve_import(import_id)
    if not video:
        return None
    thumb = os.path.join(os.path.dirname(video), "thumb.jpg")
    try:
        if os.path.isfile(thumb) and os.path.getmtime(thumb) >= os.path.getmtime(video) and os.path.getsize(thumb) > 0:
            return thumb
    except OSError:
        pass
    try:
        ffmpeg = find_ffmpeg()
    except RuntimeError:
        return None
    tmp = thumb + ".tmp.jpg"
    cmd = [
        ffmpeg, "-y", "-ss", "2", "-i", video,
        "-frames:v", "1", "-vf", "scale=480:-2",
        "-q:v", "4", tmp,
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
        if os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, thumb)
            return thumb
    except (OSError, subprocess.TimeoutExpired):
        pass
    if os.path.isfile(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
    return thumb if os.path.isfile(thumb) else None


def resolve_music_bin_file(name):
    if not name:
        return None
    for entry in music_bin_entries():
        if entry.get("name") == name and entry.get("path") and os.path.isfile(entry["path"]):
            return entry["path"]
    return None


def ensure_music_wave(audio_path):
    if not audio_path or not os.path.isfile(audio_path):
        return None
    try:
        stat = os.stat(audio_path)
    except OSError:
        return None
    TMP.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(audio_path))[:80]
    dest = TMP / ("wave-%s-%s-%s-368x248.png" % (safe, int(stat.st_mtime), stat.st_size))
    if dest.is_file() and dest.stat().st_size > 0:
        return str(dest)
    try:
        ffmpeg = find_ffmpeg()
    except RuntimeError:
        return None
    tmp = str(dest) + ".tmp.png"
    cmd = [
        ffmpeg, "-y", "-i", audio_path,
        "-filter_complex", "showwavespic=s=368x248:colors=#7eb6d6",
        "-frames:v", "1", tmp,
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25, check=False)
        if os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, dest)
            return str(dest)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if os.path.isfile(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
    return str(dest) if dest.is_file() else None


def normalize_music_clips_raw(raw):
    clips = raw.get("musicClips") if isinstance(raw, dict) else None
    if not isinstance(clips, list) or not clips:
        return []
    out = []
    for item in clips:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start", 0))
            end = float(item.get("end", start))
        except (TypeError, ValueError):
            continue
        if end - start < 0.02:
            continue
        import_id = item.get("musicImportId") or item.get("adoptId") or ""
        try:
            import_id = clean_import_id(import_id) if import_id else ""
        except ValueError:
            import_id = ""
        if not import_id:
            continue
        try:
            src_in = float(item.get("srcIn", 0) or 0)
        except (TypeError, ValueError):
            src_in = 0
        out.append(
            {
                "start": start,
                "end": end,
                "srcIn": max(0, src_in),
                "musicImportId": import_id,
            }
        )
    return out


def resolve_music_for_settings(settings, upload_path):
    if upload_path and os.path.isfile(upload_path) and os.path.getsize(upload_path) > 0:
        return upload_path
    import_id = settings.get("musicImportId") or ""
    if import_id:
        adopted = resolve_music_import(import_id)
        if adopted:
            return adopted
    music = default_music_path()
    if settings.get("useDefaultMusic") and music and os.path.isfile(music):
        return music
    return None


def music_bin_entries():
    items = []
    seen = set()
    preferred = desktop_music_bin_path()
    candidates = []
    if preferred:
        candidates.append(preferred)
    found = default_music_path()
    if found:
        candidates.append(found)
    for folder in music_search_dirs():
        for name in MUSIC_FILENAMES:
            path = folder / name
            try:
                if path.is_file():
                    candidates.append(str(path))
            except OSError:
                continue
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        items.append({"name": os.path.basename(path), "path": path})
    return items


def read_session():
    if not SESSION_FILE.is_file():
        return None
    try:
        payload = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def write_session(payload):
    if not isinstance(payload, dict):
        return
    try:
        SESSION_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def read_ui_prefs():
    if not UI_PREFS_FILE.is_file():
        return {}
    try:
        payload = json.loads(UI_PREFS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def write_ui_prefs(prefs):
    if not isinstance(prefs, dict):
        return
    try:
        UI_PREFS_FILE.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


CLIP_SUMMARY_GROUPS = (
    ("youtube_long", "YouTube orizzontale"),
    ("youtube_short", "YouTube Short"),
    ("facebook_long", "Facebook quadrato"),
    ("facebook_short", "Facebook verticale"),
    ("instagram", "Instagram Reel"),
    ("tiktok", "TikTok"),
)


def clip_summary_roots():
    home = Path.home()
    roots = [
        home / "Desktop" / "ViceCut clip youtube facebook",
        home / "Scrivania" / "ViceCut clip youtube facebook",
        ROOT / "ViceCut clip youtube facebook",
    ]
    extra = os.environ.get("VICECUT_CLIP_DIR", "").strip()
    if extra:
        roots.insert(0, Path(extra).expanduser())
    seen = set()
    out = []
    for root in roots:
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        out.append(root)
    return out


def classify_ready_clip(path, folder_name=""):
    name = path.name.lower()
    folder = (folder_name or path.parent.name).lower()
    if "instagram" in folder or "instagram" in name or name.endswith("-reel.mp4"):
        return "instagram"
    if "tiktok" in folder or "tiktok" in name:
        return "tiktok"
    if (
        "facebook-short" in folder
        or "facebook_short" in folder
        or "facebook-short" in name
        or "short-facebook" in name
        or name.endswith("-short-facebook.mp4")
        or ("facebook" in name and "short" in name)
    ):
        return "facebook_short"
    if folder in {"facebook", "facebook-long", "facebook_long"} or name.endswith(
        ("-facebook.mp4", "-long-facebook.mp4")
    ) or ("facebook" in name and "short" not in name):
        return "facebook_long"
    if folder in {"shorts", "short", "youtube-shorts", "youtube-short"} or name.endswith(
        ("-short.mp4", "-shorts.mp4", "-youtube-short.mp4", "-short-youtube.mp4")
    ):
        return "youtube_short"
    if folder in {"youtube", "youtube-long", "youtube_long"} or name.endswith(
        ("-youtube.mp4", "-long-youtube.mp4")
    ) or ("youtube" in name and "short" not in name):
        return "youtube_long"
    return None


def ready_clip_summary():
    groups = {
        key: {
            "id": key,
            "label": label,
            "count": 0,
            "folder": "",
            "missing": True,
            "note": "",
            "files": [],
        }
        for key, label in CLIP_SUMMARY_GROUPS
    }
    inspected = []
    found_root = None
    for root in clip_summary_roots():
        inspected.append(str(root))
        if root.is_dir():
            found_root = root
            break
    expected_folders = {
        "youtube_long": "youtube",
        "youtube_short": "shorts",
        "facebook_long": "facebook",
        "facebook_short": "facebook-shorts",
        "instagram": "instagram",
        "tiktok": "tiktok",
    }
    if not found_root:
        for key, label in CLIP_SUMMARY_GROUPS:
            groups[key]["note"] = (
                "Cartella clip non trovata. Cercata: " + ", ".join(inspected)
            )
        return {
            "root": "",
            "rootMissing": True,
            "inspected": inspected,
            "groups": [groups[key] for key, _label in CLIP_SUMMARY_GROUPS],
        }

    folder_present = {}
    for key, folder_name in expected_folders.items():
        folder = found_root / folder_name
        folder_present[key] = folder.is_dir()
        if folder.is_dir():
            groups[key]["folder"] = str(folder)
            groups[key]["missing"] = False

    video_files = []
    try:
        for item in found_root.rglob("*"):
            if item.is_file() and item.suffix.lower() in VIDEO_EXT:
                video_files.append(item)
    except OSError:
        video_files = []

    for item in video_files:
        group = classify_ready_clip(item, item.parent.name)
        if not group:
            continue
        groups[group]["count"] += 1
        groups[group]["missing"] = False
        if not groups[group]["folder"]:
            groups[group]["folder"] = str(item.parent)
        if len(groups[group]["files"]) < 3:
            groups[group]["files"].append(item.name)

    for key, label in CLIP_SUMMARY_GROUPS:
        row = groups[key]
        expected = found_root / expected_folders[key]
        if row["count"]:
            row["note"] = "{0} file in {1}".format(row["count"], row["folder"] or str(found_root))
            row["missing"] = False
        elif folder_present.get(key):
            row["note"] = "Cartella presente ma senza clip: " + str(expected)
            row["folder"] = str(expected)
            row["missing"] = False
        else:
            row["folder"] = str(expected)
            row["missing"] = True
            row["note"] = "Cartella mancante: " + str(expected)
    return {
        "root": str(found_root),
        "rootMissing": False,
        "inspected": inspected,
        "groups": [groups[key] for key, _label in CLIP_SUMMARY_GROUPS],
    }


def export_needed_files(settings, video_paths, logo_path, music_path, logo_upload=False, music_upload=False):
    missing = []
    paths = video_paths if isinstance(video_paths, (list, tuple)) else [video_paths]
    video_ok = False
    for path in paths or []:
        if path and os.path.isfile(path) and os.path.getsize(path) > 0:
            video_ok = True
            break
    if not video_ok:
        missing.append("video")
    music_needed = bool(
        music_upload
        or settings.get("useDefaultMusic")
        or settings.get("musicImportId")
        or settings.get("musicClips")
    )
    if music_needed:
        music_ok = bool(music_path and os.path.isfile(music_path) and os.path.getsize(music_path) > 0)
        if settings.get("musicClips"):
            music_ok = True
            for clip in settings.get("musicClips") or []:
                import_id = clip.get("musicImportId") or ""
                resolved = resolve_music_import(import_id) if import_id else None
                if not resolved:
                    music_ok = False
                    break
        if not music_ok:
            missing.append("musica")
    logo_needed = bool(logo_upload or settings.get("useDefaultLogo"))
    if logo_needed and not (logo_path and os.path.isfile(logo_path)):
        missing.append("logo")
    return missing


def missing_files_message(missing):
    labels = {"video": "video", "musica": "musica", "logo": "logo"}
    names = [labels.get(item, item) for item in missing]
    if not names:
        return ""
    if len(names) == 1:
        return "Manca il file: " + names[0] + "."
    return "Mancano i file: " + ", ".join(names) + "."


def list_export_clips():
    if not EXPORTS.is_dir():
        return []
    rows = []
    for item in EXPORTS.iterdir():
        if not item.is_file():
            continue
        if item.suffix.lower() not in VIDEO_EXT:
            continue
        try:
            stat = item.stat()
        except OSError:
            continue
        rows.append(
            {
                "name": item.name,
                "path": str(item.resolve()),
                "mtime": stat.st_mtime,
                "size": stat.st_size,
            }
        )
    rows.sort(key=lambda row: row["mtime"], reverse=True)
    return rows


def settle_download(folder):
    exact = folder / "video.mp4"
    files = [item for item in folder.iterdir() if item.is_file() and ".part" not in item.name]
    mp4s = [item for item in files if item.suffix.lower() == ".mp4" and item.stat().st_size > 0]
    if exact.is_file() and exact.stat().st_size > 0:
        return exact
    if mp4s:
        mp4s.sort(key=lambda item: item.stat().st_size, reverse=True)
        if mp4s[0] != exact:
            mp4s[0].replace(exact)
        return exact
    others = [
        item
        for item in files
        if item.suffix.lower() in {".webm", ".mkv", ".mov", ".m4v"} and item.stat().st_size > 0
    ]
    if not others:
        raise RuntimeError("Non sono riuscito a scaricare questo link.")
    others.sort(key=lambda item: item.stat().st_size, reverse=True)
    result = subprocess.run(
        [find_ffmpeg(), "-y", "-i", str(others[0]), "-c", "copy", str(exact)],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if result.returncode != 0 or not exact.is_file():
        raise RuntimeError("Non sono riuscito a scaricare questo link.")
    return exact


def clear_download_files(folder):
    for item in list(folder.iterdir()):
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


def import_failure_message(stderr, stdout=""):
    text = "\n".join(part for part in (stderr, stdout) if part)
    low = text.lower()
    if "private video" in low or "video is private" in low:
        return "Questo video è privato."
    if "sign in to confirm" in low or "not a bot" in low:
        return "YouTube ha bloccato il download automatico. Riprova tra poco."
    if "video unavailable" in low or "has been removed" in low or "this video is unavailable" in low:
        return "Questo video non è disponibile."
    if "page needs to be reloaded" in low or "sabr streaming" in low or "unable to extract" in low:
        return "YouTube ha rifiutato il download. Dal Terminale: brew install yt-dlp"
    if "requested format is not available" in low or "only images are available" in low:
        return "Questo link non ha un formato video riproducibile."
    if "http error 403" in low or "403: forbidden" in low:
        return "YouTube ha bloccato il download. Dal Terminale: brew upgrade yt-dlp"
    for line in reversed(text.splitlines()):
        raw = line.strip()
        if not raw.startswith("ERROR:"):
            continue
        detail = raw.split("ERROR:", 1)[1].strip()
        detail = re.sub(r"^\[[^\]]+\]\s*", "", detail)
        detail = re.sub(r"^[A-Za-z0-9_-]{6,}:\s*", "", detail)
        detail = re.sub(r"\s+", " ", detail)[:220]
        if detail:
            return "Non sono riuscito a scaricare questo link. " + detail
    return "Non sono riuscito a scaricare questo link."


def youtube_should_retry(stderr, stdout=""):
    low = ((stderr or "") + "\n" + (stdout or "")).lower()
    needles = (
        "page needs to be reloaded",
        "sabr streaming",
        "unable to extract",
        "only images are available",
        "requested format is not available",
        "http error 403",
        "403: forbidden",
        "sign in to confirm",
    )
    return any(needle in low for needle in needles)


def stream_codec(path, selector):
    result = subprocess.run(
        [
            find_ffprobe(),
            "-v",
            "error",
            "-select_streams",
            selector,
            "-show_entries",
            "stream=codec_name",
            "-of",
            "csv=p=0",
            path,
        ],
        capture_output=True,
        text=True,
    )
    lines = [line.strip().lower() for line in (result.stdout or "").splitlines() if line.strip()]
    return lines[0] if lines else ""


def ensure_browser_mp4(path):
    """Il lettore del Mac apre H.264/HEVC con audio AAC. Il resto viene preparato."""
    path = Path(path)
    video = stream_codec(str(path), "v:0")
    audio = stream_codec(str(path), "a:0")
    video_ok = video in {"h264", "hevc"}
    audio_ok = audio in {"", "aac"}
    if video_ok and audio_ok:
        return path
    if not video:
        raise RuntimeError("Ho scaricato il file, ma non contiene un video.")
    dest = path.with_name("video.browser.mp4")
    cmd = [find_ffmpeg(), "-y", "-i", str(path)]
    if video_ok:
        cmd += ["-c:v", "copy"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    if not audio:
        cmd += ["-an"]
    elif audio_ok:
        cmd += ["-c:a", "copy"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "160k"]
    cmd += ["-movflags", "+faststart", str(dest)]
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if result.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError("Ho scaricato il video, ma il Mac non riesce a prepararlo per l'anteprima.")
    dest.replace(path)
    return path


def run_ytdlp(cmd, progress=None):
    """Esegue yt-dlp e, se c'è un lavoro, aggiorna la percentuale dalle righe [download]."""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        bufsize=1,
        env=env,
    )
    stdout_lines = []
    stderr_lines = []

    def pump(stream, bucket, track):
        for line in stream:
            bucket.append(line)
            if not track or progress is None:
                continue
            match = re.search(r"\[download\]\s+([\d.]+)%", line)
            if not match:
                continue
            percent = min(99, int(float(match.group(1))))
            progress["percent"] = percent
            progress["message"] = "Sto scaricando il video… {}%".format(percent)

    threads = (
        threading.Thread(target=pump, args=(proc.stdout, stdout_lines, True), daemon=True),
        threading.Thread(target=pump, args=(proc.stderr, stderr_lines, True), daemon=True),
    )
    for thread in threads:
        thread.start()
    code = proc.wait()
    for thread in threads:
        thread.join()

    class Result:
        returncode = code
        stdout = "".join(stdout_lines)
        stderr = "".join(stderr_lines)

    return Result()


def download_import(url, progress=None):
    tool = find_ytdlp()
    if not tool:
        raise RuntimeError(YTDLP_MISSING)
    import_id = uuid.uuid4().hex
    folder = IMPORTS / import_id
    folder.mkdir(parents=True, exist_ok=True)
    try:
        # --print da solo, su yt-dlp recente, attiva --simulate e non salva il file.
        # Niente -S ext:mp4: su yt-dlp 2026.10.26 quel sort sceglie l'm3u8 "Untested"
        # al posto degli stream HTTPS H.264+AAC. Il client web_embedded, nella stessa
        # stabile, chiede un PO token e risponde 403 (yt-dlp#17989; la correzione è
        # nel master del 14 nov 2026, non in una release stabile più nuova).
        base = [
            "--no-playlist",
            "--newline",
            "--no-mtime",
            "--no-simulate",
            "--ffmpeg-location",
            os.path.dirname(find_ffmpeg()),
            "-f",
            "bv*[height<=1080][vcodec^=avc1][protocol^=https]+ba[acodec^=mp4a][protocol^=https]"
            "/b[height<=1080][vcodec^=avc1][protocol^=https]"
            "/bv*[height<=1080][vcodec^=avc1]+ba[acodec^=mp4a]"
            "/b[height<=1080][vcodec^=avc1]/b[ext=mp4]/b",
            "--merge-output-format",
            "mp4",
            "-o",
            str(folder / "video.%(ext)s"),
            "--print",
            "after_move:%(title)s",
        ]
        result = None
        # Il secondo tentativo con il client Android resta solo per YouTube.
        # Gli altri link (Vimeo, Twitch, file mp4/mov/webm/m4v) usano lo stesso comando generico.
        clients = ("default,-web_embedded", "android_vr") if is_youtube_host(url) else (None,)
        for index, client in enumerate(clients):
            if index:
                clear_download_files(folder)
            cmd = list(tool) + base
            if client:
                cmd += ["--extractor-args", "youtube:player_client=" + client]
            cmd.append(url)
            result = run_ytdlp(cmd, progress)
            if result.returncode == 0:
                break
            if index == 0 and len(clients) > 1 and youtube_should_retry(result.stderr, result.stdout):
                continue
            raise RuntimeError(import_failure_message(result.stderr, result.stdout))
        if result is None or result.returncode != 0:
            raise RuntimeError(import_failure_message(
                result.stderr if result else "",
                result.stdout if result else "",
            ))
        try:
            saved = settle_download(folder)
        except RuntimeError:
            raise RuntimeError("Non sono riuscito a scaricare questo link. yt-dlp non ha salvato il video.")
        ensure_browser_mp4(saved)
        lines = [
            line.strip()
            for line in (result.stdout or "").splitlines()
            if line.strip() and not line.startswith("[")
        ]
        name = lines[-1] if lines else "Video importato"
        name = re.sub(r"[\r\n\t]+", " ", name)[:180] or "Video importato"
        (folder / "title.txt").write_text(name, encoding="utf-8")
        return {"id": import_id, "name": name}
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def run_import(job_id, url):
    with JOBS_LOCK:
        job = JOBS[job_id]
    try:
        info = download_import(url, job)
    except Exception as exc:
        message = str(exc).strip() or "Non sono riuscito a scaricare questo link."
        if "\n" in message or len(message) > 300:
            message = "Non sono riuscito a scaricare questo link."
        job["state"] = "error"
        job["error"] = message
        job["message"] = message
        return
    job["percent"] = 100
    job["state"] = "done"
    job["message"] = info["name"]
    job["importId"] = info["id"]
    job["importName"] = info["name"]
    job["output"] = "/media/" + info["id"]


def probe_duration(path):
    result = subprocess.run(
        [
            find_ffprobe(),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            path,
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def has_audio(path):
    result = subprocess.run(
        [
            find_ffprobe(),
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            path,
        ],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and "audio" in result.stdout


def output_duration(path, settings):
    start = settings["trimStart"]
    end = settings["trimEnd"]
    if end is not None:
        src = end - start
    else:
        full = probe_duration(path)
        if full is None:
            return None
        src = max(0.0, full - start)
    if src <= 0:
        return None
    return src / settings["speed"]


def plan_segments(start, end, clip_len):
    """Divide [start, end] in clip da clip_len secondi, senza un tetto sul numero.

    clip_len None restituisce l'intero intervallo. Se la durata non è un multiplo
    esatto, l'ultimo pezzo resta una clip più corta: non viene scartato.
    """
    start_ms = int(round(float(start) * 1000))
    end_ms = int(round(float(end) * 1000))
    if end_ms - start_ms < 200:
        raise ValueError("Il ritaglio è troppo corto.")
    if clip_len is None:
        return [(start_ms / 1000.0, end_ms / 1000.0)]
    clip_ms = int(clip_len) * 1000
    if clip_ms not in (30000, 60000):
        raise ValueError("Lunghezza clip non valida.")
    if end_ms - start_ms <= clip_ms:
        return [(start_ms / 1000.0, end_ms / 1000.0)]
    segments = []
    cursor = start_ms
    while cursor < end_ms:
        nxt = min(end_ms, cursor + clip_ms)
        segments.append((cursor / 1000.0, nxt / 1000.0))
        cursor = nxt
    return segments


FORMAT_FILE_TAGS = {
    "youtube": "long-youtube",
    "youtube_long": "long-youtube",
    "youtube_short": "short-youtube",
    "short": "short-youtube",
    "instagram": "instagram",
    "facebook_long": "long-facebook",
    "square": "long-facebook",
    "facebook_short": "short-facebook",
    "tiktok": "tiktok",
    "classic": "classic",
    "tela": "tela",
}


def format_file_tag(fmt):
    key = str(fmt or "youtube_long")
    return FORMAT_FILE_TAGS.get(key, key.replace("_", "-"))


def clip_output_name(output_name, index, count, variant):
    stem = output_name[:-4] if str(output_name).lower().endswith(".mp4") else str(output_name)
    width = max(2, len(str(count)))
    return "{0}-clip-{1:0{2}d}-{3}.mp4".format(stem, index, width, format_file_tag(variant))


def social_variants(settings):
    """Tre formati social, oppure solo la tela scelta in anteprima."""
    if settings.get("exportScope") == "canvas":
        width = settings.get("canvasW") or 0
        height = settings.get("canvasH") or 0
        if width and height:
            return (("tela", width, height),)
        fmt = settings.get("format") or "youtube"
        preset = FORMATS.get(fmt, FORMATS["youtube"])
        return ((format_file_tag(fmt), preset[0], preset[1]),)
    return (
        ("long-youtube", 1920, 1080),
        ("short-youtube", 1080, 1920),
        ("long-facebook", 1080, 1080),
    )


def grade_balance_filter(settings):
    """Lift / gamma / gain e temperatura / tinta come colorbalance ffmpeg."""
    lift = settings.get("gradeLift") or 0
    gamma = settings.get("gradeGamma") or 0
    gain = settings.get("gradeGain") or 0
    temp = settings.get("gradeTemp") or 0
    tint = settings.get("gradeTint") or 0
    if all(abs(value) < 0.002 for value in (lift, gamma, gain, temp, tint)):
        return None
    rs = lift * 0.28 + temp * 0.14
    gs = lift * 0.10 + gamma * 0.06 + tint * 0.10
    bs = lift * 0.28 - temp * 0.14
    rm = gamma * 0.22 + tint * 0.05
    gm = gamma * 0.22 - tint * 0.08
    bm = gamma * 0.22
    rh = gain * 0.28 + temp * 0.10
    gh = gain * 0.10 - tint * 0.06
    bh = gain * 0.28 - temp * 0.10
    return (
        "colorbalance=rs={rs:.4f}:gs={gs:.4f}:bs={bs:.4f}:"
        "rm={rm:.4f}:gm={gm:.4f}:bm={bm:.4f}:"
        "rh={rh:.4f}:gh={gh:.4f}:bh={bh:.4f}"
    ).format(rs=rs, gs=gs, bs=bs, rm=rm, gm=gm, bm=bm, rh=rh, gh=gh, bh=bh)


def color_filters(settings):
    saturation = 0.0 if settings["color"] == "bw" else settings["saturation"]
    filters = [
        "eq=brightness={brightness:.4f}:contrast={contrast:.4f}:saturation={saturation:.4f}".format(
            brightness=settings["brightness"],
            contrast=settings["contrast"],
            saturation=saturation,
        )
    ]
    if settings["color"] == "warm":
        filters.append("colorbalance=rs=0.12:gs=0.03:bs=-0.14:rm=0.06:bm=-0.06")
    elif settings["color"] == "cool":
        filters.append("colorbalance=rs=-0.10:gs=0.02:bs=0.14:rm=-0.05:bm=0.06")
    graded = grade_balance_filter(settings)
    if graded:
        filters.append(graded)
    return filters


def effect_filters(effects):
    """Ogni effetto acceso aggiunge un filtro ffmpeg. Spenti: la lista resta vuota."""
    filters = []
    if effects.get("vignette"):
        filters.append("vignette=angle=PI/4")
    if effects.get("sharp"):
        filters.append("unsharp=5:5:1.0:5:5:0.0")
    if effects.get("grain"):
        filters.append("noise=alls=8:allf=t+u")
    if effects.get("glitch"):
        filters.append("format=rgba,rgbashift=rh=4:bh=-4:gh=2:gv=-1,format=yuv420p")
    if effects.get("cinema"):
        filters.append("drawbox=x=0:y=0:w=iw:h=ih*0.12:color=black:t=fill")
        filters.append("drawbox=x=0:y=ih*0.88:w=iw:h=ih*0.12:color=black:t=fill")
    if effects.get("blur"):
        filters.append("gblur=sigma=12")
    return filters


def fade_filters(settings, out_dur, warnings):
    filters = []
    fade_in = settings["fadeIn"]
    fade_out = settings["fadeOut"]
    flash = settings["effects"].get("flash")
    limit = out_dur if out_dur and out_dur > 0 else None
    if fade_in > 0:
        duration = min(fade_in, limit) if limit else fade_in
        filters.append("fade=t=in:st=0:d={:.3f}:color=black".format(duration))
    elif flash:
        # Lampo bianco solo se la dissolvenza in entrata dell'utente è zero.
        duration = min(0.25, limit) if limit else 0.25
        filters.append("fade=t=in:st=0:d={:.3f}:color=white".format(duration))
    if fade_out > 0:
        if not limit:
            warnings.append("Dissolvenza in uscita saltata: durata del video sconosciuta.")
        elif limit > 0.05:
            duration = min(fade_out, limit)
            start = max(0.0, limit - duration)
            filters.append(
                "fade=t=out:st={:.3f}:d={:.3f}:color=black".format(start, duration)
            )
    return filters


def audio_chain(src, speed, volume, dst, pad_to=None, maintain_pitch=True):
    bits = ["aformat=sample_rates=48000:channel_layouts=stereo"]
    if abs(speed - 1) > 0.001:
        if maintain_pitch:
            bits.append("atempo={:.5f}".format(speed))
        else:
            bits.append("asetrate={:.3f}".format(48000 * speed))
            bits.append("aresample=48000")
    bits.append("volume={:.4f}".format(volume))
    if pad_to:
        bits.append("apad")
        bits.append("atrim=0:{:.3f}".format(pad_to))
    return "{0}{1}{2}".format(src, ",".join(bits), dst)


def build_music_clips_audio(parts, settings, music_inputs, window_start, window_end, dst="[mu]"):
    """Mix segmenti musica multipli sulla finestra di export (secondi timeline sorgente)."""
    speed = settings["speed"]
    hold_pitch = settings.get("maintainPitch", True)
    vol = settings["musicVol"]
    clips = settings.get("musicClips") or []
    labels = []
    for index, clip in enumerate(clips):
        import_id = clip.get("musicImportId") or ""
        input_index = music_inputs.get(import_id)
        if input_index is None:
            continue
        vis_start = max(clip["start"], window_start)
        vis_end = min(clip["end"], window_end)
        if vis_end - vis_start < 0.02:
            continue
        src_in = clip.get("srcIn", 0) + max(0.0, vis_start - clip["start"])
        dur = vis_end - vis_start
        delay_out = max(0.0, vis_start - window_start) / (speed or 1)
        tag = "[mseg{0}]".format(index)
        bits = ["aformat=sample_rates=48000:channel_layouts=stereo"]
        if src_in > 0.001:
            bits.append("atrim=start={:.3f}".format(src_in))
            bits.append("asetpts=PTS-STARTPTS")
        bits.append("atrim=0:{:.3f}".format(dur))
        bits.append("asetpts=PTS-STARTPTS")
        if abs(speed - 1) > 0.001:
            if hold_pitch:
                bits.append("atempo={:.5f}".format(speed))
            else:
                bits.append("asetrate={:.3f}".format(48000 * speed))
                bits.append("aresample=48000")
        bits.append("volume={:.4f}".format(vol))
        if delay_out > 0.001:
            ms = int(round(delay_out * 1000))
            bits.append("adelay={0}|{0}".format(ms))
        parts.append("[{0}:a]{1}{2}".format(input_index, ",".join(bits), tag))
        labels.append(tag)
    if not labels:
        return None
    if len(labels) == 1:
        parts.append("{0}anull{1}".format(labels[0], dst))
        return dst
    parts.append(
        "{0}amix=inputs={1}:duration=longest:dropout_transition=0:normalize=0{2}".format(
            "".join(labels), len(labels), dst
        )
    )
    return dst


def music_chain(music_index, settings, dst, pad_to=None):
    """Musica con offset sulla timeline (trim, ritardo, velocità, volume)."""
    speed = settings["speed"]
    hold_pitch = settings.get("maintainPitch", True)
    src_in = settings.get("musicSrcIn", 0) or 0
    delay = settings.get("musicDelay", 0) or 0
    dur = settings.get("musicDur")
    bits = ["aformat=sample_rates=48000:channel_layouts=stereo"]
    if src_in > 0.001:
        bits.append("atrim=start={:.3f}".format(src_in))
        bits.append("asetpts=PTS-STARTPTS")
    if dur not in (None, ""):
        try:
            clip_dur = float(dur)
        except (TypeError, ValueError):
            clip_dur = 0
        if clip_dur > 0.02:
            bits.append("atrim=0:{:.3f}".format(clip_dur))
            bits.append("asetpts=PTS-STARTPTS")
    if abs(speed - 1) > 0.001:
        if hold_pitch:
            bits.append("atempo={:.5f}".format(speed))
        else:
            bits.append("asetrate={:.3f}".format(48000 * speed))
            bits.append("aresample=48000")
    bits.append("volume={:.4f}".format(settings["musicVol"]))
    if delay > 0.001:
        ms = int(round(delay * 1000))
        bits.append("adelay={0}|{0}".format(ms))
    if pad_to:
        bits.append("apad")
        bits.append("atrim=0:{:.3f}".format(pad_to))
    label = "[{0}:a]".format(music_index)
    return "{0}{1}{2}".format(label, ",".join(bits), dst)


def chain(src, filters, dst):
    if not filters:
        return "{0}null{1}".format(src, dst)
    return "{0}{1}{2}".format(src, ",".join(filters), dst)


def escape_filter(value):
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", r"\'")
        .replace("%", "\\%")
    )


def fade_seconds(durations, crossfade):
    """Durata reale della dissolvenza: non più del 45% del taglio più corto."""
    if not durations or len(durations) < 2 or not crossfade or crossfade <= 0:
        return 0.0
    shortest = min(durations)
    fade = min(float(crossfade), shortest * 0.45)
    if fade < 0.05:
        return 0.0
    return fade


def concat_head(count, game_audio, durations=None, crossfade=0.0, per_clip_effects=None):
    """Unisce i tratti. Con crossfade > 0 usa una dissolvenza fra un taglio e il successivo."""
    parts = []
    video_labels = []
    audio_labels = []
    per_clip_effects = per_clip_effects or []
    for index in range(count):
        parts.append("[{0}:v]setpts=PTS-STARTPTS,setsar=1[cv{0}]".format(index))
        out_v = "cv{0}".format(index)
        fx = per_clip_effects[index] if index < len(per_clip_effects) else None
        if fx:
            graded = effect_filters(fx)
            if graded:
                out_v = "cfx{0}".format(index)
                parts.append(chain("[cv{0}]".format(index), graded, "[{0}]".format(out_v)))
        video_labels.append("[{0}]".format(out_v))
        if game_audio:
            parts.append(
                "[{0}:a]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[ca{0}]".format(
                    index
                )
            )
            audio_labels.append("[ca{0}]".format(index))
    fade = fade_seconds(durations, crossfade) if durations and len(durations) == count else 0.0
    audio_label = None
    if fade > 0:
        label = video_labels[0]
        acc = durations[0]
        for index in range(1, count):
            out = "[srcv]" if index == count - 1 else "[xf{0}]".format(index)
            offset = max(0.0, acc - fade)
            parts.append(
                "{left}{right}xfade=transition=fade:duration={dur:.3f}:offset={offset:.3f}{out}".format(
                    left=label,
                    right=video_labels[index],
                    dur=fade,
                    offset=offset,
                    out=out,
                )
            )
            label = out
            acc += durations[index] - fade
        if game_audio:
            alabel = audio_labels[0]
            for index in range(1, count):
                aout = "[srca]" if index == count - 1 else "[af{0}]".format(index)
                parts.append(
                    "{left}{right}acrossfade=d={dur:.3f}:c1=tri:c2=tri{out}".format(
                        left=alabel, right=audio_labels[index], dur=fade, out=aout
                    )
                )
                alabel = aout
            audio_label = "[srca]"
    else:
        parts.append("{0}concat=n={1}:v=1:a=0[srcv]".format("".join(video_labels), count))
        if game_audio:
            parts.append("{0}concat=n={1}:v=0:a=1[srca]".format("".join(audio_labels), count))
            audio_label = "[srca]"
    return ";".join(parts), "[srcv]", audio_label


def build_graph(
    settings,
    width,
    height,
    logo_index,
    text_mode,
    text_index,
    music_index,
    game_audio,
    out_dur,
    warnings,
    video_src="[0:v]",
    audio_src="[0:a]",
    caption_layers=None,
    music_inputs=None,
):
    parts = []
    src = video_src
    if settings["hflip"]:
        parts.append("{0}hflip[srcf]".format(src))
        src = "[srcf]"
    if settings["effects"].get("stabilize"):
        parts.append("{0}deshake[stab]".format(src))
        src = "[stab]"
    fit = settings.get("fit") or ("blur" if settings["blurBg"] else "crop")
    if fit == "blur":
        parts.append("{0}split[bg][fg]".format(src))
        parts.append(
            "[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24:2,setsar=1[bgb]".format(
                w=width, h=height
            )
        )
        parts.append(
            "[fg]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[fgf]".format(
                w=width, h=height
            )
        )
        parts.append(
            "[bgb][fgf]overlay=(main_w-overlay_w)/2:(main_h-overlay_h)/2:format=auto:shortest=1[base]"
        )
    elif fit == "color":
        parts.append(
            "{src}scale={w}:{h}:force_original_aspect_ratio=decrease,"
            "pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x{color},setsar=1[base]".format(
                src=src, w=width, h=height, color=settings.get("bgColor") or "111111"
            )
        )
    else:
        parts.append(
            "{src}scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[base]".format(
                src=src, w=width, h=height
            )
        )

    graded = []
    graded.extend(color_filters(settings))
    if abs(settings["speed"] - 1) > 0.001:
        graded.append("setpts={0:.6f}*PTS".format(1.0 / settings["speed"]))
    graded.extend(effect_filters(settings["effects"]))
    parts.append(chain("[base]", graded, "[graded]"))
    current = "[graded]"

    if settings.get("coverLogo"):
        cover_x = max(0, min(width - 2, int(round(settings.get("coverLogoX", 0.02) * width))))
        cover_y = max(0, min(height - 2, int(round(settings.get("coverLogoY", 0.02) * height))))
        cover_w = max(2, int(round(settings.get("coverLogoW", 0.18) * width)))
        cover_h = max(2, int(round(settings.get("coverLogoH", 0.12) * height)))
        if cover_x + cover_w > width:
            cover_w = max(2, width - cover_x)
        if cover_y + cover_h > height:
            cover_h = max(2, height - cover_y)
        cover_color = settings.get("coverLogoColor") or "000000"
        parts.append(
            "{current}drawbox=x={x}:y={y}:w={w}:h={h}:color=0x{color}@1:t=fill[covered]".format(
                current=current, x=cover_x, y=cover_y, w=cover_w, h=cover_h, color=cover_color
            )
        )
        current = "[covered]"

    if logo_index is not None:
        logo_px = max(8, int(round(settings["logoW"] * width)))
        logo_x = int(round(settings["logoX"] * width))
        logo_y = int(round(settings["logoY"] * height))
        parts.append("[{0}:v]scale={1}:-1,format=rgba[lg]".format(logo_index, logo_px))
        parts.append(
            "{current}[lg]overlay={x}:{y}:format=auto:shortest=1[withlogo]".format(
                current=current, x=logo_x, y=logo_y
            )
        )
        current = "[withlogo]"

    if text_mode == "png":
        parts.append("[{0}:v]format=rgba[tx]".format(text_index))
        parts.append(
            "{current}[tx]overlay=0:0:format=auto:shortest=1[withtext]".format(current=current)
        )
        current = "[withtext]"
    elif text_mode == "drawtext":
        font = find_font()
        if not font:
            raise RuntimeError("Non trovo un font utilizzabile per il titolo.")
        font_px = max(12, int(round(settings["textSize"] * height)))
        text_x = int(round(settings["textX"] * width))
        text_y = int(round(settings["textY"] * height))
        shadow = max(2, int(round(font_px * 0.06)))
        parts.append(
            "{current}drawtext=fontfile='{font}':textfile='{textfile}':expansion=none:"
            "fontsize={size}:fontcolor=0x{color}:shadowcolor=black@0.8:shadowx={sx}:shadowy={sy}:"
            "x={x}:y={y}[withtext]".format(
                current=current,
                font=escape_filter(font),
                textfile="{TEXTFILE}",
                size=font_px,
                color=settings.get("textColor") or "ffffff",
                sx=shadow,
                sy=shadow,
                x=text_x,
                y=text_y,
            )
        )
        current = "[withtext]"

    for index, (input_index, cue_start, cue_end) in enumerate(caption_layers or []):
        label = "[cap{0}]".format(index)
        parts.append("[{0}:v]format=rgba[cpng{1}]".format(input_index, index))
        parts.append(
            "{current}[cpng{index}]overlay=0:0:format=auto:eof_action=pass:enable='between(t\\,{start:.3f}\\,{end:.3f})'{label}".format(
                current=current,
                index=index,
                start=cue_start,
                end=cue_end,
                label=label,
            )
        )
        current = label

    tail = fade_filters(settings, out_dur, warnings)
    tail.append("format=yuv420p")
    tail.append("setsar=1")
    parts.append(chain(current, tail, "[vout]"))

    audio_out = mix_audio(
        parts, settings, music_index, game_audio, out_dur, warnings, audio_src, music_inputs=music_inputs
    )
    return ";".join(parts), audio_out


def mix_audio(parts, settings, music_index, game_audio, out_dur, warnings, audio_src, music_inputs=None):
    """Mix relativo di gioco e musica. Il ducking, se c'è, sta prima del loudnorm."""
    speed = settings["speed"]
    hold_pitch = settings.get("maintainPitch", True)
    if settings.get("gameMuted"):
        game_audio = False
    music_clips = settings.get("musicClips") or []
    use_clip_mix = bool(music_clips and music_inputs)
    window_start = settings.get("musicWindowStart")
    if window_start is None:
        window_start = settings.get("trimStart", 0) or 0
    window_end = settings.get("musicWindowEnd")
    if window_end is None:
        window_end = window_start + (out_dur or 0) * (speed or 1)
    if settings.get("musicMuted"):
        music_index = None
        use_clip_mix = False
    music_label = None
    if use_clip_mix:
        music_label = build_music_clips_audio(
            parts, settings, music_inputs, float(window_start), float(window_end), "[mu]"
        )
        if not music_label:
            use_clip_mix = False
    if game_audio and (music_index is not None or use_clip_mix):
        parts.append(audio_chain(audio_src, speed, settings["gameVol"], "[ga]", maintain_pitch=hold_pitch))
        if not use_clip_mix:
            parts.append(music_chain(music_index, settings, "[mu]"))
        game_label = "[ga]"
        duck_music_label = "[mu]"
        if settings.get("duckMusic", True):
            if ffmpeg_has_filter("sidechaincompress"):
                parts.append("[ga]asplit=2[ga1][gasc]")
                parts.append(
                    "[mu][gasc]sidechaincompress=threshold=0.045:ratio=8:attack=12:"
                    "release=300:makeup=1:knee=3:detection=rms:level_sc=1[ducked]"
                )
                game_label = "[ga1]"
                duck_music_label = "[ducked]"
            else:
                warnings.append("La musica non è stata abbassata sul gioco.")
        parts.append(
            "{game}{music}amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]".format(
                game=game_label, music=duck_music_label
            )
        )
        return "[aout]"
    if game_audio:
        parts.append(audio_chain(audio_src, speed, settings["gameVol"], "[aout]", maintain_pitch=hold_pitch))
        return "[aout]"
    if use_clip_mix:
        if out_dur:
            parts.append("[mu]apad,atrim=0:{:.3f}[aout]".format(out_dur))
        else:
            parts.append("[mu]anull[aout]")
        return "[aout]"
    if music_index is not None:
        parts.append(music_chain(music_index, settings, "[aout]", pad_to=out_dur))
        return "[aout]"
    return None


LOUD_TARGET_I = -14.0
LOUD_TARGET_TP = -1.5
LOUD_TARGET_LRA = 11.0
LOUD_WARN = "Il volume non è stato normalizzato."
LIMITER_WARN = "Il limiter di picco non è stato applicato."


def limiter_ceiling_db(settings):
    return num(settings, "limiterCeiling", LOUD_TARGET_TP, -6, -0.5)


def alimiter_filter(ceiling_db):
    limit_lin = 10 ** (float(ceiling_db) / 20.0)
    limit_lin = max(0.0625, min(1.0, limit_lin))
    return "alimiter=limit={:.6f}:attack=1:release=50:level=0".format(limit_lin)


def apply_peak_limiter(ffmpeg, dest, ceiling_db, warnings):
    """Tetto true peak sull'MP4 finale, dopo il loudnorm se c'è."""
    dest = Path(dest)
    if not ffmpeg_has_filter("alimiter"):
        warnings.append(LIMITER_WARN)
        return False
    if not dest.is_file() or not has_audio(str(dest)):
        return False
    tmp = dest.with_name(dest.stem + ".lim" + dest.suffix)
    audio_args = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    if dest.suffix.lower() == ".webm":
        audio_args = ["-c:a", "libopus", "-b:a", "128k"]
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-nostdin",
        "-i",
        str(dest),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "copy",
        "-af",
        alimiter_filter(ceiling_db),
    ]
    cmd.extend(audio_args)
    cmd.append(str(tmp))
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=900,
        )
    except (OSError, subprocess.TimeoutExpired):
        if tmp.is_file():
            tmp.unlink()
        warnings.append(LIMITER_WARN)
        return False
    if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 128:
        if tmp.is_file():
            tmp.unlink()
        warnings.append(LIMITER_WARN)
        return False
    tmp.replace(dest)
    return True


def _loud_number(raw):
    text = str(raw if raw is not None else "").strip()
    if text in ("", "-inf", "inf", "+inf", "nan"):
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def measure_loudnorm(ffmpeg, path):
    """Primo passaggio: misura EBU R128. Il secondo passaggio applica i numeri."""
    audio_filter = "loudnorm=I={i:.1f}:TP={tp:.1f}:LRA={lra:.1f}:print_format=json".format(
        i=LOUD_TARGET_I, tp=LOUD_TARGET_TP, lra=LOUD_TARGET_LRA
    )
    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-nostdin",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            audio_filter,
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=900,
    )
    blob = proc.stderr or ""
    payload = None
    for candidate in re.finditer(r"\{[^{}]+\}", blob, re.S):
        if '"input_i"' in candidate.group(0):
            payload = candidate.group(0)
    if not payload:
        return None
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None
    measured = {
        "I": _loud_number(data.get("input_i")),
        "LRA": _loud_number(data.get("input_lra")),
        "TP": _loud_number(data.get("input_tp")),
        "thresh": _loud_number(data.get("input_thresh")),
        "offset": _loud_number(data.get("target_offset")),
    }
    if any(measured[key] is None for key in ("I", "LRA", "TP", "thresh", "offset")):
        return None
    return measured


def loudnorm_apply_filter(measured):
    return (
        "loudnorm=I={i:.1f}:TP={tp:.1f}:LRA={lra:.1f}:"
        "measured_I={mi:.2f}:measured_LRA={mlra:.2f}:measured_TP={mtp:.2f}:"
        "measured_thresh={th:.2f}:offset={off:.2f}:linear=true,aresample=48000"
    ).format(
        i=LOUD_TARGET_I,
        tp=LOUD_TARGET_TP,
        lra=LOUD_TARGET_LRA,
        mi=measured["I"],
        mlra=measured["LRA"],
        mtp=measured["TP"],
        th=measured["thresh"],
        off=measured["offset"],
    )


def apply_youtube_loudnorm(ffmpeg, dest, warnings, measured=None):
    """Porta il file vicino a −14 LUFS. Se fallisce, il file già scritto resta com'è."""
    dest = Path(dest)
    if not ffmpeg_has_filter("loudnorm"):
        warnings.append(LOUD_WARN)
        return False
    if not dest.is_file() or not has_audio(str(dest)):
        warnings.append(LOUD_WARN)
        return False
    try:
        if measured is None:
            measured = measure_loudnorm(ffmpeg, dest)
    except (OSError, subprocess.TimeoutExpired):
        warnings.append(LOUD_WARN)
        return False
    if not measured:
        warnings.append(LOUD_WARN)
        return False
    tmp = dest.with_name(dest.stem + ".norm" + dest.suffix)
    audio_args = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    if dest.suffix.lower() == ".webm":
        audio_args = ["-c:a", "libopus", "-b:a", "128k"]
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-nostdin",
        "-i",
        str(dest),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "copy",
        "-af",
        loudnorm_apply_filter(measured),
    ]
    cmd.extend(audio_args)
    cmd.append(str(tmp))
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=900,
        )
    except (OSError, subprocess.TimeoutExpired):
        if tmp.is_file():
            tmp.unlink()
        warnings.append(LOUD_WARN)
        return False
    if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 128:
        if tmp.is_file():
            tmp.unlink()
        warnings.append(LOUD_WARN)
        return False
    tmp.replace(dest)
    return True


def write_png(path, width, height, rgba):
    if len(rgba) != width * height * 4:
        raise RuntimeError("Buffer del titolo di dimensione sbagliata.")

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as handle:
        handle.write(png)


def _framework(name):
    return ctypes.CDLL("/System/Library/Frameworks/{0}.framework/{0}".format(name))


def _symbol(libsys, name):
    pointer = libsys.dlsym(ctypes.c_void_p(-2), name.encode("utf-8"))
    if not pointer:
        pointer = libsys.dlsym(ctypes.c_void_p(-2), ("_" + name).encode("utf-8"))
    if not pointer:
        raise RuntimeError("Simbolo mancante: " + name)
    return pointer


def render_shape_png(path, width, height, kind, x_frac, y_frac, w_frac, h_frac, color):
    """Rettangolo o ellisse pieni, senza copiare codice esterno."""
    rgb = clean_hex_color(color, "e6c27a")
    red = int(rgb[0:2], 16)
    green = int(rgb[2:4], 16)
    blue = int(rgb[4:6], 16)
    x0 = max(0, min(width - 1, int(round(x_frac * width))))
    y0 = max(0, min(height - 1, int(round(y_frac * height))))
    box_w = max(4, int(round(w_frac * width)))
    box_h = max(4, int(round(h_frac * height)))
    x1 = min(width, x0 + box_w)
    y1 = min(height, y0 + box_h)
    buf = bytearray(width * height * 4)
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    rx = max(1.0, (x1 - x0) / 2.0)
    ry = max(1.0, (y1 - y0) / 2.0)
    for y in range(y0, y1):
        row = y * width
        for x in range(x0, x1):
            if kind == "ellipse":
                nx = (x - cx) / rx
                ny = (y - cy) / ry
                if nx * nx + ny * ny > 1:
                    continue
            index = (row + x) * 4
            buf[index] = red
            buf[index + 1] = green
            buf[index + 2] = blue
            buf[index + 3] = 170
    write_png(path, width, height, buf)


def render_title_png_coretext(path, text, width, height, x_frac, y_frac, size_frac, color="#ffffff"):
    """Disegna il titolo con CoreText. Solo macOS, se ffmpeg non ha drawtext."""
    cf = _framework("CoreFoundation")
    ct = _framework("CoreText")
    cg = _framework("CoreGraphics")
    libsys = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    libsys.dlsym.restype = ctypes.c_void_p
    libsys.dlsym.argtypes = [ctypes.c_void_p, ctypes.c_char_p]

    void = ctypes.c_void_p
    cf.CFStringCreateWithCString.restype = void
    cf.CFStringCreateWithCString.argtypes = [void, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFAttributedStringCreate.restype = void
    cf.CFAttributedStringCreate.argtypes = [void, void, void]
    cf.CFDictionaryCreate.restype = void
    cf.CFDictionaryCreate.argtypes = [
        void,
        ctypes.POINTER(void),
        ctypes.POINTER(void),
        ctypes.c_ssize_t,
        void,
        void,
    ]
    cf.CFRelease.argtypes = [void]
    ct.CTFontCreateWithName.restype = void
    ct.CTFontCreateWithName.argtypes = [void, ctypes.c_double, void]
    ct.CTLineCreateWithAttributedString.restype = void
    ct.CTLineCreateWithAttributedString.argtypes = [void]
    ct.CTLineDraw.argtypes = [void, void]
    ct.CTLineGetTypographicBounds.restype = ctypes.c_double
    ct.CTLineGetTypographicBounds.argtypes = [
        void,
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_void_p,
    ]
    cg.CGColorSpaceCreateDeviceRGB.restype = void
    cg.CGBitmapContextCreate.restype = void
    cg.CGBitmapContextCreate.argtypes = [
        void,
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_size_t,
        void,
        ctypes.c_uint32,
    ]
    cg.CGColorCreateGenericRGB.restype = void
    cg.CGColorCreateGenericRGB.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    cg.CGContextSetTextPosition.argtypes = [void, ctypes.c_double, ctypes.c_double]
    cg.CGContextFlush.argtypes = [void]
    cg.CGContextRelease.argtypes = [void]
    cg.CGColorSpaceRelease.argtypes = [void]

    def cfstr(value):
        made = cf.CFStringCreateWithCString(None, value.encode("utf-8"), 0x08000100)
        if not made:
            raise RuntimeError("Testo non codificabile.")
        return made

    font_name = cfstr("Arial")
    font = ct.CTFontCreateWithName(font_name, float(max(12, int(round(size_frac * height)))), None)
    cf.CFRelease(font_name)
    if not font:
        font_name = cfstr("Helvetica")
        font = ct.CTFontCreateWithName(font_name, float(max(12, int(round(size_frac * height)))), None)
        cf.CFRelease(font_name)
    if not font:
        raise RuntimeError("Non trovo il font Arial.")

    font_px = max(12, int(round(size_frac * height)))
    x = int(round(x_frac * width))
    y_top = int(round(y_frac * height))
    shadow_px = max(2, int(round(font_px * 0.06)))

    font_key = ctypes.cast(_symbol(libsys, "kCTFontAttributeName"), ctypes.POINTER(void))[0]
    color_key = ctypes.cast(_symbol(libsys, "kCTForegroundColorAttributeName"), ctypes.POINTER(void))[0]
    key_cb = _symbol(libsys, "kCFTypeDictionaryKeyCallBacks")
    val_cb = _symbol(libsys, "kCFTypeDictionaryValueCallBacks")

    buf = ctypes.create_string_buffer(width * height * 4)
    space = cg.CGColorSpaceCreateDeviceRGB()
    info = 1 | (4 << 12)  # premultiplied last + byte order 32 big
    ctx = cg.CGBitmapContextCreate(buf, width, height, 8, width * 4, space, info)
    if not ctx:
        raise RuntimeError("Impossibile disegnare il titolo.")

    def paint(color, dx, baseline):
        keys = (void * 2)(font_key, color_key)
        vals = (void * 2)(font, color)
        dct = cf.CFDictionaryCreate(None, keys, vals, 2, key_cb, val_cb)
        raw_text = cfstr(text)
        astr = cf.CFAttributedStringCreate(None, raw_text, dct)
        line = ct.CTLineCreateWithAttributedString(astr)
        ascent = ctypes.c_double()
        ct.CTLineGetTypographicBounds(line, ctypes.byref(ascent), ctypes.byref(ctypes.c_double()), None)
        cg.CGContextSetTextPosition(ctx, float(x + dx), float(baseline))
        ct.CTLineDraw(line, ctx)
        for item in (line, astr, raw_text, dct):
            cf.CFRelease(item)
        return ascent.value

    ink = clean_hex_color(color, "ffffff")
    white = cg.CGColorCreateGenericRGB(int(ink[0:2], 16) / 255.0, int(ink[2:4], 16) / 255.0, int(ink[4:6], 16) / 255.0, 1)
    black = cg.CGColorCreateGenericRGB(0, 0, 0, 0.78)
    # Misura l'ascent senza lasciare pixel: il tratto vero usa la stessa metrica.
    ascent = paint(white, 1000000, 0) or font_px * 0.8
    baseline = height - y_top - ascent
    paint(black, shadow_px, baseline - shadow_px)
    paint(white, 0, baseline)
    cg.CGContextFlush(ctx)

    raw = bytearray(buf.raw[: width * height * 4])
    straight = bytearray(len(raw))
    for index in range(0, len(raw), 4):
        alpha = raw[index + 3]
        if alpha == 0:
            continue
        if alpha == 255:
            straight[index : index + 4] = raw[index : index + 4]
        else:
            straight[index] = min(255, raw[index] * 255 // alpha)
            straight[index + 1] = min(255, raw[index + 1] * 255 // alpha)
            straight[index + 2] = min(255, raw[index + 2] * 255 // alpha)
            straight[index + 3] = alpha
    cg.CGContextRelease(ctx)
    cg.CGColorSpaceRelease(space)
    cf.CFRelease(font)
    cf.CFRelease(white)
    cf.CFRelease(black)
    write_png(path, width, height, straight)


def _u16(data, off):
    return struct.unpack(">H", data[off : off + 2])[0]


def _i16(data, off):
    return struct.unpack(">h", data[off : off + 2])[0]


def _u32(data, off):
    return struct.unpack(">I", data[off : off + 4])[0]


def _i16s(data, off, count):
    return list(struct.unpack(">" + "h" * count, data[off : off + 2 * count]))


class _TtfFont:
    def __init__(self, path):
        with open(path, "rb") as handle:
            self.data = handle.read()
        if self.data[:4] == b"ttcf":
            raise RuntimeError("Font collection non supportata nel fallback.")
        if self.data[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
            raise RuntimeError("Font non TrueType.")
        num_tables = _u16(self.data, 4)
        self.tables = {}
        for index in range(num_tables):
            entry = 12 + index * 16
            tag = self.data[entry : entry + 4]
            offset = _u32(self.data, entry + 8)
            length = _u32(self.data, entry + 12)
            self.tables[tag] = (offset, length)
        head = self.tables[b"head"][0]
        self.units = _u16(self.data, head + 18) or 1000
        self.loca_long = _i16(self.data, head + 50) == 1
        maxp = self.tables[b"maxp"][0]
        self.num_glyphs = _u16(self.data, maxp + 4)
        hhea = self.tables[b"hhea"][0]
        self.ascent = _i16(self.data, hhea + 4)
        self.descent = _i16(self.data, hhea + 6)
        self.num_hmetrics = _u16(self.data, hhea + 34)
        self.cmap = self._load_cmap()
        self._glyph_cache = {}

    def _table(self, tag):
        offset, length = self.tables[tag]
        return self.data[offset : offset + length]

    def _load_cmap(self):
        cmap = self._table(b"cmap")
        count = _u16(cmap, 2)
        chosen = None
        for index in range(count):
            rec = 4 + index * 8
            plat = _u16(cmap, rec)
            enc = _u16(cmap, rec + 2)
            offset = _u32(cmap, rec + 4)
            fmt = _u16(cmap, offset)
            score = 0
            if fmt == 12 and plat in (0, 3):
                score = 3
            elif fmt == 4 and plat in (0, 3) and enc in (0, 1, 10):
                score = 2
            elif fmt == 4:
                score = 1
            if score and (chosen is None or score > chosen[0]):
                chosen = (score, fmt, offset)
        mapping = {}
        if not chosen:
            return mapping
        _score, fmt, offset = chosen
        if fmt == 4:
            seg_count = _u16(cmap, offset + 6) // 2
            ends = offset + 14
            starts = ends + 2 + seg_count * 2
            deltas = starts + seg_count * 2
            range_offsets = deltas + seg_count * 2
            for seg in range(seg_count):
                end = _u16(cmap, ends + seg * 2)
                start = _u16(cmap, starts + seg * 2)
                delta = _i16(cmap, deltas + seg * 2)
                range_off = _u16(cmap, range_offsets + seg * 2)
                for cp in range(start, end + 1):
                    if cp == 0xFFFF:
                        continue
                    if range_off == 0:
                        glyph = (cp + delta) & 0xFFFF
                    else:
                        glyph_off = range_offsets + seg * 2 + range_off + (cp - start) * 2
                        glyph = _u16(cmap, glyph_off)
                        if glyph:
                            glyph = (glyph + delta) & 0xFFFF
                    mapping[cp] = glyph
        elif fmt == 12:
            n_groups = _u32(cmap, offset + 12)
            for group in range(n_groups):
                rec = offset + 16 + group * 12
                start = _u32(cmap, rec)
                end = _u32(cmap, rec + 4)
                glyph = _u32(cmap, rec + 8)
                for cp in range(start, end + 1):
                    mapping[cp] = glyph + (cp - start)
        return mapping

    def glyph_id(self, char):
        return self.cmap.get(ord(char), 0)

    def advance(self, glyph):
        hmtx = self._table(b"hmtx")
        if glyph < self.num_hmetrics:
            return _u16(hmtx, glyph * 4)
        last = (self.num_hmetrics - 1) * 4
        return _u16(hmtx, last)

    def _loca(self, glyph):
        loca = self._table(b"loca")
        if self.loca_long:
            start = _u32(loca, glyph * 4)
            end = _u32(loca, glyph * 4 + 4)
        else:
            start = _u16(loca, glyph * 2) * 2
            end = _u16(loca, glyph * 2 + 2) * 2
        return start, end

    def glyph_contours(self, glyph, depth=0):
        if glyph in self._glyph_cache:
            return self._glyph_cache[glyph]
        if depth > 8 or glyph >= self.num_glyphs:
            return []
        start, end = self._loca(glyph)
        glyf = self._table(b"glyf")
        if end <= start:
            self._glyph_cache[glyph] = []
            return []
        data = glyf[start:end]
        contours_n = _i16(data, 0)
        contours = []
        if contours_n >= 0:
            end_pts = [_u16(data, 10 + i * 2) for i in range(contours_n)]
            instr_len = _u16(data, 10 + contours_n * 2)
            cursor = 12 + contours_n * 2 + instr_len
            points_n = (end_pts[-1] + 1) if end_pts else 0
            flags = []
            while len(flags) < points_n and cursor < len(data):
                flag = data[cursor]
                cursor += 1
                flags.append(flag)
                if flag & 8:
                    repeat = data[cursor]
                    cursor += 1
                    flags.extend([flag] * repeat)
            flags = flags[:points_n]
            xs = []
            x = 0
            for flag in flags:
                if flag & 2:
                    dx = data[cursor]
                    cursor += 1
                    x += dx if flag & 16 else -dx
                elif not (flag & 16):
                    x += _i16(data, cursor)
                    cursor += 2
                xs.append(x)
            ys = []
            y = 0
            for flag in flags:
                if flag & 4:
                    dy = data[cursor]
                    cursor += 1
                    y += dy if flag & 32 else -dy
                elif not (flag & 32):
                    y += _i16(data, cursor)
                    cursor += 2
                ys.append(y)
            begin = 0
            for end_pt in end_pts:
                pts = []
                for i in range(begin, end_pt + 1):
                    pts.append((xs[i], ys[i], bool(flags[i] & 1)))
                contours.append(pts)
                begin = end_pt + 1
        else:
            cursor = 10
            while True:
                flags = _u16(data, cursor)
                glyph_index = _u16(data, cursor + 2)
                cursor += 4
                if flags & 1:
                    arg1 = _i16(data, cursor)
                    arg2 = _i16(data, cursor + 2)
                    cursor += 4
                else:
                    arg1 = struct.unpack("b", data[cursor : cursor + 1])[0]
                    arg2 = struct.unpack("b", data[cursor + 1 : cursor + 2])[0]
                    cursor += 2
                dx = arg1 if flags & 2 else 0
                dy = arg2 if flags & 2 else 0
                scale_x = scale_y = 1.0
                scale01 = scale10 = 0.0
                if flags & 8:
                    scale_x = scale_y = _i16(data, cursor) / 16384.0
                    cursor += 2
                elif flags & 64:
                    scale_x = _i16(data, cursor) / 16384.0
                    scale_y = _i16(data, cursor + 2) / 16384.0
                    cursor += 4
                elif flags & 128:
                    scale_x = _i16(data, cursor) / 16384.0
                    scale01 = _i16(data, cursor + 2) / 16384.0
                    scale10 = _i16(data, cursor + 4) / 16384.0
                    scale_y = _i16(data, cursor + 6) / 16384.0
                    cursor += 8
                child = self.glyph_contours(glyph_index, depth + 1)
                for contour in child:
                    moved = []
                    for px, py, on in contour:
                        nx = px * scale_x + py * scale10 + dx
                        ny = px * scale01 + py * scale_y + dy
                        moved.append((nx, ny, on))
                    contours.append(moved)
                if not (flags & 32):
                    break
        self._glyph_cache[glyph] = contours
        return contours


def _flatten_contour(points, scale, origin_x, origin_y):
    if not points:
        return []
    closed = list(points)
    if closed[0][:2] != closed[-1][:2]:
        closed.append(closed[0])
    out = []
    i = 0
    n = len(closed)
    while i < n:
        x, y, on = closed[i]
        sx = origin_x + x * scale
        sy = origin_y - y * scale
        if on:
            out.append((sx, sy))
            i += 1
            continue
        prev = out[-1] if out else (origin_x + closed[i - 1][0] * scale, origin_y - closed[i - 1][1] * scale)
        nxt = closed[(i + 1) % n]
        if nxt[2]:
            nx = origin_x + nxt[0] * scale
            ny = origin_y - nxt[1] * scale
            i += 1
        else:
            nx = origin_x + ((x + nxt[0]) / 2.0) * scale
            ny = origin_y - ((y + nxt[1]) / 2.0) * scale
        for step in range(1, 7):
            t = step / 6.0
            mt = 1 - t
            bx = mt * mt * prev[0] + 2 * mt * t * sx + t * t * nx
            by = mt * mt * prev[1] + 2 * mt * t * sy + t * t * ny
            out.append((bx, by))
        if nxt[2]:
            continue
        i += 1
    return out


def _fill_contours(buf, width, height, contours, rgba):
    if not contours:
        return
    ys = [p[1] for contour in contours for p in contour]
    if not ys:
        return
    y0 = max(0, int(min(ys)))
    y1 = min(height - 1, int(max(ys)) + 1)
    red, green, blue, alpha = rgba
    for y in range(y0, y1 + 1):
        scan = y + 0.5
        xs = []
        for contour in contours:
            for i in range(len(contour)):
                x1, y1p = contour[i]
                x2, y2p = contour[(i + 1) % len(contour)]
                if y1p == y2p:
                    continue
                if (y1p <= scan < y2p) or (y2p <= scan < y1p):
                    t = (scan - y1p) / (y2p - y1p)
                    xs.append(x1 + t * (x2 - x1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            xa = max(0, int(xs[i]))
            xb = min(width - 1, int(xs[i + 1]) + 1)
            for x in range(xa, xb + 1):
                index = (y * width + x) * 4
                buf[index] = red
                buf[index + 1] = green
                buf[index + 2] = blue
                buf[index + 3] = alpha


def render_title_png_ttf(path, text, width, height, x_frac, y_frac, size_frac, color="#ffffff"):
    font_path = find_font()
    if not font_path or not font_path.lower().endswith(".ttf"):
        return False
    font = _TtfFont(font_path)
    font_px = max(12, int(round(size_frac * height)))
    scale = font_px / float(font.units)
    x = int(round(x_frac * width))
    y_top = int(round(y_frac * height))
    shadow_px = max(2, int(round(font_px * 0.06)))
    baseline = y_top + int(round(font.ascent * scale))
    ink = clean_hex_color(color, "ffffff")
    white = (int(ink[0:2], 16), int(ink[2:4], 16), int(ink[4:6], 16), 255)
    black = (0, 0, 0, 200)
    buf = bytearray(width * height * 4)

    def paint(dx, dy, rgba):
        cursor = x + dx
        for char in text:
            glyph = font.glyph_id(char)
            contours = []
            for contour in font.glyph_contours(glyph):
                flat = _flatten_contour(contour, scale, cursor, baseline + dy)
                if flat:
                    contours.append(flat)
            _fill_contours(buf, width, height, contours, rgba)
            cursor += font.advance(glyph) * scale

    paint(shadow_px, shadow_px, black)
    paint(0, 0, white)
    write_png(path, width, height, buf)
    return True


def render_title_png_gdi(path, text, width, height, x_frac, y_frac, size_frac, color="#ffffff"):
    if sys.platform != "win32":
        return False
    gdi32 = ctypes.WinDLL("gdi32")
    user32 = ctypes.WinDLL("user32")
    font_px = max(12, int(round(size_frac * height)))
    x = int(round(x_frac * width))
    y_top = int(round(y_frac * height))
    shadow_px = max(2, int(round(font_px * 0.06)))
    hdc = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmi = ctypes.create_string_buffer(40 + width * height * 4)
    # BITMAPINFOHEADER
    struct.pack_into("<IiiHHIIiiII", bmi, 0, 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    dib = gdi32.CreateDIBSection(mem, bmi, 0, ctypes.byref(bits), None, 0)
    if not dib or not bits:
        user32.ReleaseDC(None, hdc)
        return False
    gdi32.SelectObject(mem, dib)
    gdi32.PatBlt(mem, 0, 0, width, height, 0x00000042)
    lf_height = -font_px
    hfont = gdi32.CreateFontW(lf_height, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, "Segoe UI")
    if not hfont:
        hfont = gdi32.CreateFontW(lf_height, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, "Arial")
    gdi32.SelectObject(mem, hfont)
    gdi32.SetBkMode(mem, 1)
    gdi32.SetTextColor(mem, 0x00000000)
    gdi32.TextOutW(mem, x + shadow_px, y_top + shadow_px, text, len(text))
    ink = clean_hex_color(color, "ffffff")
    colorref = int(ink[4:6] + ink[2:4] + ink[0:2], 16)
    gdi32.SetTextColor(mem, colorref)
    gdi32.TextOutW(mem, x, y_top, text, len(text))
    raw = ctypes.string_at(bits, width * height * 4)
    buf = bytearray(width * height * 4)
    for i in range(0, len(raw), 4):
        blue, green, red, _alpha = raw[i : i + 4]
        if red or green or blue:
            buf[i] = red
            buf[i + 1] = green
            buf[i + 2] = blue
            buf[i + 3] = 255
    gdi32.DeleteObject(hfont)
    gdi32.DeleteObject(dib)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, hdc)
    write_png(path, width, height, buf)
    return True


# 5x7 glyphs for a last-resort title if no usable outline font is found.
_BITMAP_FONT = {
    " ": ["00000"] * 7,
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["01110", "10000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    "J": ["00111", "00010", "00010", "00010", "00010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "10101", "01010"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
}


def render_title_png_bitmap(path, text, width, height, x_frac, y_frac, size_frac, color="#ffffff"):
    font_px = max(12, int(round(size_frac * height)))
    scale = max(1, font_px // 7)
    x = int(round(x_frac * width))
    y = int(round(y_frac * height))
    shadow = max(1, scale // 2)
    ink = clean_hex_color(color, "ffffff")
    white = (int(ink[0:2], 16), int(ink[2:4], 16), int(ink[4:6], 16), 255)
    buf = bytearray(width * height * 4)

    def stamp(px, py, rgba):
        red, green, blue, alpha = rgba
        cursor = px
        for char in text.upper():
            glyph = _BITMAP_FONT.get(char) or _BITMAP_FONT.get("?") or ["11111", "10001", "00010", "00100", "00100", "00000", "00100"]
            for row, bits in enumerate(glyph):
                for col, bit in enumerate(bits):
                    if bit != "1":
                        continue
                    for oy in range(scale):
                        for ox in range(scale):
                            xx = cursor + col * scale + ox
                            yy = py + row * scale + oy
                            if 0 <= xx < width and 0 <= yy < height:
                                index = (yy * width + xx) * 4
                                buf[index] = red
                                buf[index + 1] = green
                                buf[index + 2] = blue
                                buf[index + 3] = alpha
            cursor += 6 * scale

    stamp(x + shadow, y + shadow, (0, 0, 0, 200))
    stamp(x, y, white)
    write_png(path, width, height, buf)


def render_title_png(path, text, width, height, x_frac, y_frac, size_frac, color="#ffffff"):
    """Disegna il titolo. Su Mac usa CoreText; altrove un font di sistema o il fallback."""
    if sys.platform == "darwin":
        try:
            render_title_png_coretext(path, text, width, height, x_frac, y_frac, size_frac, color)
            return
        except Exception:
            pass
    try:
        if render_title_png_ttf(path, text, width, height, x_frac, y_frac, size_frac, color):
            return
    except Exception:
        pass
    try:
        if render_title_png_gdi(path, text, width, height, x_frac, y_frac, size_frac, color):
            return
    except Exception:
        pass
    render_title_png_bitmap(path, text, width, height, x_frac, y_frac, size_frac, color)


def field_item(form, name):
    if name not in form:
        return None
    item = form[name]
    if isinstance(item, list):
        return item[0]
    return item


def save_upload(field, dest_dir, stem):
    if field is None or not getattr(field, "filename", None):
        return None
    ext = os.path.splitext(os.path.basename(field.filename))[1].lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext or ""):
        ext = ""
    dest = os.path.join(dest_dir, stem + ext)
    with open(dest, "wb") as handle:
        shutil.copyfileobj(field.file, handle)
    return dest


def encode_one(
    ffmpeg,
    video_path,
    logo_path,
    music_path,
    settings,
    width,
    height,
    dest,
    out_dur,
    game_audio,
    text_mode,
    text_png,
    textfile,
    warnings,
    on_progress,
    segments=None,
    video_paths=None,
    caption_specs=None,
):
    sources = video_paths or [video_path]
    if not segments:
        segments = [(settings["trimStart"], settings["trimEnd"], 0)]
    cmd = [ffmpeg, "-hide_banner", "-y", "-nostdin"]
    for start, end, source in (clip_parts(segment) for segment in segments):
        path = sources[source] if 0 <= source < len(sources) and sources[source] else sources[0]
        if start and start > 0:
            cmd += ["-ss", "{:.3f}".format(start)]
        if end is not None:
            cmd += ["-to", "{:.3f}".format(end)]
        cmd += ["-i", path]
    count = len(segments)
    next_index = count
    logo_index = None
    if logo_path:
        logo_index = next_index
        cmd += ["-loop", "1", "-framerate", "30", "-i", logo_path]
        next_index += 1
    text_index = None
    if text_png:
        text_index = next_index
        cmd += ["-loop", "1", "-framerate", "30", "-i", text_png]
        next_index += 1
    caption_layers = []
    for spec in caption_specs or []:
        cmd += ["-loop", "1", "-framerate", "30", "-i", spec["path"]]
        caption_layers.append((next_index, spec["start"], spec["end"]))
        next_index += 1
    music_index = None
    music_inputs = {}
    music_clips = settings.get("musicClips") or []
    if music_clips:
        seen = []
        for clip in music_clips:
            import_id = clip.get("musicImportId") or ""
            if not import_id or import_id in seen:
                continue
            path = resolve_music_import(import_id)
            if not path:
                warnings.append("Clip musica non trovata ({0}).".format(import_id[:8]))
                continue
            seen.append(import_id)
            music_inputs[import_id] = next_index
            cmd += ["-i", path]
            next_index += 1
    elif music_path:
        music_index = next_index
        cmd += ["-i", music_path]
        next_index += 1

    if count > 1:
        durations = []
        for start, end, _source in (clip_parts(segment) for segment in segments):
            if end is None:
                durations = None
                break
            durations.append(max(0.0, end - start))
        head, video_src, linked_audio = concat_head(
            count,
            game_audio,
            durations,
            settings.get("crossfade") or 0,
            segment_effects_list(segments),
        )
    else:
        head, video_src, linked_audio = "", "[0:v]", "[0:a]"
    graph, audio_out = build_graph(
        settings,
        width,
        height,
        logo_index,
        text_mode,
        text_index,
        music_index,
        game_audio,
        out_dur,
        warnings,
        video_src,
        linked_audio or "[0:a]",
        caption_layers,
        music_inputs=music_inputs,
    )
    if head:
        graph = head + ";" + graph
    if text_mode == "drawtext" and textfile:
        graph = graph.replace("{TEXTFILE}", escape_filter(textfile))

    cmd += ["-filter_complex", graph, "-map", "[vout]"]
    container = settings.get("container") or "mp4"
    crf = QUALITY_CRF.get(settings.get("quality") or "high", "20")
    if audio_out:
        if container == "webm":
            cmd += ["-map", audio_out, "-c:a", "libopus", "-b:a", "128k"]
        else:
            cmd += ["-map", audio_out, "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    if out_dur:
        cmd += ["-t", "{:.3f}".format(out_dur + 0.05)]
    if container == "webm":
        cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", crf, "-deadline", "realtime", "-cpu-used", "6", "-row-mt", "1"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", crf, "-pix_fmt", "yuv420p"]
    cmd += [
        "-movflags",
        "+faststart",
        "-shortest",
        "-progress",
        "pipe:1",
        "-nostats",
        str(dest),
    ]

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        bufsize=1,
    )
    err_box = []

    def read_err():
        err_box.append(proc.stderr.read() if proc.stderr else "")

    err_thread = threading.Thread(target=read_err, daemon=True)
    err_thread.start()
    for line in proc.stdout or []:
        line = line.strip()
        fraction = 0.0
        if line.startswith("out_time=") and "N/A" not in line and out_dur:
            stamp = line.split("=", 1)[1]
            try:
                hh, mm, ss = stamp.split(":")
                seconds = int(hh) * 3600 + int(mm) * 60 + float(ss)
                fraction = max(0.0, min(1.0, seconds / out_dur))
            except ValueError:
                fraction = 0.0
        if on_progress:
            on_progress(fraction)
    code = proc.wait()
    err_thread.join(timeout=5)
    err_text = err_box[0] if err_box else ""
    if code != 0 or not dest.is_file() or dest.stat().st_size < 128:
        if dest.is_file():
            dest.unlink()
        tail = "\n".join(err_text.strip().splitlines()[-12:])
        raise RuntimeError("ffmpeg non è riuscito a esportare.\n" + tail)


def run_export(job_id, video_paths, logo_path, music_path, settings, workdir):
    job = JOBS[job_id]
    warnings = []
    if isinstance(video_paths, str):
        video_paths = [video_paths]
    try:
        ffmpeg = find_ffmpeg()
        EXPORTS.mkdir(parents=True, exist_ok=True)
        video_path = video_paths[0]
        if music_path and not os.path.isfile(music_path):
            music_path = None
            warnings.append("Musica predefinita non trovata, salto la musica.")
        if logo_path and not os.path.isfile(logo_path):
            logo_path = None
            warnings.append("Logo non trovato, salto il logo.")

        clip_len = settings["clipSeconds"]
        if settings.get("clips"):
            bounded = []
            for clip in settings["clips"]:
                start, end, source = clip_parts(clip)
                if source >= len(video_paths) or not video_paths[source]:
                    raise RuntimeError("Manca l'angolo {0}.".format(source + 1))
                full = probe_duration(video_paths[source])
                if full is not None:
                    if start >= full - 0.01:
                        continue
                    end = min(end, full)
                if end - start >= 0.05:
                    piece = clip_piece_dict(start, end, source)
                    if isinstance(clip, dict) and clip.get("effects"):
                        piece["effects"] = clip["effects"]
                    bounded.append(piece)
            if not bounded:
                raise RuntimeError("La timeline è vuota.")
            groups = slice_sequence(bounded, clip_len, settings["speed"])
        elif clip_len is None:
            groups = [[(settings["trimStart"], settings["trimEnd"], 0)]]
        else:
            full = probe_duration(video_path)
            if full is None:
                raise RuntimeError("Non riesco a leggere la durata del video.")
            range_start = settings["trimStart"]
            range_end = full if settings["trimEnd"] is None else settings["trimEnd"]
            if range_start >= full:
                raise RuntimeError("L'inizio del ritaglio è oltre la fine del video.")
            range_end = min(range_end, full)
            groups = [[pair] for pair in plan_segments(range_start, range_end, clip_len)]
        variants = social_variants(settings)
        if settings.get("container") == "webm" and not ffmpeg_has_encoder("libvpx-vp9"):
            warnings.append("WebM non è disponibile in questo ffmpeg: esporto MP4.")
            settings = dict(settings)
            settings["container"] = "mp4"
        if not settings.get("includeAudio", True):
            music_path = None
        total = len(groups)
        encodes = total * len(variants)

        text = "" if settings.get("texts") else settings["text"]
        textfile = None
        drawtext = bool(text) and ffmpeg_has_filter("drawtext")
        if text and drawtext:
            textfile = os.path.join(workdir, "titolo.txt")
            with open(textfile, "w", encoding="utf-8") as handle:
                handle.write(text)
        text_png_cache = {}

        def text_for(width, height):
            if not text:
                return None, None
            if drawtext:
                return "drawtext", None
            key = (width, height, settings.get("textColor"))
            if key not in text_png_cache:
                path = os.path.join(workdir, "titolo-{0}x{1}.png".format(width, height))
                render_title_png(
                    path,
                    text,
                    width,
                    height,
                    settings["textX"],
                    settings["textY"],
                    settings["textSize"],
                    "#" + (settings.get("textColor") or "ffffff"),
                )
                text_png_cache[key] = path
            return "png", text_png_cache[key]

        caption_cache = {}

        def caption_file(text, width, height):
            key = (text, width, height)
            if key not in caption_cache:
                path = os.path.join(workdir, "cap-{0}.png".format(len(caption_cache)))
                render_title_png(path, text, width, height, 0.08, 0.78, 0.045)
                caption_cache[key] = path
            return caption_cache[key]

        overlay_cache = {}

        def overlay_file(kind, item, width, height):
            key = (kind, json.dumps(item, sort_keys=True), width, height)
            if key not in overlay_cache:
                path = os.path.join(workdir, "ov-{0}.png".format(len(overlay_cache)))
                if kind == "text":
                    render_title_png(
                        path, item["text"], width, height, item["x"], item["y"], item["size"], "#" + item["color"]
                    )
                else:
                    render_shape_png(
                        path, width, height, item["kind"], item["x"], item["y"], item["w"], item["h"], item["color"]
                    )
                overlay_cache[key] = path
            return overlay_cache[key]

        outputs = []
        completed = 0
        window_cursor = 0.0
        any_audio = False
        for index, pieces in enumerate(groups, 1):
            clip_settings = dict(settings)
            p0_start, p0_end, _p0_src = clip_parts(pieces[0])
            clip_settings["trimStart"] = p0_start
            clip_settings["trimEnd"] = p0_end
            if len(pieces) == 1 and p0_end is None:
                out_dur = output_duration(video_path, clip_settings)
            else:
                out_dur = pieces_output_duration(pieces, settings["speed"], video_path)
            shrink = transition_shrink(pieces, settings.get("crossfade") or 0)
            if out_dur and shrink:
                out_dur = max(0.2, out_dur - shrink / (settings["speed"] or 1))
            used_sources = {clip_parts(piece)[2] for piece in pieces}
            game_audio = settings.get("includeAudio", True) and all(
                has_audio(video_paths[source])
                for source in used_sources
                if source < len(video_paths) and video_paths[source]
            )
            any_audio = any_audio or game_audio or bool(settings.get("musicClips"))
            window_end = window_cursor + (out_dur or 0)
            for variant, width, height in variants:
                tag = format_file_tag(variant)
                if clip_len is None:
                    stem = settings["outputName"][:-4] if settings["outputName"].lower().endswith(".mp4") else settings["outputName"]
                    name = "{0}-{1}.mp4".format(stem, tag)
                else:
                    name = clip_output_name(settings["outputName"], index, total, tag)
                if settings.get("container") == "webm" and name.endswith(".mp4"):
                    name = name[:-4] + ".webm"
                dest = EXPORTS / name
                text_mode, text_png = text_for(width, height)
                caption_specs = []
                speed = settings["speed"] or 1
                for cue in settings.get("captions") or []:
                    cue_start = cue["start"] / speed
                    cue_end = cue["end"] / speed
                    lo = max(cue_start, window_cursor)
                    hi = min(cue_end, window_end)
                    if hi - lo < 0.05 or len(caption_specs) >= 80:
                        continue
                    caption_specs.append(
                        {
                            "path": caption_file(cue["text"], width, height),
                            "start": lo - window_cursor,
                            "end": hi - window_cursor,
                        }
                    )
                for kind, items in (("text", settings.get("texts") or []), ("shape", settings.get("shapes") or [])):
                    for item in items:
                        lo = max(item["start"] / speed, window_cursor)
                        hi = min(item["end"] / speed, window_end)
                        if hi - lo < 0.05 or len(caption_specs) >= 80:
                            continue
                        caption_specs.append(
                            {
                                "path": overlay_file(kind, item, width, height),
                                "start": lo - window_cursor,
                                "end": hi - window_cursor,
                            }
                        )
                if clip_len is None:
                    job["message"] = "Elaborazione in corso."
                else:
                    job["message"] = "Clip {0} di {1}".format(index, total)
                job["output"] = str(EXPORTS.resolve())

                def on_progress(fraction, clip_index=index, already=completed):
                    fraction = max(0.0, min(1.0, fraction))
                    overall = (already + fraction) / max(1, encodes)
                    job["percent"] = max(0, min(99, int(overall * 100)))
                    if clip_len is None:
                        job["message"] = "Elaborazione in corso."
                    else:
                        job["message"] = "Clip {0} di {1}".format(clip_index, total)

                export_settings = dict(clip_settings)
                _spd = settings["speed"] or 1
                export_settings["musicWindowStart"] = window_cursor * _spd
                export_settings["musicWindowEnd"] = window_end * _spd
                if logo_path:
                    lx, ly = logo_xy_for_output(export_settings, width, height, logo_path)
                    export_settings["logoX"] = lx
                    export_settings["logoY"] = ly
                try:
                    encode_one(
                        ffmpeg,
                        video_path,
                        logo_path,
                        music_path,
                        export_settings,
                        width,
                        height,
                        dest,
                        out_dur,
                        game_audio,
                        text_mode,
                        text_png,
                        textfile,
                        warnings,
                        on_progress,
                        pieces,
                        video_paths,
                        caption_specs,
                    )
                except RuntimeError as exc:
                    if clip_len is None:
                        raise
                    raise RuntimeError(
                        "Clip {0} di {1} ({2}): {3}".format(index, total, name, exc)
                    )
                export_has_audio = settings.get("includeAudio", True) is not False and (
                    game_audio or music_path or settings.get("musicClips")
                )
                if settings.get("youtubeLoud", True) and export_has_audio:
                    job["message"] = "Normalizzo il volume."
                    try:
                        apply_youtube_loudnorm(ffmpeg, dest, warnings)
                    except Exception:
                        warnings.append(LOUD_WARN)
                if export_has_audio and settings.get("limiterOn", True):
                    job["message"] = "Applico il limiter."
                    try:
                        apply_peak_limiter(ffmpeg, dest, limiter_ceiling_db(settings), warnings)
                    except Exception:
                        warnings.append(LIMITER_WARN)
                outputs.append(str(dest))
                completed += 1
            window_cursor = window_end

        if settings.get("includeAudio", True) and not any_audio and not music_path and not settings.get("musicClips"):
            warnings.append("Il video non ha audio e non c'è musica: l'MP4 resta senza sonoro.")
        stem = clean_name(settings["outputName"])[:-4]
        if settings.get("captions"):
            srt_path = EXPORTS / (stem + ".srt")
            write_srt(srt_path, settings["captions"], settings["speed"])
            outputs.append(str(srt_path))
        if settings.get("markers"):
            marker_path = EXPORTS / (stem + "-segni.txt")
            write_markers(marker_path, settings["markers"], settings["speed"])
            outputs.append(str(marker_path))

        message = "Video pronti"
        if warnings:
            message += " " + " ".join(dict.fromkeys(warnings))
        job["state"] = "done"
        job["percent"] = 100
        job["message"] = message
        job["output"] = str(EXPORTS.resolve())
        job["outputs"] = outputs
    except Exception as exc:
        job["state"] = "error"
        job["error"] = str(exc)
        job["message"] = "Errore"
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def ffmpeg_has_encoder(name):
    try:
        proc = subprocess.run(
            [find_ffmpeg(), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return name in (proc.stdout or "")


def detect_scenes(path, threshold=0.35):
    """Passaggio ffmpeg: tiene solo i fotogrammi in cui la scena cambia."""
    ffmpeg = find_ffmpeg()
    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-i",
            path,
            "-vf",
            "select='gt(scene,{0:.2f})',metadata=print".format(threshold),
            "-an",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=240,
    )
    if proc.returncode not in (0, 255) and not (proc.stderr or ""):
        raise RuntimeError("Non riesco a leggere i cambi scena.")
    times = []
    for line in (proc.stderr or "").splitlines():
        match = re.search(r"pts_time:([0-9]+(?:\.[0-9]+)?)", line)
        if not match:
            continue
        stamp = float(match.group(1))
        if stamp < 0.15:
            continue
        if times and stamp - times[-1] < 0.35:
            continue
        times.append(round(stamp, 3))
        if len(times) >= 60:
            break
    return times


BEAT_MISSING = "Per i segni sul ritmo serve librosa. Nel Terminale: python3 -m pip install librosa"


def detect_beats(path):
    """Beat con librosa.beat.beat_track. Senza librosa il resto dell'app resta su."""
    try:
        import librosa
    except ImportError:
        raise RuntimeError(BEAT_MISSING)
    TMP.mkdir(parents=True, exist_ok=True)
    wav_dir = TMP / ("beatwav-" + uuid.uuid4().hex[:8])
    wav_dir.mkdir(parents=True, exist_ok=True)
    wav = str(wav_dir / "audio.wav")
    try:
        proc = subprocess.run(
            [
                find_ffmpeg(),
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "22050",
                "-t",
                "600",
                wav,
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=180,
        )
        if proc.returncode != 0 or not os.path.isfile(wav) or os.path.getsize(wav) < 128:
            raise RuntimeError("Non riesco a leggere l'audio per il ritmo.")
        try:
            samples, rate = librosa.load(wav, sr=22050, mono=True)
        except Exception:
            raise RuntimeError("Non riesco a leggere l'audio per il ritmo.")
    finally:
        shutil.rmtree(wav_dir, ignore_errors=True)
    if samples is None or len(samples) < int(rate // 2):
        raise RuntimeError("L'audio è troppo corto per trovare il ritmo.")
    try:
        _tempo, frames = librosa.beat.beat_track(y=samples, sr=rate)
        stamps = librosa.frames_to_time(frames, sr=rate)
    except Exception:
        raise RuntimeError("Non riesco a trovare il ritmo.")
    times = []
    previous = -1.0
    for stamp in stamps:
        value = float(stamp)
        if value < 0.05 or value - previous < 0.12:
            continue
        times.append(round(value, 3))
        previous = value
        if len(times) >= 480:
            break
    full = probe_duration(path)
    return times, bool(full and full > 600.5)


SILENCE_MIN = 0.4
SILENCE_PAD = 0.15
SILENCE_NOISE = "-30dB"
HOMEBREW_FFMPEG = "/opt/homebrew/bin/ffmpeg"
SILENCE_FAIL = "Non riesco a misurare i tratti muti. Non ho cambiato la timeline."
SILENCE_ALL = "Il montaggio risulta tutto muto. Non ho cambiato la timeline."
SILENCE_NONE = "Non ho trovato tratti muti da togliere. La timeline è rimasta com'era."


def silence_ffmpeg():
    return find_ffmpeg()


def parse_silence_log(log, duration):
    """Legge silence_start e silence_end di ffmpeg. I tratti sotto 0,4 s restano fuori."""
    spans = []
    pending = None
    for line in (log or "").splitlines():
        start_match = re.search(r"silence_start:\s*(-?[0-9]+(?:\.[0-9]+)?)", line)
        if start_match:
            pending = max(0.0, float(start_match.group(1)))
            continue
        end_match = re.search(r"silence_end:\s*(-?[0-9]+(?:\.[0-9]+)?)", line)
        if end_match is None or pending is None:
            continue
        stop = min(duration, max(0.0, float(end_match.group(1))))
        if stop - pending >= SILENCE_MIN - 0.001:
            spans.append((pending, stop))
        pending = None
    if pending is not None and duration - pending >= SILENCE_MIN - 0.001:
        spans.append((pending, duration))
    return spans


def audible_spans(duration, silences):
    spans = []
    cursor = 0.0
    for start, end in silences:
        if start - cursor >= 0.05:
            spans.append((cursor, start))
        cursor = max(cursor, end)
    if duration - cursor >= 0.05:
        spans.append((cursor, duration))
    return spans


def expand_spans(spans, duration, pad):
    merged = []
    for start, end in spans:
        start = max(0.0, start - pad)
        end = min(duration, end + pad)
        if end - start < 0.05:
            continue
        if merged and start <= merged[-1][1] + 0.02:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def ripple_silent_clips(clips, keeps):
    ranges = []
    cursor = 0.0
    for clip in clips:
        start, end, source = clip_parts(clip)
        if end is None or end <= start:
            raise RuntimeError(SILENCE_FAIL)
        ranges.append((cursor, cursor + (end - start), start, source))
        cursor += end - start
    pieces = []
    for lo, hi in keeps:
        for c0, c1, src_in, source in ranges:
            left = max(lo, c0)
            right = min(hi, c1)
            if right - left < 0.05:
                continue
            pieces.append(
                (
                    round(src_in + (left - c0), 3),
                    round(src_in + (right - c0), 3),
                    source,
                )
            )
    return pieces, cursor


def plan_silence_jumpcut(duration, silences, clips):
    silences = [(start, end) for start, end in silences if end - start >= SILENCE_MIN - 0.001]
    sound = audible_spans(duration, silences)
    sound_total = sum(end - start for start, end in sound)
    if sound_total < 0.2:
        raise RuntimeError(SILENCE_ALL)
    keeps = expand_spans(sound, duration, SILENCE_PAD)
    pieces, original = ripple_silent_clips(clips, keeps)
    kept = sum(end - start for start, end, _source in pieces)
    if not pieces or kept < 0.2:
        raise RuntimeError(SILENCE_ALL)
    if original - kept < 0.05:
        raise RuntimeError(SILENCE_NONE)
    return pieces, keeps, round(original - kept, 3)


def detect_silence_regions(path):
    ffmpeg = silence_ffmpeg()
    try:
        proc = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-nostdin",
                "-i",
                str(path),
                "-af",
                "silencedetect=noise={0}:d={1:.2f}".format(SILENCE_NOISE, SILENCE_MIN),
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=180,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError(SILENCE_FAIL)
    log = (proc.stderr or "") + "\n" + (proc.stdout or "")
    if proc.returncode not in (0, 255) and "silence_" not in log:
        raise RuntimeError(SILENCE_FAIL)
    duration = probe_duration(path)
    if not duration or duration < 0.2:
        raise RuntimeError("Questo montaggio non ha abbastanza audio. Non ho cambiato la timeline.")
    return parse_silence_log(log, duration), duration


def jumpcut_silence(paths, clips, workdir):
    """Toglie i tratti muti dell'audio di gioco della sequenza e accosta i pezzi."""
    if not clips:
        raise RuntimeError("La timeline è vuota. Non ho cambiato la timeline.")
    timeline = 0.0
    for clip in clips:
        start, end, source = clip_parts(clip)
        if end is None or end <= start:
            raise RuntimeError(SILENCE_FAIL)
        if source < 0 or source >= len(paths) or not paths[source] or not os.path.isfile(paths[source]):
            raise RuntimeError("Manca un video della sequenza. Non ho cambiato la timeline.")
        if not has_audio(paths[source]):
            raise RuntimeError("Questo montaggio non ha audio da analizzare. Non ho cambiato la timeline.")
        timeline += end - start
    ffmpeg = silence_ffmpeg()
    wav = os.path.join(workdir, "speech.wav")
    try:
        sequence_audio(ffmpeg, paths, clips, wav)
    except (subprocess.CalledProcessError, OSError):
        raise RuntimeError(SILENCE_FAIL)
    if not os.path.isfile(wav) or os.path.getsize(wav) < 128:
        raise RuntimeError(SILENCE_FAIL)
    silences, wav_dur = detect_silence_regions(wav)
    if abs(wav_dur - timeline) > 0.45:
        raise RuntimeError(SILENCE_FAIL)
    clamped = []
    for start, end in silences:
        start = max(0.0, min(timeline, start))
        end = max(0.0, min(timeline, end))
        if end - start >= SILENCE_MIN - 0.001:
            clamped.append((start, end))
    return plan_silence_jumpcut(timeline, clamped, clips)


def transition_shrink(pieces, crossfade):
    durations = []
    for clip in pieces:
        start, end, _source = clip_parts(clip)
        if end is None:
            return 0.0
        durations.append(max(0.0, end - start))
    fade = fade_seconds(durations, crossfade)
    if fade <= 0:
        return 0.0
    return fade * (len(durations) - 1)


def write_markers(path, markers, speed):
    speed = float(speed or 1)
    lines = ["tempo\tnome"]
    for marker in markers:
        stamp = marker["time"] / speed
        lines.append("{0}\t{1}".format(srt_stamp(stamp).replace(",", "."), marker["name"]))
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def srt_stamp(seconds):
    milliseconds = max(0, int(round(float(seconds) * 1000)))
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return "{:02d}:{:02d}:{:02d},{:03d}".format(hours, minutes, secs, milliseconds)


def write_srt(path, cues, speed):
    speed = float(speed or 1)
    lines = []
    index = 1
    for cue in cues:
        start = cue["start"] / speed
        end = cue["end"] / speed
        if end - start < 0.05:
            continue
        lines.append(str(index))
        lines.append("{0} --> {1}".format(srt_stamp(start), srt_stamp(end)))
        lines.append(cue["text"])
        lines.append("")
        index += 1
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def xml_escape(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def path_to_url(path):
    return "file://localhost" + urllib.parse.quote(os.path.abspath(path), safe="/")


def write_xmeml(dest, title, clips, sources, speed):
    """XML FCP7, lo stesso che aprono Premiere Pro e DaVinci Resolve."""
    fps = 30
    sequence = title
    if abs(float(speed or 1) - 1) > 0.001:
        sequence += " {0:.2f}x".format(speed)
    cursor = 0.0
    file_ids = {}
    body = []
    audio = []
    for ordinal, clip in enumerate(clips, 1):
        start, end, source = clip_parts(clip)
        if end is None or source >= len(sources) or not sources[source]:
            continue
        path = os.path.abspath(sources[source])
        seen = path in file_ids
        if path not in file_ids:
            file_ids[path] = "file-{0}".format(len(file_ids) + 1)
        file_id = file_ids[path]
        seq_in = int(round(cursor * fps))
        seq_out = int(round((cursor + (end - start)) * fps))
        src_in = int(round(start * fps))
        src_out = int(round(end * fps))
        src_dur = int(round((probe_duration(path) or end) * fps))
        cursor += end - start
        if seen:
            file_xml = '<file id="{0}"/>'.format(file_id)
        else:
            file_xml = (
                '<file id="{id}"><name>{name}</name><pathurl>{url}</pathurl>'
                "<rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate>"
                "<duration>{dur}</duration></file>"
            ).format(
                id=file_id,
                name=xml_escape(os.path.basename(path)),
                url=xml_escape(path_to_url(path)),
                dur=src_dur,
            )
        clip_xml = (
            '<clipitem id="clip-{n}"><name>{name}</name><duration>{src_dur}</duration>'
            "<rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate>"
            "<start>{seq_in}</start><end>{seq_out}</end><in>{src_in}</in><out>{src_out}</out>"
            "{file}</clipitem>"
        ).format(
            n=ordinal,
            name=xml_escape("Angolo {0}".format(source + 1)),
            src_dur=src_dur,
            seq_in=seq_in,
            seq_out=seq_out,
            src_in=src_in,
            src_out=src_out,
            file=file_xml,
        )
        body.append(clip_xml)
        audio.append(
            (
                '<clipitem id="audio-{n}"><name>{name}</name><duration>{src_dur}</duration>'
                "<rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate>"
                "<start>{seq_in}</start><end>{seq_out}</end><in>{src_in}</in><out>{src_out}</out>"
                '<file id="{file_id}"/>'
                "<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>"
                "</clipitem>"
            ).format(
                n=ordinal,
                name=xml_escape(os.path.basename(path)),
                src_dur=src_dur,
                seq_in=seq_in,
                seq_out=seq_out,
                src_in=src_in,
                src_out=src_out,
                file_id=file_id,
            )
        )
    total = int(round(cursor * fps))
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n'
        '<xmeml version="4"><sequence><name>{name}</name><duration>{total}</duration>'
        "<rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate><media><video><track>{video}</track></video>"
        "<audio><track>{audio}</track></audio></media></sequence></xmeml>\n"
    ).format(
        name=xml_escape(sequence),
        total=total,
        video="".join(body),
        audio="".join(audio),
    )
    with open(dest, "w", encoding="utf-8") as handle:
        handle.write(xml)


def otio_rational(value, rate):
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(value)}


def otio_time_range(start, duration, rate):
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "duration": otio_rational(duration, rate),
        "start_time": otio_rational(start, rate),
    }


def write_otio(dest, title, clips, sources, speed):
    """Timeline OpenTimelineIO in JSON, senza dipendenze esterne."""
    fps = 30.0
    sequence = title
    if abs(float(speed or 1) - 1) > 0.001:
        sequence += " {0:.2f}x".format(speed)
    children = []
    for ordinal, clip in enumerate(clips, 1):
        start, end, source = clip_parts(clip)
        if end is None or source >= len(sources) or not sources[source]:
            continue
        path = os.path.abspath(sources[source])
        full = probe_duration(path) or end
        children.append(
            {
                "OTIO_SCHEMA": "Clip.2",
                "name": "Angolo {0}".format(source + 1),
                "source_range": otio_time_range(start, end - start, fps),
                "media_reference": {
                    "OTIO_SCHEMA": "ExternalReference.1",
                    "target_url": path_to_url(path),
                    "available_range": otio_time_range(0, full, fps),
                },
                "metadata": {"vicecut": {"ordinal": ordinal, "basename": os.path.basename(path)}},
            }
        )
    if not children:
        raise ValueError("La sequenza non ha clip da esportare.")
    timeline = {
        "OTIO_SCHEMA": "Timeline.1",
        "name": sequence,
        "metadata": {"vicecut": {"rate": fps, "speed": float(speed or 1)}},
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "children": [
                {
                    "OTIO_SCHEMA": "Track.1",
                    "kind": "Video",
                    "name": "V1",
                    "children": children,
                }
            ],
        },
    }
    with open(dest, "w", encoding="utf-8") as handle:
        json.dump(timeline, handle, indent=2)
        handle.write("\n")


def edl_timecode(seconds, fps):
    fps = int(fps) if fps else 30
    total_frames = int(round(max(0.0, float(seconds)) * fps))
    frames = total_frames % fps
    total_seconds = total_frames // fps
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    secs = total_seconds % 60
    return "{0:02d}:{1:02d}:{2:02d}:{3:02d}".format(hours, minutes, secs, frames)


def write_edl(dest, title, clips, sources, speed):
    """EDL CMX 3600, 30 fps non-drop come l'XML FCP7."""
    fps = 30
    sequence = title
    if abs(float(speed or 1) - 1) > 0.001:
        sequence += " {0:.2f}x".format(speed)
    lines = ["TITLE: {0}".format(sequence), "FCM: NON-DROP FRAME", ""]
    rec_cursor = 0.0
    index = 0
    for clip in clips:
        start, end, source = clip_parts(clip)
        if end is None or source >= len(sources) or not sources[source]:
            continue
        path = os.path.abspath(sources[source])
        index += 1
        dur = end - start
        src_in = edl_timecode(start, fps)
        src_out = edl_timecode(end, fps)
        rec_in = edl_timecode(rec_cursor, fps)
        rec_out = edl_timecode(rec_cursor + dur, fps)
        reel = os.path.basename(path)[:8].ljust(8)
        lines.append(
            "{0:03d}  {1} V     C        {2} {3} {4} {5}".format(
                index, reel, src_in, src_out, rec_in, rec_out
            )
        )
        lines.append("* FROM CLIP NAME: {0}".format(os.path.basename(path)))
        lines.append("* SOURCE FILE: {0}".format(path))
        lines.append("")
        rec_cursor += dur
    if index == 0:
        raise ValueError("La sequenza non ha clip da esportare.")
    with open(dest, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def local_path_from_url(url):
    text = urllib.parse.unquote(url or "")
    if text.startswith("file://localhost"):
        return text[len("file://localhost") :]
    if text.startswith("file://"):
        return text[len("file://") :]
    return text


def parse_xmeml(path):
    import xml.etree.ElementTree as ET

    root = ET.parse(path).getroot()
    sequence = root.find(".//sequence")
    if sequence is None:
        raise ValueError("Questo XML non contiene una sequenza.")
    rate = sequence.findtext("./rate/timebase")
    try:
        fps = float(rate) if rate else 30.0
    except ValueError:
        fps = 30.0
    known = {}
    for node in root.iter("file"):
        file_id = node.get("id")
        url = node.findtext("pathurl")
        if file_id and url:
            known[file_id] = local_path_from_url(url)
    files = []
    index = {}
    clips = []
    for item in sequence.findall("./media/video/track/clipitem"):
        file_el = item.find("./file")
        if file_el is None:
            continue
        local = local_path_from_url(file_el.findtext("pathurl") or "")
        if not local:
            local = known.get(file_el.get("id") or "", "")
        if not local or not os.path.isfile(local):
            raise ValueError("Non trovo il file citato nell'XML: " + (local or "senza percorso"))
        if local not in index:
            index[local] = len(files)
            files.append(local)
        try:
            src_in = float(item.findtext("in") or 0) / fps
            src_out = float(item.findtext("out") or 0) / fps
        except ValueError:
            raise ValueError("Tempi dell'XML non validi.")
        if src_out - src_in < 0.05:
            continue
        clips.append((src_in, src_out, index[local]))
    if not clips:
        raise ValueError("La sequenza XML non ha clip video.")
    return files, clips


def publish_sources(paths, folder):
    folder.mkdir(parents=True, exist_ok=True)
    published = []
    for index, path in enumerate(paths):
        if not path:
            published.append(None)
            continue
        ext = os.path.splitext(path)[1].lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext or ""):
            ext = ".mp4"
        dest = folder / "angolo-{0}{1}".format(index + 1, ext)
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        try:
            os.link(path, dest)
        except OSError:
            shutil.copy2(path, dest)
        published.append(str(dest))
    return published


def adopt_source(path, kind="video"):
    IMPORTS.mkdir(parents=True, exist_ok=True)
    folder = IMPORTS / uuid.uuid4().hex
    folder.mkdir()
    abs_path = os.path.abspath(path)
    if kind == "music":
        os.symlink(abs_path, folder / "music.mp3")
    else:
        os.symlink(abs_path, folder / "video.mp4")
    return folder.name


def home_file_ok(path):
    path = os.path.realpath(os.path.expanduser(path.strip()))
    home = os.path.realpath(os.path.expanduser("~"))
    if not (path == home or path.startswith(home + os.sep)):
        return None
    if not os.path.isfile(path):
        return None
    return path


def adopt_music_source(path):
    IMPORTS.mkdir(parents=True, exist_ok=True)
    folder = IMPORTS / uuid.uuid4().hex
    folder.mkdir()
    ext = os.path.splitext(path)[1].lower() or ".mp3"
    os.symlink(os.path.abspath(path), folder / ("music" + ext))
    return folder.name


def resolve_music_import(import_id):
    if not import_id or not re.fullmatch(r"[a-f0-9]{32}", import_id):
        return None
    folder = (IMPORTS / import_id).resolve()
    if folder.parent != IMPORTS.resolve() or not folder.is_dir():
        return None
    for item in sorted(folder.iterdir()):
        if item.is_file() and item.name.startswith("music.") and item.stat().st_size > 0:
            return str(item)
    return None


def audio_content_type(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    guessed = mimetypes.types_map.get(ext)
    if guessed and guessed.startswith("audio/"):
        return guessed
    return {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
        ".aiff": "audio/aiff",
        ".aif": "audio/aiff",
        ".caf": "audio/x-caf",
    }.get(ext, "application/octet-stream")


def _adopt_music_payload(path):
    path = os.path.realpath(os.path.expanduser(path.strip()))
    home = os.path.realpath(os.path.expanduser("~"))
    if not (path == home or path.startswith(home + os.sep)):
        raise ValueError("Percorso non consentito.")
    if not os.path.isfile(path):
        raise FileNotFoundError("File non trovato.")
    ext = os.path.splitext(path)[1].lower()
    if ext not in MUSIC_EXTENSIONS:
        raise ValueError("Non è un file audio.")
    import_id = adopt_music_source(path)
    name = os.path.basename(path)
    return {
        "importId": import_id,
        "id": import_id,
        "name": name,
        "media": "/music-media/" + import_id,
        "duration": probe_duration(path),
    }


def load_boot_music_queue():
    global PENDING_MUSIC
    boot = TMP / "boot-music.json"
    if not boot.is_file():
        return
    try:
        raw = json.loads(boot.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        boot.unlink(missing_ok=True)
        return
    boot.unlink(missing_ok=True)
    if not isinstance(raw, dict):
        return
    path = raw.get("path")
    if not isinstance(path, str) or not path.strip():
        return
    try:
        payload = _adopt_music_payload(path)
    except (OSError, ValueError, FileNotFoundError):
        return
    with PENDING_MUSIC_LOCK:
        PENDING_MUSIC = payload


def take_pending_music():
    global PENDING_MUSIC
    load_boot_music_queue()
    with PENDING_MUSIC_LOCK:
        payload = PENDING_MUSIC
        PENDING_MUSIC = None
    return payload


def ensure_transcriber():
    binary = ROOT / "helpers" / "ViceTranscribe.app" / "Contents" / "MacOS" / "transcribe"
    source = ROOT / "helpers" / "transcribe.swift"
    if binary.is_file() and binary.stat().st_mtime >= source.stat().st_mtime:
        return str(binary)
    binary.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["xcrun", "swiftc", "-O", "-o", str(binary), str(source)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not binary.is_file():
        tail = "\n".join((result.stderr or result.stdout or "").strip().splitlines()[-8:])
        raise RuntimeError("Non riesco a preparare i sottotitoli.\n" + tail)
    sign_transcriber(binary)
    return str(binary)


def sign_transcriber(binary):
    app = str(binary.parents[2])
    signed = subprocess.run(["codesign", "--verify", app], capture_output=True)
    if signed.returncode == 0:
        return
    subprocess.run(["codesign", "-s", "-", "--force", app], check=False)


def transcribe_wav(wav_path, offset):
    binary = ensure_transcriber()
    app = str(Path(binary).parents[2])
    out_path = wav_path + ".json"
    err_path = out_path + ".err"
    for path in (out_path, err_path):
        if os.path.isfile(path):
            os.remove(path)
    proc = subprocess.run(
        ["open", "-n", "-W", "-a", app, "--args", wav_path, "it-IT", out_path],
        capture_output=True,
        text=True,
        timeout=100,
    )
    if not os.path.isfile(out_path):
        if os.path.isfile(err_path):
            with open(err_path, encoding="utf-8") as handle:
                message = handle.read().strip()
            raise RuntimeError(message or "Sottotitoli non riusciti.")
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        if proc.returncode:
            lines.append("Riconoscimento vocale interrotto (codice {0}).".format(proc.returncode))
        raise RuntimeError(lines[-1] if lines else "Sottotitoli non riusciti.")
    try:
        with open(out_path, encoding="utf-8") as handle:
            cues = json.loads(handle.read() or "[]")
    except json.JSONDecodeError:
        raise RuntimeError("Risposta dei sottotitoli non valida.")
    shifted = []
    for cue in cues:
        text = str(cue.get("text") or "").strip()
        if not text:
            continue
        shifted.append(
            {
                "start": round(float(cue["start"]) + offset, 3),
                "end": round(float(cue["end"]) + offset, 3),
                "text": text[:180],
            }
        )
    return shifted


def sequence_audio(ffmpeg, paths, clips, dest):
    pieces = [clip_parts(clip) for clip in clips]
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if len(pieces) == 1:
        start, end, source = pieces[0]
        if start > 0:
            cmd += ["-ss", "{:.3f}".format(start)]
        if end is not None:
            cmd += ["-to", "{:.3f}".format(end)]
        cmd += ["-i", paths[source], "-vn", "-ac", "1", "-ar", "16000", dest]
        subprocess.check_call(cmd)
        return
    for start, end, source in pieces:
        if start > 0:
            cmd += ["-ss", "{:.3f}".format(start)]
        if end is not None:
            cmd += ["-to", "{:.3f}".format(end)]
        cmd += ["-i", paths[source]]
    filters = []
    labels = []
    for index in range(len(pieces)):
        filters.append(
            "[{0}:a]aformat=sample_rates=16000:channel_layouts=mono,asetpts=PTS-STARTPTS[a{0}]".format(index)
        )
        labels.append("[a{0}]".format(index))
    filters.append("{0}concat=n={1}:v=0:a=1[aout]".format("".join(labels), len(pieces)))
    cmd += ["-filter_complex", ";".join(filters), "-map", "[aout]", dest]
    subprocess.check_call(cmd)


def transcribe_sequence(paths, clips, workdir):
    if sys.platform != "darwin":
        return transcribe_sequence_whisper(paths, clips, workdir)
    ffmpeg = find_ffmpeg()
    wav = os.path.join(workdir, "speech.wav")
    try:
        sequence_audio(ffmpeg, paths, clips, wav)
    except subprocess.CalledProcessError:
        raise RuntimeError("Non riesco a leggere l'audio di questa sequenza.")
    duration = probe_duration(wav) or 0
    if duration < 0.3:
        raise RuntimeError("Questo montaggio non ha abbastanza audio da trascrivere.")
    cues = []
    cursor = 0.0
    index = 0
    while cursor < duration - 0.1:
        end = min(duration, cursor + 45.0)
        chunk = os.path.join(workdir, "chunk-{0}.wav".format(index))
        subprocess.check_call(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                "{:.3f}".format(cursor),
                "-to",
                "{:.3f}".format(end),
                "-i",
                wav,
                "-c",
                "copy",
                chunk,
            ]
        )
        cues.extend(transcribe_wav(chunk, cursor))
        cursor = end
        index += 1
    if not cues:
        raise RuntimeError("Non ho sentito parole da scrivere.")
    return cues


WHISPER_HINT = (
    "Whisper locale non trovato. I sottotitoli automatici su Windows e Linux usano solo Whisper locale.\n"
    "Mac: brew install whisper-cpp\n"
    "Windows: installa whisper.cpp e metti whisper-cli nel PATH.\n"
    "Linux: installa whisper.cpp e metti whisper-cli nel PATH.\n"
    "Poi scarica un modello, ad esempio ggml-base.bin, e imposta WHISPER_MODEL sul file .bin."
)


def find_whisper_cli():
    names = (
        "whisper-cli",
        "whisper-cpp",
        "whisper",
        "main",
    )
    extra = (
        "/opt/homebrew/bin/whisper-cli",
        "/opt/homebrew/bin/whisper-cpp",
        "/opt/homebrew/bin/whisper",
        "/usr/local/bin/whisper-cli",
        "/usr/local/bin/whisper-cpp",
        "/usr/bin/whisper-cli",
        str(Path.home() / ".local" / "bin" / "whisper-cli"),
        str(Path.home() / "whisper.cpp" / "whisper-cli"),
        os.path.expandvars(r"%LOCALAPPDATA%\whisper\whisper-cli.exe"),
    )
    seen = set()
    for name in names:
        found = shutil.which(name)
        if found:
            seen.add(found)
    for path in extra:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            seen.add(path)
    for path in sorted(seen):
        base = os.path.basename(path)
        if base == "main" and "whisper" not in path.lower():
            continue
        return path
    return None


def find_whisper_model():
    env = os.environ.get("WHISPER_MODEL", "").strip()
    if env and os.path.isfile(env):
        return env
    home = Path.home()
    candidates = [
        home / "ggml-base.bin",
        home / "models" / "ggml-base.bin",
        "/opt/homebrew/share/whisper-cpp/models/ggml-base.bin",
        "/opt/homebrew/share/whisper/models/ggml-base.bin",
        "/usr/local/share/whisper-cpp/models/ggml-base.bin",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def whisper_available():
    cli = find_whisper_cli()
    model = find_whisper_model() if cli else None
    return bool(cli and model)


def parse_whisper_json_payload(data):
    if isinstance(data, dict):
        if "segments" in data and isinstance(data["segments"], list):
            return data["segments"]
        if "transcription" in data and isinstance(data["transcription"], list):
            return data["transcription"]
    if isinstance(data, list):
        return data
    return []


def segments_to_cues(segments, offset):
    cues = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(seg.get("start", seg.get("offsets", {}).get("from", 0)) or 0)
            end = float(seg.get("end", seg.get("offsets", {}).get("to", start)) or start)
        except (TypeError, ValueError):
            continue
        if end - start < 0.05:
            end = start + 0.35
        cues.append(
            {
                "start": round(start + offset, 3),
                "end": round(end + offset, 3),
                "text": text[:180],
            }
        )
    return cues


def transcribe_whisper_wav(wav_path, offset, workdir):
    binary = find_whisper_cli()
    model = find_whisper_model()
    if not binary or not model:
        raise RuntimeError(WHISPER_HINT)
    base = os.path.join(workdir, "whisper-{0}".format(uuid.uuid4().hex[:10]))
    out_prefix = base
    json_path = base + ".json"
    cmd = [
        binary,
        "-m",
        model,
        "-f",
        wav_path,
        "-l",
        "it",
        "-oj",
        "-of",
        out_prefix,
    ]
    if os.path.basename(binary) == "whisper":
        cmd = [
            binary,
            wav_path,
            "--model",
            os.path.basename(model).replace("ggml-", "").replace(".bin", ""),
            "--model_dir",
            os.path.dirname(model) or ".",
            "--language",
            "Italian",
            "--output_format",
            "json",
            "--output_dir",
            workdir,
        ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if not os.path.isfile(json_path):
        alt = os.path.join(workdir, os.path.splitext(os.path.basename(wav_path))[0] + ".json")
        if os.path.isfile(alt):
            json_path = alt
        else:
            for name in os.listdir(workdir):
                if name.endswith(".json") and "whisper" in name:
                    json_path = os.path.join(workdir, name)
                    break
    if not os.path.isfile(json_path):
        tail = "\n".join((result.stderr or result.stdout or "").strip().splitlines()[-10:])
        raise RuntimeError(tail or WHISPER_HINT)
    try:
        with open(json_path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except json.JSONDecodeError:
        raise RuntimeError("Whisper ha scritto un JSON non valido.")
    cues = segments_to_cues(parse_whisper_json_payload(raw), offset)
    if not cues:
        raise RuntimeError("Whisper non ha trovato parole in questo tratto.")
    return cues


def transcribe_sequence_whisper(paths, clips, workdir):
    ffmpeg = find_ffmpeg()
    wav = os.path.join(workdir, "speech.wav")
    try:
        sequence_audio(ffmpeg, paths, clips, wav)
    except subprocess.CalledProcessError:
        raise RuntimeError("Non riesco a leggere l'audio di questa sequenza.")
    duration = probe_duration(wav) or 0
    if duration < 0.3:
        raise RuntimeError("Questo montaggio non ha abbastanza audio da trascrivere.")
    if not find_whisper_cli() or not find_whisper_model():
        raise RuntimeError(WHISPER_HINT)
    cues = []
    cursor = 0.0
    index = 0
    while cursor < duration - 0.1:
        end = min(duration, cursor + 55.0)
        chunk = os.path.join(workdir, "wchunk-{0}.wav".format(index))
        subprocess.check_call(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                "{:.3f}".format(cursor),
                "-to",
                "{:.3f}".format(end),
                "-i",
                wav,
                "-c",
                "copy",
                chunk,
            ]
        )
        cues.extend(transcribe_whisper_wav(chunk, cursor, workdir))
        cursor = end
        index += 1
    if not cues:
        raise RuntimeError("Whisper non ha sentito parole da scrivere.")
    return cues


BULK_CHANNEL_LABELS = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "facebook": "Facebook",
}
BULK_LOGIN_URLS = {
    "youtube": "https://accounts.google.com/",
    "tiktok": "https://www.tiktok.com/login",
    "instagram": "https://www.instagram.com/accounts/login/",
    "facebook": "https://www.facebook.com/login/",
}
BULK_PROBE_URLS = {
    "youtube": "https://studio.youtube.com/",
    "tiktok": "https://www.tiktok.com/tiktokstudio/upload",
    "instagram": "https://www.instagram.com/create/select/",
    "facebook": "https://www.facebook.com/reels/create",
}
BULK_PUBLISH_LOCK = threading.Lock()
BULK_TABS_CACHE = {"at": 0.0, "tabs": []}
BULK_PUBLISH_STATE = {
    "running": False,
    "ok": False,
    "started": False,
    "needsAccess": False,
    "uploaded": 0,
    "posted": 0,
    "scheduled": 0,
    "message": "",
    "date": "",
    "time": "",
    "channels": [],
}


def bulk_osascript(script, timeout=25):
    if sys.platform != "darwin":
        return ""
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (result.stdout or "").strip()


def bulk_browser_tabs(force=False):
    now = time.time()
    if not force and BULK_TABS_CACHE["tabs"] and now - BULK_TABS_CACHE["at"] < 8:
        return list(BULK_TABS_CACHE["tabs"])
    tabs = []
    chrome = bulk_osascript(
        '''
        tell application "System Events"
          set chromeRunning to (name of processes) contains "Google Chrome"
        end tell
        if chromeRunning is false then return ""
        tell application "Google Chrome"
          set out to ""
          repeat with w in windows
            repeat with t in tabs of w
              set out to out & (title of t) & (ASCII character 9) & (URL of t) & linefeed
            end repeat
          end repeat
          return out
        end tell
        '''
    )
    safari = bulk_osascript(
        '''
        tell application "System Events"
          set safariRunning to (name of processes) contains "Safari"
        end tell
        if safariRunning is false then return ""
        tell application "Safari"
          set out to ""
          repeat with w in windows
            repeat with t in tabs of w
              set out to out & (name of t) & (ASCII character 9) & (URL of t) & linefeed
            end repeat
          end repeat
          return out
        end tell
        '''
    )
    for blob, browser in ((chrome, "chrome"), (safari, "safari")):
        for line in blob.splitlines():
            if "\t" not in line:
                continue
            title, url = line.split("\t", 1)
            tabs.append({"browser": browser, "title": title.strip(), "url": url.strip()})
    BULK_TABS_CACHE["at"] = time.time()
    BULK_TABS_CACHE["tabs"] = list(tabs)
    return tabs


def bulk_login_wall(channel, url, title=""):
    url_l = (url or "").lower()
    title_l = (title or "").lower()
    if channel == "youtube":
        return "accounts.google.com" in url_l and (
            "signin" in url_l or "servicelogin" in url_l or "identifier" in url_l or "challenge" in url_l
        )
    if channel == "tiktok":
        return "tiktok.com/login" in url_l or "/login" in url_l and "tiktok.com" in url_l
    if channel == "instagram":
        return "instagram.com/accounts/login" in url_l or ("instagram.com" in url_l and "accedi" in title_l)
    if channel == "facebook":
        return "facebook.com/login" in url_l or "facebook.com/login.php" in url_l
    return False


def bulk_studio_state(channel, url, title=""):
    url_l = (url or "").lower()
    if bulk_login_wall(channel, url, title):
        return False
    if channel == "youtube":
        return "studio.youtube.com" in url_l
    if channel == "tiktok":
        return "tiktok.com/tiktokstudio" in url_l
    if channel == "instagram":
        if "instagram.com" not in url_l:
            return False
        # Home, feed, and profile pages are not a publisher surface.
        return "/create" in url_l or "/reels/create" in url_l
    if channel == "facebook":
        if "business.facebook.com" in url_l:
            return "/composer" in url_l or "/latest/composer" in url_l or "composer" in url_l
        if "facebook.com" not in url_l:
            return False
        return "/reels/create" in url_l or "/composer" in url_l
    return False


def bulk_channel_confirmed_from_tabs(channel, tabs):
    saw_studio = False
    saw_wall = False
    for tab in tabs:
        if bulk_studio_state(channel, tab.get("url"), tab.get("title")):
            saw_studio = True
        elif bulk_login_wall(channel, tab.get("url"), tab.get("title")):
            saw_wall = True
    if saw_studio:
        return True
    return False if saw_wall or not saw_studio else False


def bulk_open_chrome_url(url):
    if sys.platform != "darwin":
        open_external_url(url)
        return
    safe = str(url).replace('"', "")
    bulk_osascript(
        f'''
        tell application "Google Chrome"
          activate
          if (count of windows) is 0 then make new window
          tell front window
            make new tab with properties {{URL:"{safe}"}}
          end tell
        end tell
        '''
    )
    BULK_TABS_CACHE["at"] = 0.0
    BULK_TABS_CACHE["tabs"] = []


def bulk_chrome_active():
    raw = bulk_osascript(
        '''
        tell application "Google Chrome"
          if (count of windows) is 0 then return ""
          set t to active tab of front window
          return (title of t) & (ASCII character 9) & (URL of t)
        end tell
        '''
    )
    if "\t" not in raw:
        return "", ""
    title, url = raw.split("\t", 1)
    return title.strip(), url.strip()


def inspect_channel_login(channel, probe=False):
    if not bulk_automation_supported():
        return "unknown"
    tabs = bulk_browser_tabs()
    if bulk_channel_confirmed_from_tabs(channel, tabs):
        return "confirmed"
    if not probe:
        if any(bulk_login_wall(channel, tab.get("url"), tab.get("title")) for tab in tabs):
            return "login_wall"
        return "unknown"
    probe_url = BULK_PROBE_URLS.get(channel)
    if not probe_url:
        return "unknown"
    bulk_open_chrome_url(probe_url)
    time.sleep(4.5)
    title, url = bulk_chrome_active()
    if bulk_studio_state(channel, url, title):
        return "confirmed"
    if bulk_login_wall(channel, url, title):
        return "login_wall"
    return "unknown"


def resolve_bulk_export_files(names):
    exports = EXPORTS.resolve()
    rows = []
    seen = set()
    for raw in names or []:
        name = Path(str(raw or "")).name
        if not name or name in seen:
            continue
        path = (exports / name).resolve()
        if path.parent != exports or not path.is_file():
            continue
        if path.suffix.lower() not in VIDEO_EXT:
            continue
        seen.add(name)
        rows.append(path)
    return rows


def bulk_set_state(**kwargs):
    with BULK_PUBLISH_LOCK:
        BULK_PUBLISH_STATE.update(kwargs)


def bulk_get_state():
    with BULK_PUBLISH_LOCK:
        return dict(BULK_PUBLISH_STATE)


def bulk_chrome_focus():
    bulk_osascript('tell application "Google Chrome" to activate')
    time.sleep(0.3)


def bulk_keystroke(text):
    safe = str(text).replace("\\", "\\\\").replace('"', '\\"')
    bulk_osascript(f'tell application "System Events" to keystroke "{safe}"')


def bulk_keycode(code):
    bulk_osascript(f'tell application "System Events" to key code {int(code)}')


def bulk_choose_file(path):
    bulk_chrome_focus()
    bulk_osascript('tell application "System Events" to keystroke "g" using {command down, shift down}')
    time.sleep(0.5)
    bulk_keystroke(str(path))
    time.sleep(0.2)
    bulk_osascript('tell application "System Events" to keystroke return')
    time.sleep(0.6)
    bulk_osascript('tell application "System Events" to keystroke return')
    time.sleep(1.2)


def bulk_ocr_words():
    shot = TMP / "bulk-publish-ocr.png"
    tsv_base = TMP / "bulk-publish-ocr"
    TMP.mkdir(parents=True, exist_ok=True)
    subprocess.run(["screencapture", "-x", str(shot)], check=False)
    tess = "/opt/homebrew/bin/tesseract"
    if not os.path.isfile(tess):
        tess = "tesseract"
    subprocess.run([tess, str(shot), str(tsv_base), "-l", "eng", "tsv"], capture_output=True)
    tsv_path = Path(str(tsv_base) + ".tsv")
    words = []
    if not tsv_path.is_file():
        return words
    try:
        lines = tsv_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return words
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) < 12:
            continue
        text = parts[11].strip()
        if not text:
            continue
        try:
            left, top, width, height = (int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9]))
        except ValueError:
            continue
        words.append(
            {
                "text": text,
                "x": left + width // 2,
                "y": top + height // 2,
            }
        )
    return words


def bulk_click_xy(x, y):
    bulk_osascript(f'tell application "System Events" to click at {{{int(x)}, {int(y)}}}')
    time.sleep(0.35)


def bulk_click_word(candidates):
    words = bulk_ocr_words()
    lowered = [(item["text"].lower(), item) for item in words]
    for candidate in candidates:
        needle = candidate.lower()
        for text, item in lowered:
            if needle == text or needle in text:
                bulk_click_xy(item["x"], item["y"])
                return True
    return False


def bulk_page_text():
    return " ".join(item["text"] for item in bulk_ocr_words()).lower()


def bulk_apply_schedule(channel, date_str, time_str):
    # Schedule only. Never fall back to an immediate post.
    bulk_chrome_focus()
    page = bulk_page_text()
    if any(token in page for token in ("accedi", "log in", "login", "sign in")) and "studio" not in page:
        return False, "login"
    schedule_labels = (
        "programma",
        "schedule",
        "pianifica",
        "programmazione",
    )
    if not bulk_click_word(schedule_labels):
        # Some studios keep the schedule controls behind a visibility/settings step.
        bulk_click_word(("visibilita", "visibility", "impostazioni", "settings", "avanzate", "advanced"))
        time.sleep(0.8)
        if not bulk_click_word(schedule_labels):
            return False, "schedule-missing"
    time.sleep(0.6)
    bulk_keystroke(date_str)
    bulk_osascript('tell application "System Events" to keystroke tab')
    time.sleep(0.2)
    bulk_keystroke(time_str)
    time.sleep(0.4)
    page = bulk_page_text()
    if date_str[8:10] not in page and date_str not in page:
        # Date may be shown in local format; continue only if a schedule action is visible.
        pass
    if not bulk_click_word(("programma", "schedule", "pianifica")):
        return False, "schedule-confirm-missing"
    time.sleep(2.0)
    title, url = bulk_chrome_active()
    if bulk_login_wall(channel, url, title):
        return False, "login"
    return True, "scheduled"


def bulk_upload_one(channel, path, date_str, time_str):
    bulk_open_chrome_url(BULK_PROBE_URLS[channel])
    time.sleep(4.5)
    title, url = bulk_chrome_active()
    if bulk_login_wall(channel, url, title) or inspect_channel_login(channel, probe=False) != "confirmed":
        if bulk_login_wall(channel, url, title):
            return False, "login"
    if channel == "youtube":
        bulk_click_word(("crea", "create", "carica", "upload", "seleziona"))
        time.sleep(0.8)
    elif channel == "instagram":
        bulk_click_word(("seleziona", "select", "computer", "crea"))
        time.sleep(0.8)
    elif channel == "facebook":
        bulk_click_word(("aggiungi", "carica", "upload", "seleziona", "video"))
        time.sleep(0.8)
    elif channel == "tiktok":
        bulk_click_word(("seleziona", "select", "carica", "upload"))
        time.sleep(0.8)
    bulk_choose_file(path)
    time.sleep(6.0)
    title, url = bulk_chrome_active()
    if bulk_login_wall(channel, url, title):
        return False, "login"
    ok, reason = bulk_apply_schedule(channel, date_str, time_str)
    return ok, reason


def run_bulk_publish_job(date_str, time_str, channels, files):
    bulk_set_state(
        running=True,
        ok=False,
        started=True,
        needsAccess=False,
        uploaded=0,
        posted=0,
        scheduled=0,
        message="Pubblicazione programmata avviata.",
        date=date_str,
        time=time_str,
        channels=list(channels),
    )
    scheduled = 0
    try:
        for channel in channels:
            state = inspect_channel_login(channel, probe=True)
            if state != "confirmed":
                bulk_open_chrome_url(BULK_LOGIN_URLS[channel])
                bulk_set_state(
                    running=False,
                    ok=False,
                    needsAccess=True,
                    message=(
                        "Accesso richiesto per "
                        + BULK_CHANNEL_LABELS.get(channel, channel)
                        + ". Nessun video è stato caricato."
                    ),
                )
                return
            for path in files:
                ok, reason = bulk_upload_one(channel, path, date_str, time_str)
                if reason == "login":
                    bulk_open_chrome_url(BULK_LOGIN_URLS[channel])
                    bulk_set_state(
                        running=False,
                        ok=False,
                        needsAccess=True,
                        uploaded=0,
                        posted=0,
                        scheduled=scheduled,
                        message="Accesso richiesto. Nessun video è stato caricato.",
                    )
                    return
                if not ok:
                    bulk_set_state(
                        running=False,
                        ok=False,
                        uploaded=0,
                        posted=0,
                        scheduled=scheduled,
                        message=(
                            "Programmazione interrotta su "
                            + BULK_CHANNEL_LABELS.get(channel, channel)
                            + " ("
                            + reason
                            + "). Nessun post immediato è partito."
                        ),
                    )
                    return
                scheduled += 1
                bulk_set_state(scheduled=scheduled, uploaded=scheduled)
        bulk_set_state(
            running=False,
            ok=True,
            uploaded=scheduled,
            posted=0,
            scheduled=scheduled,
            message=(
                "Pubblicazione programmata per "
                + date_str
                + " ore "
                + time_str
                + " su "
                + ", ".join(BULK_CHANNEL_LABELS.get(ch, ch) for ch in channels)
                + "."
            ),
        )
    except Exception as exc:
        bulk_set_state(
            running=False,
            ok=False,
            posted=0,
            message="Pubblicazione interrotta: " + str(exc) + ". Nessun post immediato è partito.",
        )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def index_html_bytes(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        prefs = read_ui_prefs()
        theme = prefs.get("theme", "dark")
        if theme not in ("light", "dark"):
            theme = "dark"
        theme_boot = (
            "<script>(function(){"
            'var t="'
            + theme
            + '";'
            "if(t==='light'){document.documentElement.dataset.theme='light';}"
            "else{try{delete document.documentElement.dataset.theme}catch(e){}}"
            "try{"
            "var x=new XMLHttpRequest();"
            "x.open('GET','/api/ui-prefs',false);"
            "x.send(null);"
            "if(x.status===200){"
            "var p=JSON.parse(x.responseText||'{}');"
            "if(p.theme==='light'){document.documentElement.dataset.theme='light';}"
            "else{try{delete document.documentElement.dataset.theme}catch(e){}}"
            "}"
            "}catch(e){}"
            "})();</script>"
        )
        html = html.replace("<head>", "<head>" + theme_boot, 1)
        doc = read_session()
        if isinstance(doc, dict) and doc.get("vicecut") == 1:
            payload = base64.b64encode(json.dumps(doc, ensure_ascii=False).encode("utf-8")).decode("ascii")
            inject = (
                '<script>window.__VICECUT_BOOT_DOC_B64__="'
                + payload
                + '";</script>'
            )
            html = html.replace("<body>", "<body>" + inject, 1)
        return html.encode("utf-8")

    def send_json(self, code, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            data = self.index_html_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/recent":
            recent = latest_import()
            if not recent:
                self.send_json(200, {"found": False})
                return
            self.send_json(200, {"found": True, "id": recent["id"], "name": recent["name"], "media": recent["media"]})
            return
        if path == "/api/session":
            doc = read_session()
            if not doc:
                self.send_json(200, {"found": False})
                return
            self.send_json(200, {"found": True, "doc": doc})
            return
        if path == "/api/ui-prefs":
            prefs = read_ui_prefs()
            theme = prefs.get("theme", "dark")
            if theme not in ("light", "dark"):
                theme = "dark"
            payload = {"theme": theme}
            bulk = prefs.get("bulkPublish")
            if isinstance(bulk, dict):
                payload["bulkPublish"] = bulk
            self.send_json(200, payload)
            return
        if path == "/api/export-clips":
            self.send_json(200, {"files": list_export_clips(), "folder": str(EXPORTS.resolve())})
            return
        if path == "/api/clip-summary":
            self.send_json(200, ready_clip_summary())
            return
        if path == "/api/bulk-publish":
            self.send_json(200, bulk_get_state())
            return
        if path == "/api/defaults":
            try:
                ffmpeg = find_ffmpeg()
            except RuntimeError as exc:
                self.send_json(
                    200,
                    {
                        "error": str(exc),
                        "ffmpegHint": FFMPEG_MISSING,
                        "logo": False,
                        "music": False,
                        "platform": sys.platform,
                        "clipSummary": ready_clip_summary(),
                    },
                )
                return
            music_path = default_music_path()
            self.send_json(
                200,
                {
                    "logo": os.path.isfile(default_logo_path()),
                    "logoName": os.path.basename(default_logo_path()),
                    "music": bool(music_path) and os.path.isfile(music_path),
                    "musicName": os.path.basename(music_path) if music_path else "",
                    "musicPath": music_path,
                    "musicBin": music_bin_entries(),
                    "ffmpeg": ffmpeg,
                    "ffmpegHint": FFMPEG_MISSING,
                    "platform": sys.platform,
                    "speech": sys.platform == "darwin",
                    "drawtext": ffmpeg_has_filter("drawtext"),
                    "ytdlp": bool(find_ytdlp()),
                    "whisper": whisper_available(),
                    "whisperHint": WHISPER_HINT.split("\n")[0],
                    "clipSummary": ready_clip_summary(),
                },
            )
            return
        if path == "/default-logo":
            self.send_known(default_logo_path(), "image/png")
            return
        if path == "/default-music":
            self.send_known(default_music_path(), "audio/mpeg")
            return
        if path == "/music-bin":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            name = (query.get("name") or [""])[0]
            chosen = None
            for entry in music_bin_entries():
                if entry.get("name") == name:
                    chosen = entry.get("path")
                    break
            if not chosen or not os.path.isfile(chosen):
                self.send_error(404)
                return
            self.send_known(chosen, audio_content_type(chosen))
            return
        if path == "/video-thumb":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            import_id = (query.get("id") or [""])[0]
            if not re.fullmatch(r"[a-f0-9]{32}", import_id or ""):
                self.send_error(404)
                return
            thumb = ensure_video_thumb(import_id)
            if not thumb:
                self.send_error(404)
                return
            self.send_known(thumb, "image/jpeg")
            return
        if path == "/music-wave":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            audio = None
            import_id = (query.get("id") or [""])[0]
            name = (query.get("name") or [""])[0]
            if import_id:
                audio = resolve_music_import(import_id)
            elif name:
                audio = resolve_music_bin_file(name)
            else:
                audio = default_music_path()
            wave = ensure_music_wave(audio) if audio else None
            if not wave:
                self.send_error(404)
                return
            self.send_known(wave, "image/png")
            return
        if path.startswith("/media/"):
            import_id = path[len("/media/") :]
            if "/" in import_id or not re.fullmatch(r"[a-f0-9]{32}", import_id):
                self.send_error(404)
                return
            video = resolve_import(import_id)
            if not video:
                self.send_error(404)
                return
            self.send_known(video, "video/mp4")
            return
        if path.startswith("/music-media/"):
            import_id = path[len("/music-media/") :]
            if "/" in import_id or not re.fullmatch(r"[a-f0-9]{32}", import_id):
                self.send_error(404)
                return
            audio = resolve_music_import(import_id)
            if not audio:
                self.send_error(404)
                return
            self.send_known(audio, audio_content_type(audio))
            return
        if path == "/api/pending-music":
            payload = take_pending_music()
            if not payload:
                self.send_json(404, {"error": "Nessuna musica in coda."})
                return
            self.send_json(200, payload)
            return
        if path.startswith("/api/job/"):
            job_id = path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
            if not job:
                self.send_json(404, {"error": "Lavoro non trovato."})
                return
            payload = {
                "state": job["state"],
                "percent": job["percent"],
                "message": job["message"],
                "output": job.get("output"),
                "error": job.get("error"),
            }
            if job.get("importId"):
                payload["importId"] = job["importId"]
                payload["importName"] = job.get("importName") or job["message"]
            self.send_json(200, payload)
            return
        self.send_error(404)

    def send_known(self, file_path, content_type):
        if not os.path.isfile(file_path):
            self.send_error(404)
            return
        size = os.path.getsize(file_path)
        start = 0
        end = size - 1
        status = 200
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            spec = range_header[6:].split("-", 1)
            if spec[0]:
                start = int(spec[0])
            if len(spec) > 1 and spec[1]:
                end = int(spec[1])
            end = min(end, size - 1)
            if start > end or start < 0:
                self.send_error(416)
                return
            status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", "bytes {0}-{1}/{2}".format(start, end, size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(file_path, "rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining:
                chunk = handle.read(min(1024 * 256, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/reveal":
            self.reveal()
            return
        if path == "/api/channel-access":
            self.channel_access()
            return
        if path == "/api/bulk-publish":
            self.bulk_publish()
            return
        if path == "/api/export":
            self.export()
            return
        if path == "/api/export-check":
            self.export_check()
            return
        if path == "/api/transcribe":
            self.transcribe()
            return
        if path == "/api/transcribe/whisper":
            self.transcribe_whisper()
            return
        if path == "/api/xml":
            self.export_xml()
            return
        if path == "/api/otio":
            self.export_otio()
            return
        if path == "/api/edl":
            self.export_edl()
            return
        if path == "/api/xml/import":
            self.import_xml()
            return
        if path == "/api/import":
            self.import_link()
            return
        if path == "/api/adopt-path":
            self.adopt_path()
            return
        if path == "/api/adopt-music-path":
            self.adopt_music_path()
            return
        if path == "/api/adopt-music-upload":
            self.adopt_music_upload()
            return
        if path == "/api/session":
            self.save_session()
            return
        if path == "/api/ui-prefs":
            self.save_ui_prefs()
            return
        if path == "/api/scenes":
            self.scenes()
            return
        if path == "/api/beats":
            self.beats()
            return
        if path == "/api/silence":
            self.silence()
            return
        self.send_error(404)

    def import_link(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        try:
            url = validate_import_url(body.get("url") if isinstance(body, dict) else "")
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
            return
        if not find_ytdlp():
            self.send_json(400, {"error": YTDLP_MISSING})
            return
        IMPORTS.mkdir(parents=True, exist_ok=True)
        job_id = uuid.uuid4().hex[:12]
        job = {
            "state": "running",
            "percent": 0,
            "message": "Sto scaricando il video. Se è lungo, la percentuale sale da sola.",
            "output": None,
            "error": None,
        }
        with JOBS_LOCK:
            JOBS[job_id] = job
        threading.Thread(target=run_import, args=(job_id, url), daemon=True).start()
        self.send_json(200, {"id": job_id})

    def adopt_path(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        raw_path = body.get("path") if isinstance(body, dict) else ""
        if not isinstance(raw_path, str) or not raw_path.strip():
            self.send_json(400, {"error": "Percorso mancante."})
            return
        path = os.path.realpath(os.path.expanduser(raw_path.strip()))
        home = os.path.realpath(os.path.expanduser("~"))
        if not (path == home or path.startswith(home + os.sep)):
            self.send_json(403, {"error": "Percorso non consentito."})
            return
        if not os.path.isfile(path):
            self.send_json(404, {"error": "File non trovato."})
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}:
            self.send_json(400, {"error": "Non è un file video."})
            return
        try:
            import_id = adopt_source(path)
        except OSError as exc:
            self.send_json(400, {"error": str(exc) or "Non riesco a collegare il file."})
            return
        name = os.path.basename(path)
        try:
            (IMPORTS / import_id / "title.txt").write_text(name[:180], encoding="utf-8")
        except OSError:
            pass
        self.send_json(
            200,
            {
                "importId": import_id,
                "id": import_id,
                "name": name,
                "media": "/media/" + import_id,
                "duration": probe_duration(path),
            },
        )

    def save_session(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        if not isinstance(body, dict) or body.get("vicecut") != 1:
            self.send_json(400, {"error": "Sessione non valida."})
            return
        write_session(body)
        self.send_json(200, {"ok": True})

    def save_ui_prefs(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        if not isinstance(body, dict):
            self.send_json(400, {"error": "Preferenze non valide."})
            return
        theme = body.get("theme", "dark")
        if theme not in ("light", "dark"):
            self.send_json(400, {"error": "Tema non valido."})
            return
        prefs = read_ui_prefs()
        prefs["theme"] = theme
        bulk = body.get("bulkPublish")
        if isinstance(bulk, dict):
            prefs["bulkPublish"] = {
                "source": bulk.get("source") if bulk.get("source") in ("exports", "folder") else "exports",
                "date": str(bulk.get("date") or "")[:32],
                "time": str(bulk.get("time") or "")[:16],
                "channels": [
                    ch
                    for ch in bulk.get("channels") or []
                    if ch in ("youtube", "tiktok", "instagram", "facebook")
                ],
                "folderLabel": str(bulk.get("folderLabel") or "")[:240],
            }
        write_ui_prefs(prefs)
        self.send_json(200, {"ok": True, "theme": theme})

    def adopt_music_upload(self):
        form = self.read_form()
        if form is None:
            return
        field = field_item(form, "music")
        if field is None or not getattr(field, "filename", None):
            self.send_json(400, {"error": "File musica mancante."})
            return
        workdir = TMP / ("music-up-" + uuid.uuid4().hex[:10])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            saved = save_upload(field, str(workdir), "upload")
            if not saved or not os.path.isfile(saved) or os.path.getsize(saved) == 0:
                self.send_json(400, {"error": "File musica non valido."})
                return
            ext = os.path.splitext(saved)[1].lower()
            if ext not in MUSIC_EXTENSIONS:
                self.send_json(400, {"error": "Non è un file audio."})
                return
            IMPORTS.mkdir(parents=True, exist_ok=True)
            import_id = uuid.uuid4().hex
            folder = IMPORTS / import_id
            folder.mkdir()
            dest = folder / ("music" + (ext or ".mp3"))
            shutil.copy2(saved, dest)
            name = os.path.basename(getattr(field, "filename", "") or "musica.mp3")
            self.send_json(
                200,
                {
                    "importId": import_id,
                    "id": import_id,
                    "name": name,
                    "media": "/music-media/" + import_id,
                    "duration": probe_duration(str(dest)),
                },
            )
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def adopt_music_path(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        raw_path = body.get("path") if isinstance(body, dict) else ""
        if not isinstance(raw_path, str) or not raw_path.strip():
            self.send_json(400, {"error": "Percorso mancante."})
            return
        try:
            payload = _adopt_music_payload(raw_path)
        except FileNotFoundError:
            self.send_json(404, {"error": "File non trovato."})
            return
        except ValueError as exc:
            code = 403 if "non consentito" in str(exc).lower() else 400
            self.send_json(code, {"error": str(exc)})
            return
        except OSError as exc:
            self.send_json(400, {"error": str(exc) or "Non riesco a collegare il file."})
            return
        queue = bool(body.get("queue")) if isinstance(body, dict) else False
        if queue:
            global PENDING_MUSIC
            with PENDING_MUSIC_LOCK:
                PENDING_MUSIC = payload
        self.send_json(200, payload)

    def scenes(self):
        form = self.read_form()
        if form is None:
            return
        workdir = TMP / ("scene-" + uuid.uuid4().hex[:8])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            settings_field = field_item(form, "settings")
            raw = {}
            if settings_field is not None:
                raw = json.loads(settings_field.value or "{}")
            if not isinstance(raw, dict):
                raw = {}
            import_id = ""
            try:
                import_id = clean_import_id(raw.get("importId"))
            except ValueError:
                import_id = ""
            video = save_upload(field_item(form, "video"), str(workdir), "video")
            if video and os.path.getsize(video) == 0:
                video = None
            if not video:
                video = resolve_import(import_id)
            if not video:
                self.send_json(400, {"error": "Scegli prima un video."})
                return
            times = detect_scenes(video)
            self.send_json(200, {"times": times})
        except Exception as exc:
            message = str(exc) or "Non riesco a trovare i cambi scena."
            self.send_json(400, {"error": message})
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def beats(self):
        form = self.read_form()
        if form is None:
            return
        workdir = TMP / ("beat-" + uuid.uuid4().hex[:8])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            settings_field = field_item(form, "settings")
            raw = {}
            if settings_field is not None:
                try:
                    raw = json.loads(settings_field.value or "{}")
                except json.JSONDecodeError:
                    raw = {}
            if not isinstance(raw, dict):
                raw = {}
            music = save_upload(field_item(form, "music"), str(workdir), "music")
            if music and os.path.getsize(music) == 0:
                music = None
            try:
                settings = clean_settings(raw)
            except (ValueError, TypeError) as exc:
                self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
                return
            path = resolve_music_for_settings(settings, music)
            source = "musica" if path else ""
            if not path:
                source = "video"
                import_id = ""
                try:
                    import_id = clean_import_id(raw.get("importId"))
                except ValueError:
                    import_id = ""
                video = save_upload(field_item(form, "video"), str(workdir), "video")
                if video and os.path.getsize(video) == 0:
                    video = None
                path = video or resolve_import(import_id)
            if not path or not os.path.isfile(path):
                self.send_json(400, {"error": "Scegli una musica, oppure un video con audio."})
                return
            if not has_audio(path):
                self.send_json(400, {"error": "Questo file non ha audio da analizzare."})
                return
            times, truncated = detect_beats(path)
            self.send_json(200, {"times": times, "source": source, "truncated": truncated})
        except Exception as exc:
            message = str(exc) or "Non riesco a trovare il ritmo."
            self.send_json(400, {"error": message})
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def silence(self):
        form = self.read_form()
        if form is None:
            return
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti. Non ho cambiato la timeline."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide. Non ho cambiato la timeline."})
            return
        workdir = TMP / ("silence-" + uuid.uuid4().hex[:8])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            clips = settings.get("clips") or [(settings["trimStart"], settings["trimEnd"], 0)]
            pieces, keeps, removed = jumpcut_silence(paths, clips, str(workdir))
            self.send_json(
                200,
                {
                    "clips": [
                        {"start": start, "end": end, "source": source}
                        for start, end, source in pieces
                    ],
                    "keeps": [
                        {"start": round(start, 3), "end": round(end, 3)}
                        for start, end in keeps
                    ],
                    "removed": removed,
                },
            )
        except Exception as exc:
            message = str(exc) or SILENCE_FAIL
            self.send_json(400, {"error": message})
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def reveal(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        target = Path(str(body.get("path") or "")).resolve()
        exports = EXPORTS.resolve()
        if target == exports and target.is_dir():
            open_local_path(target, reveal=False)
            self.send_json(200, {"ok": True})
            return
        if target.parent != exports or not target.is_file():
            self.send_json(400, {"error": "File non valido."})
            return
        open_local_path(target, reveal=True)
        self.send_json(200, {"ok": True})

    CHANNEL_ACCESS_URLS = {
        "youtube": "https://accounts.google.com/",
        "tiktok": "https://www.tiktok.com/login",
        "instagram": "https://www.instagram.com/accounts/login/",
        "facebook": "https://www.facebook.com/login/",
    }
    CHANNEL_LABELS = {
        "youtube": "YouTube",
        "tiktok": "TikTok",
        "instagram": "Instagram",
        "facebook": "Facebook",
    }
    BULK_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    BULK_TIME_RE = re.compile(r"^\d{2}:\d{2}$")

    def channel_login_confirmed(self, channel, probe=False):
        # Login stays in the user's browser. ViceCut never stores cookies or
        # passwords and never reads password stores. Confirmation comes only
        # from the official page URL/title already visible in the browser.
        return inspect_channel_login(channel, probe=probe) == "confirmed"

    def open_channel_login(self, channel):
        url = self.CHANNEL_ACCESS_URLS.get(channel)
        if not url:
            return False
        open_external_url(url)
        return True

    def channel_access(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        channel = str(body.get("channel") or "").strip().lower()
        url = self.CHANNEL_ACCESS_URLS.get(channel)
        if not url:
            self.send_json(400, {"error": "Canale non valido."})
            return
        self.open_channel_login(channel)
        self.send_json(200, {"ok": True, "channel": channel})

    def bulk_publish(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        if not isinstance(body, dict):
            self.send_json(400, {"error": "Richiesta non valida."})
            return
        date_str = str(body.get("date") or "").strip()
        time_str = str(body.get("time") or "").strip()
        if not self.BULK_DATE_RE.match(date_str) or not self.BULK_TIME_RE.match(time_str):
            self.send_json(400, {"error": "Imposta data e ora di pubblicazione.", "uploaded": 0, "posted": 0})
            return
        channels = []
        for raw in body.get("channels") or []:
            channel = str(raw or "").strip().lower()
            if channel in self.CHANNEL_ACCESS_URLS and channel not in channels:
                channels.append(channel)
        if not channels:
            self.send_json(400, {"error": "Scegli almeno un canale.", "uploaded": 0, "posted": 0})
            return
        files = []
        for raw in body.get("files") or []:
            name = str(raw or "").strip()
            if name:
                files.append(name[:240])
        schedule = date_str + "T" + time_str
        if not bulk_automation_supported():
            for channel in channels:
                self.open_channel_login(channel)
                probe = {
                    "youtube": "https://studio.youtube.com/",
                    "tiktok": "https://www.tiktok.com/tiktokstudio/upload",
                    "instagram": "https://www.instagram.com/create/select/",
                    "facebook": "https://www.facebook.com/reels/create",
                }.get(channel)
                if probe:
                    open_external_url(probe)
            labels = [self.CHANNEL_LABELS.get(channel, channel) for channel in channels]
            self.send_json(
                200,
                {
                    "ok": False,
                    "started": False,
                    "needsAccess": True,
                    "loginConfirmed": False,
                    "channels": channels,
                    "needsAccessChannels": channels,
                    "date": date_str,
                    "time": time_str,
                    "schedule": schedule,
                    "fileCount": len(files),
                    "uploaded": 0,
                    "posted": 0,
                    "message": (
                        "Su questo sistema ViceCut apre le pagine ufficiali di "
                        + ", ".join(labels)
                        + " nel browser. Accedi tu, poi carica e programma i video a mano. "
                        + "ViceCut non salva password né cookie e non controlla il browser senza gli strumenti del Mac. "
                        + "Programmazione richiesta: "
                        + date_str
                        + " ore "
                        + time_str
                        + ". Nessun video è stato caricato."
                    ),
                },
            )
            return
        needs_access = [
            channel
            for channel in channels
            if not self.channel_login_confirmed(channel, probe=True)
        ]
        if needs_access:
            for channel in needs_access:
                self.open_channel_login(channel)
            labels = [self.CHANNEL_LABELS.get(channel, channel) for channel in needs_access]
            self.send_json(
                200,
                {
                    "ok": False,
                    "started": True,
                    "needsAccess": True,
                    "loginConfirmed": False,
                    "channels": channels,
                    "needsAccessChannels": needs_access,
                    "date": date_str,
                    "time": time_str,
                    "schedule": schedule,
                    "fileCount": len(files),
                    "uploaded": 0,
                    "posted": 0,
                    "message": (
                        "Accesso richiesto per "
                        + ", ".join(labels)
                        + ". Accedi nel browser, poi riprova. "
                        + "Programmazione: "
                        + date_str
                        + " ore "
                        + time_str
                        + ". Nessun video è stato caricato."
                    ),
                },
            )
            return
        resolved = resolve_bulk_export_files(files)
        if not resolved:
            self.send_json(
                400,
                {
                    "ok": False,
                    "started": False,
                    "needsAccess": False,
                    "uploaded": 0,
                    "posted": 0,
                    "error": "Nessun video esportato da pubblicare.",
                },
            )
            return
        state = bulk_get_state()
        if state.get("running"):
            self.send_json(
                409,
                {
                    "ok": False,
                    "started": False,
                    "uploaded": state.get("uploaded") or 0,
                    "posted": 0,
                    "error": "Una pubblicazione programmata è già in corso.",
                },
            )
            return
        worker = threading.Thread(
            target=run_bulk_publish_job,
            args=(date_str, time_str, channels, resolved),
            daemon=True,
        )
        worker.start()
        self.send_json(
            200,
            {
                "ok": True,
                "started": True,
                "needsAccess": False,
                "loginConfirmed": True,
                "channels": channels,
                "date": date_str,
                "time": time_str,
                "schedule": schedule,
                "fileCount": len(resolved),
                "uploaded": 0,
                "posted": 0,
                "message": (
                    "Pubblicazione programmata avviata per "
                    + date_str
                    + " ore "
                    + time_str
                    + " su "
                    + ", ".join(self.CHANNEL_LABELS.get(channel, channel) for channel in channels)
                    + "."
                ),
            },
        )

    def export(self):
        ctype, _ = cgi.parse_header(self.headers.get("Content-Type", ""))
        if ctype != "multipart/form-data":
            self.send_json(400, {"error": "Manca il video."})
            return
        length = int(self.headers.get("Content-Length") or 0)
        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                "CONTENT_LENGTH": str(length),
            },
        )
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
            return
        try:
            find_ffmpeg()
        except RuntimeError as exc:
            self.send_json(500, {"error": str(exc)})
            return

        job_id = uuid.uuid4().hex[:12]
        workdir = TMP / job_id
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            logo_upload = save_upload(field_item(form, "logo"), str(workdir), "logo")
            music_upload = save_upload(field_item(form, "music"), str(workdir), "music")
            logo_path = logo_upload
            if not logo_path and settings["useDefaultLogo"]:
                logo_path = default_logo_path()
            music_path = resolve_music_for_settings(settings, music_upload)
            if settings.get("musicClips"):
                music_path = None
            if not logo_path:
                logo_path = None
            missing = export_needed_files(
                settings,
                paths,
                logo_path,
                music_path,
                logo_upload=bool(logo_upload),
                music_upload=bool(music_upload),
            )
            if missing:
                shutil.rmtree(workdir, ignore_errors=True)
                self.send_json(400, {"error": missing_files_message(missing), "missing": missing})
                return
        except ValueError as exc:
            shutil.rmtree(workdir, ignore_errors=True)
            self.send_json(400, {"error": str(exc)})
            return

        job = {
            "state": "running",
            "percent": 0,
            "message": "Elaborazione in corso.",
            "output": str(EXPORTS.resolve()),
            "error": None,
        }
        with JOBS_LOCK:
            JOBS[job_id] = job
        threading.Thread(
            target=run_export,
            args=(job_id, paths, logo_path, music_path, settings, str(workdir)),
            daemon=True,
        ).start()
        self.send_json(200, {"id": job_id})

    def read_form(self):
        ctype, _ = cgi.parse_header(self.headers.get("Content-Type", ""))
        if ctype != "multipart/form-data":
            self.send_json(400, {"error": "Manca il video."})
            return None
        length = int(self.headers.get("Content-Length") or 0)
        return cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                "CONTENT_LENGTH": str(length),
            },
        )

    def sources_from_form(self, form, settings, workdir):
        video_path = save_upload(field_item(form, "video"), workdir, "video")
        if video_path and os.path.getsize(video_path) == 0:
            video_path = None
        if not video_path:
            video_path = resolve_import(settings.get("importId"))
        if not video_path:
            raise ValueError("Scegli prima un video.")
        paths = [video_path]
        imports = settings.get("angleImports") or []
        needed = 0
        for clip in settings.get("clips") or []:
            needed = max(needed, clip_parts(clip)[2])
        for index in range(1, max(needed, len(imports)) + 1):
            uploaded = save_upload(field_item(form, "angle{0}".format(index)), workdir, "angle{0}".format(index))
            if uploaded and os.path.getsize(uploaded) == 0:
                uploaded = None
            if not uploaded and index - 1 < len(imports):
                uploaded = resolve_import(imports[index - 1])
            paths.append(uploaded)
        return paths

    def transcribe(self):
        form = self.read_form()
        if form is None:
            return
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
            return
        workdir = TMP / ("speech-" + uuid.uuid4().hex[:12])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            clips = settings.get("clips") or [(settings["trimStart"], settings["trimEnd"], 0)]
            cues = transcribe_sequence(paths, clips, str(workdir))
        except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.send_json(400, {"error": str(exc) or "Sottotitoli non riusciti."})
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.send_json(200, {"captions": cues})

    def transcribe_whisper(self):
        form = self.read_form()
        if form is None:
            return
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
            return
        workdir = TMP / ("whisper-" + uuid.uuid4().hex[:12])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            clips = settings.get("clips") or [(settings["trimStart"], settings["trimEnd"], 0)]
            cues = transcribe_sequence_whisper(paths, clips, str(workdir))
        except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.send_json(400, {"error": str(exc) or "Whisper non riuscito."})
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.send_json(200, {"captions": cues})

    def export_check(self):
        ctype, _ = cgi.parse_header(self.headers.get("Content-Type", ""))
        settings = {}
        paths = []
        logo_path = None
        music_path = None
        logo_upload = False
        music_upload = False
        workdir = None
        try:
            if ctype == "multipart/form-data":
                form = self.read_form()
                if form is None:
                    return
                settings_field = field_item(form, "settings")
                if settings_field is None:
                    self.send_json(400, {"error": "Impostazioni mancanti."})
                    return
                settings = clean_settings(json.loads(settings_field.value))
                workdir = TMP / ("check-" + uuid.uuid4().hex[:12])
                workdir.mkdir(parents=True, exist_ok=True)
                paths = self.sources_from_form(form, settings, str(workdir))
                logo_saved = save_upload(field_item(form, "logo"), str(workdir), "logo")
                music_saved = save_upload(field_item(form, "music"), str(workdir), "music")
                logo_upload = bool(logo_saved)
                music_upload = bool(music_saved)
                logo_path = logo_saved
                if not logo_path and settings.get("useDefaultLogo"):
                    logo_path = default_logo_path()
                music_path = resolve_music_for_settings(settings, music_saved)
            else:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(body, dict):
                    raise ValueError("Richiesta non valida.")
                settings = clean_settings(body)
                import_id = settings.get("importId") or body.get("importId") or ""
                video = resolve_import(import_id) if import_id else None
                paths = [video] if video else []
                if body.get("videoMissing"):
                    paths = []
                if settings.get("useDefaultLogo"):
                    logo_path = default_logo_path()
                if body.get("logoMissing"):
                    settings["useDefaultLogo"] = True
                    logo_path = str(TMP / "vicecut-missing-logo-check.png")
                music_path = resolve_music_for_settings(settings, None)
                if body.get("musicMissing"):
                    settings["useDefaultMusic"] = True
                    music_path = str(TMP / "vicecut-missing-music-check.mp3")
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Richiesta non valida."})
            return
        finally:
            if workdir:
                shutil.rmtree(workdir, ignore_errors=True)
        missing = export_needed_files(
            settings,
            paths,
            logo_path,
            music_path,
            logo_upload=logo_upload,
            music_upload=music_upload,
        )
        self.send_json(
            200,
            {
                "ok": not missing,
                "missing": missing,
                "error": missing_files_message(missing),
            },
        )

    def export_xml(self):
        form = self.read_form()
        if form is None:
            return
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
            return
        workdir = TMP / ("xml-" + uuid.uuid4().hex[:12])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            clips = settings.get("clips") or [(settings["trimStart"], settings["trimEnd"], 0)]
            EXPORTS.mkdir(parents=True, exist_ok=True)
            stem = clean_name(settings["outputName"])[:-4]
            stable = publish_sources(paths, EXPORTS / (stem + "-media"))
            xml_path = EXPORTS / (stem + ".xml")
            write_xmeml(xml_path, stem, clips, stable, settings["speed"])
            if settings.get("captions"):
                write_srt(EXPORTS / (stem + ".srt"), settings["captions"], settings["speed"])
        except (ValueError, RuntimeError) as exc:
            self.send_json(400, {"error": str(exc) or "XML non riuscito."})
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.send_json(200, {"path": str(xml_path.resolve())})

    def export_otio(self):
        form = self.read_form()
        if form is None:
            return
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
            return
        workdir = TMP / ("otio-" + uuid.uuid4().hex[:12])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            clips = settings.get("clips") or [(settings["trimStart"], settings["trimEnd"], 0)]
            EXPORTS.mkdir(parents=True, exist_ok=True)
            stem = clean_name(settings["outputName"])[:-4]
            stable = publish_sources(paths, EXPORTS / (stem + "-media"))
            otio_path = EXPORTS / (stem + ".otio")
            write_otio(otio_path, stem, clips, stable, settings["speed"])
            if settings.get("captions"):
                write_srt(EXPORTS / (stem + ".srt"), settings["captions"], settings["speed"])
        except (ValueError, RuntimeError) as exc:
            self.send_json(400, {"error": str(exc) or "OTIO non riuscito."})
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.send_json(200, {"path": str(otio_path.resolve())})

    def export_edl(self):
        form = self.read_form()
        if form is None:
            return
        settings_field = field_item(form, "settings")
        if settings_field is None:
            self.send_json(400, {"error": "Impostazioni mancanti."})
            return
        try:
            settings = clean_settings(json.loads(settings_field.value))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc) or "Impostazioni non valide."})
            return
        workdir = TMP / ("edl-" + uuid.uuid4().hex[:12])
        workdir.mkdir(parents=True, exist_ok=True)
        try:
            paths = self.sources_from_form(form, settings, str(workdir))
            clips = settings.get("clips") or [(settings["trimStart"], settings["trimEnd"], 0)]
            EXPORTS.mkdir(parents=True, exist_ok=True)
            stem = clean_name(settings["outputName"])[:-4]
            stable = publish_sources(paths, EXPORTS / (stem + "-media"))
            edl_path = EXPORTS / (stem + ".edl")
            write_edl(edl_path, stem, clips, stable, settings["speed"])
            if settings.get("captions"):
                write_srt(EXPORTS / (stem + ".srt"), settings["captions"], settings["speed"])
        except (ValueError, RuntimeError) as exc:
            self.send_json(400, {"error": str(exc) or "EDL non riuscito."})
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.send_json(200, {"path": str(edl_path.resolve())})

    def import_xml(self):
        form = self.read_form()
        if form is None:
            return
        field = field_item(form, "xml")
        if field is None or not getattr(field, "filename", None):
            self.send_json(400, {"error": "Scegli un file XML."})
            return
        workdir = TMP / ("xml-in-" + uuid.uuid4().hex[:12])
        workdir.mkdir(parents=True, exist_ok=True)
        xml_path = save_upload(field, str(workdir), "scambio")
        try:
            files, clips = parse_xmeml(xml_path)
            angles = []
            for path in files:
                import_id = adopt_source(path)
                angles.append(
                    {
                        "id": import_id,
                        "name": os.path.basename(path),
                        "media": "/media/" + import_id,
                        "duration": probe_duration(path),
                    }
                )
        except (ValueError, OSError) as exc:
            self.send_json(400, {"error": str(exc) or "XML non valido."})
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        self.send_json(
            200,
            {
                "angles": angles,
                "clips": [
                    {"start": start, "end": end, "source": source}
                    for start, end, source in clips
                ],
            },
        )


def bind_server(port):
    last = None
    for candidate in range(port, port + 20):
        try:
            return ThreadingHTTPServer(("127.0.0.1", candidate), Handler), candidate
        except OSError as exc:
            last = exc
    raise SystemExit("Nessuna porta libera a partire da {0}: {1}".format(port, last))


def main():
    args = sys.argv[1:]
    no_browser = "--no-browser" in args
    port = 8765
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    if "--render-test" in args:
        dest = str(TMP / "title-test.png")
        TMP.mkdir(parents=True, exist_ok=True)
        render_title_png(dest, "NightInVice àèé", 640, 360, 0.08, 0.7, 0.08)
        print(dest)
        return
    EXPORTS.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    IMPORTS.mkdir(parents=True, exist_ok=True)
    load_boot_music_queue()
    httpd, port = bind_server(port)
    url = "http://127.0.0.1:{0}".format(port)
    print("ViceCut in ascolto su {0}".format(url), flush=True)
    if not no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nChiuso.")
        httpd.server_close()


if __name__ == "__main__":
    main()

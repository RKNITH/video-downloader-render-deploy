"""
VideoSnap — Production server (Render / local)
───────────────────────────────────────────────
- Videos stream directly to user's browser (no server storage)
- ffmpeg auto-detected from imageio-ffmpeg (no system install needed)
- Cookies loaded from COOKIES_PATH env var (set as Secret File on Render)
- Port read from PORT env var (Render sets this automatically)
"""

import io
import os
import re
import tempfile
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
import yt_dlp

app = Flask(__name__)

SUPPORTED_HOSTS = [
    "youtube.com", "youtu.be",
    "facebook.com", "fb.watch",
    "instagram.com",
    "twitter.com", "x.com",
    "tiktok.com",
    "vimeo.com",
    "dailymotion.com",
    "reddit.com",
]

MAX_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB cap

QUALITY_FORMATS = {
    "best":  "best[ext=mp4]/best",
    "720":   "best[height<=720][ext=mp4]/best[height<=720]/bestvideo[height<=720]+bestaudio",
    "480":   "best[height<=480][ext=mp4]/best[height<=480]/bestvideo[height<=480]+bestaudio",
    "360":   "best[height<=360][ext=mp4]/best[height<=360]/bestvideo[height<=360]+bestaudio",
    "audio": "bestaudio[ext=m4a]/bestaudio/best",
}


def is_url_supported(url: str) -> bool:
    return any(host in url.lower() for host in SUPPORTED_HOSTS)


def get_ffmpeg_location() -> str | None:
    """Find ffmpeg: imageio-ffmpeg → venv → PATH."""
    import shutil
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return str(Path(exe).parent)
    except Exception:
        pass
    venv_root = Path(os.environ.get("VIRTUAL_ENV", ""))
    if venv_root.exists():
        bin_dir = "Scripts" if os.name == "nt" else "bin"
        candidate = venv_root / bin_dir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if candidate.exists():
            return str(candidate.parent)
    return None if shutil.which("ffmpeg") else None


def get_cookie_file() -> str | None:
    """
    Load cookies path from env var COOKIES_PATH.
    On Render: set as a Secret File at /etc/secrets/cookies.txt
    and add env var COOKIES_PATH=/etc/secrets/cookies.txt
    Locally: just put cookies.txt in project root.
    """
    # 1. Explicit env var (Render Secret File)
    env_path = os.environ.get("COOKIES_PATH", "")
    if env_path and Path(env_path).exists():
        return env_path
    # 2. cookies.txt in project root (local dev)
    local = Path(__file__).parent / "cookies.txt"
    if local.exists():
        return str(local)
    return None


FFMPEG_LOCATION = get_ffmpeg_location()
COOKIE_FILE     = get_cookie_file()


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html", server_mode="streaming")


@app.route("/api/info", methods=["POST"])
def get_info():
    data = request.get_json(silent=True) or {}
    url  = (data.get("url") or "").strip()
    if not url:
        return jsonify(error="URL is required."), 400
    if not is_url_supported(url):
        return jsonify(error="This URL is not from a supported platform."), 422

    ydl_opts = {
        "quiet":         True,
        "no_warnings":   True,
        "skip_download": True,
        "noplaylist":    True,
    }
    if COOKIE_FILE:
        ydl_opts["cookiefile"] = COOKIE_FILE

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        duration = info.get("duration", 0)
        m, s = divmod(int(duration), 60)
        return jsonify(
            title=info.get("title", "Unknown"),
            thumbnail=info.get("thumbnail", ""),
            uploader=info.get("uploader", ""),
            duration=f"{m}:{s:02d}",
            platform=info.get("extractor_key", ""),
        )
    except Exception as e:
        return jsonify(error=f"Could not fetch info: {str(e).split(chr(10))[0]}"), 422


@app.route("/api/stream-download", methods=["POST"])
def stream_download():
    data    = request.get_json(silent=True) or {}
    url     = (data.get("url") or "").strip()
    quality = (data.get("quality") or "best").strip().lower()

    if quality not in QUALITY_FORMATS:
        quality = "best"
    if not url:
        return jsonify(error="URL is required."), 400
    if not is_url_supported(url):
        return jsonify(error="Unsupported platform."), 422

    tmpdir_obj = tempfile.TemporaryDirectory()
    tmpdir     = tmpdir_obj.name

    try:
        out_tmpl = os.path.join(tmpdir, "%(title).80s.%(ext)s")

        ydl_opts = {
            "outtmpl":     out_tmpl,
            "noplaylist":  True,
            "quiet":       True,
            "no_warnings": True,
            "format":      QUALITY_FORMATS[quality],
            "http_headers": {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                )
            },
        }

        if FFMPEG_LOCATION:
            ydl_opts["ffmpeg_location"] = FFMPEG_LOCATION

        if COOKIE_FILE:
            ydl_opts["cookiefile"] = COOKIE_FILE

        if quality == "audio":
            ydl_opts["postprocessors"] = [{
                "key":              "FFmpegExtractAudio",
                "preferredcodec":   "mp3",
                "preferredquality": "192",
            }]

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)

        files = sorted(
            [p for p in Path(tmpdir).iterdir()
             if p.is_file() and p.suffix not in (".part", ".ytdl", ".tmp")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

        if not files:
            tmpdir_obj.cleanup()
            return jsonify(error="Download finished but file not found. Try a different quality."), 500

        filepath  = files[0]
        safe_name = re.sub(r'[\\/*?:"<>|]', "_", filepath.name)

        file_bytes = filepath.read_bytes()
        tmpdir_obj.cleanup()

        if len(file_bytes) > MAX_BYTES:
            return jsonify(error="File is too large (>2 GB)."), 413

        buf = io.BytesIO(file_bytes)
        buf.seek(0)

        ext      = filepath.suffix.lower().lstrip(".")
        mime_map = {
            "mp4":  "video/mp4",
            "webm": "video/webm",
            "mkv":  "video/x-matroska",
            "mp3":  "audio/mpeg",
            "m4a":  "audio/mp4",
            "ogg":  "audio/ogg",
            "opus": "audio/opus",
        }
        mime = mime_map.get(ext, "application/octet-stream")

        return send_file(buf, mimetype=mime, as_attachment=True, download_name=safe_name)

    except yt_dlp.utils.DownloadError as e:
        try: tmpdir_obj.cleanup()
        except Exception: pass
        msg = re.sub(r'\x1b\[[0-9;]*m', '', str(e)).split("\n")[0]
        if "sign in" in msg.lower() or "bot" in msg.lower():
            msg = "YouTube is blocking this server. Please add cookies.txt to bypass this. See README."
        elif "codec" in msg.lower() or "postprocess" in msg.lower() or "ffmpeg" in msg.lower():
            msg = "Could not process this format. Try 'Best' quality instead."
        return jsonify(error=msg), 422
    except Exception as e:
        try: tmpdir_obj.cleanup()
        except Exception: pass
        return jsonify(error=str(e)), 500


if __name__ == "__main__":
    print(f"\n🎬 VideoSnap")
    print(f"   ffmpeg  : {'found at ' + FFMPEG_LOCATION if FFMPEG_LOCATION else 'not found'}")
    print(f"   cookies : {COOKIE_FILE or 'not set (bot errors possible on YouTube)'}")
    print(f"   running : http://localhost:{os.environ.get('PORT', 5000)}\n")
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)

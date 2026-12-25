"""
AZRTUBE - Akis Linki Motoru (reklamsiz HTML5 oynatma)

Bu sunucu, YouTube embed yerine dogrudan akis (stream) linkini cozer:
  tarayici  ->  GET /api/stream/{video_id}  ->  yt-dlp ile mp4/m3u8 URL
  tarayici  ->  <video src="...">           ->  reklam yok, dogrudan medya

Calistirma:
  pip install -r requirements.txt
  python server.py
  Sonra: http://localhost:8765

Notlar:
- Kisisel kullanim icindir. Telifli iceriklerin haklari sahiplerine aittir.
- Googlevideo akis linkleri yaklasik 6 saat gecerli ve IP'ye baglidir;
  bu yuzden sunucuyu videoyu izleyecegin makinede calistir.
- YouTube bazi videolarda 403/format hatasi verebilir. O durumda on yuz
  otomatik olarak YouTube Embed'e duser. Gerekirse tarayicidan disa
  aktarilan cookies.txt dosyasini bu klasore koy (otomatik kullanilir).
"""

import os
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

try:
    import yt_dlp
except ImportError:  # pragma: no cover
    yt_dlp = None

# PyInstaller ile paketlendiginde exe'nin yanindaki index.html kullanilir
# (build-sidecar.mjs onu sidecar/server/ altina kopyalar).
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
COOKIES_FILE = os.environ.get("YT_COOKIES", str(BASE_DIR / "cookies.txt"))

app = FastAPI(title="AZRTUBE Akis Linki Motoru", version="1.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Akis linkleri kisa omurludur; sonucu 4 dakika onbellekte tut.
_cache: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 240


def _cache_get(key: str):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    _cache.pop(key, None)
    return None


def _cache_set(key: str, value: dict):
    _cache[key] = (time.time(), value)
    return value


def _ydl(extra: dict | None = None) -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        # Android istemcisi genelde tek-dosya (ses+görüntü) mp4 verir ve
        # SABR/po-token sorununa takilmaz. Olmazsa web istemcisine düşer.
        "extractor_args": {
            "youtube": {"player_client": ["android_vr", "android", "web"]}
        },
    }
    if Path(COOKIES_FILE).is_file():
        opts["cookiefile"] = COOKIES_FILE
    if extra:
        opts.update(extra)
    return opts


def _require_ytdlp():
    if yt_dlp is None:
        raise HTTPException(
            status_code=503,
            detail="yt-dlp kurulu degil: pip install -r requirements.txt calistir",
        )


def fmt_views(n) -> str:
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return ""
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M views"
    if n >= 1_000:
        return f"{n / 1e3:.1f}K views"
    return f"{n} views" if n else ""


def fmt_sec(s) -> str:
    try:
        s = int(s or 0)
    except (TypeError, ValueError):
        return "HD"
    if s <= 0:
        return "HD"
    h, m, sc = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{sc:02d}" if h else f"{m}:{sc:02d}"


def _map_entry(e: dict) -> dict | None:
    vid = e.get("id") or ""
    if not vid or len(vid) != 11 or not e.get("title"):
        return None
    return {
        "id": vid,
        "title": e.get("title") or "Video",
        "channel": e.get("channel") or e.get("uploader") or "YouTube",
        "channelAvatar": e.get("uploader_avatar") or e.get("channel_avatar") or "",
        "cat": "Trending",
        "views": fmt_views(e.get("view_count")),
        "age": e.get("upload_date") or "",
        "duration": fmt_sec(e.get("duration")),
        "sec": int(e.get("duration") or 480),
        "likes": int(e.get("like_count") or 0),
    }


def _extract(url: str, extra: dict | None = None) -> dict:
    _require_ytdlp()
    with yt_dlp.YoutubeDL(_ydl(extra)) as ydl:
        return ydl.extract_info(url, download=False)


def _pick_stream(info: dict) -> dict:
    """Tek dosya (ses+görüntü) mp4 tercih et; yoksa HLS (m3u8) dondur."""
    formats = [f for f in (info.get("formats") or []) if f.get("url")]
    combined = [
        f for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") not in (None, "none")
    ]

    def score(f):
        is_mp4 = 1 if f.get("ext") == "mp4" else 0
        is_avc = 1 if str(f.get("vcodec") or "").startswith("avc1") else 0
        height = int(f.get("height") or 0)
        big_penalty = 1 if height > 1080 else 0  # 4K tek dosya hem agir hem yavas
        return (is_mp4, is_avc, -big_penalty, height, float(f.get("tbr") or 0))

    if combined:
        best = max(combined, key=score)
        return {
            "url": best["url"],
            "protocol": "mp4",
            "format": best.get("format_id") or "",
            "ext": best.get("ext") or "mp4",
            "height": best.get("height"),
            "tbr": best.get("tbr"),
        }

    hls = [f for f in formats if "m3u8" in str(f.get("protocol") or "")]
    if hls:
        best = hls[-1]
        return {
            "url": best["url"],
            "protocol": "hls",
            "format": best.get("format_id") or "",
            "ext": "m3u8",
            "height": best.get("height"),
            "tbr": best.get("tbr"),
        }

    if info.get("url"):
        url = info["url"]
        return {
            "url": url,
            "protocol": "hls" if ".m3u8" in url else "mp4",
            "format": "",
            "ext": info.get("ext") or "",
            "height": info.get("height"),
            "tbr": info.get("tbr"),
        }

    raise HTTPException(status_code=502, detail="Bu video icin oynatilabilir akis bulunamadi")


# --------------------------------------------------------------------------- #
# Sayfa + saglik
# --------------------------------------------------------------------------- #
@app.get("/")
def home():
    if INDEX_FILE.is_file():
        return FileResponse(INDEX_FILE, media_type="text/html")
    return JSONResponse({"app": "AZRTUBE Akis Linki Motoru", "detail": "index.html bulunamadi"})


@app.get("/api/health")
def health():
    version = getattr(yt_dlp, "version", None).__version__ if yt_dlp else None
    return {
        "ok": yt_dlp is not None,
        "service": "AZRTUBE Akis Linki Motoru",
        "yt_dlp": version,
        "cookies": Path(COOKIES_FILE).is_file(),
    }


# --------------------------------------------------------------------------- #
# Arama / trend / video bilgisi
# --------------------------------------------------------------------------- #
@app.get("/api/search")
def search(q: str = Query(..., min_length=1), limit: int = 24):
    key = f"search:{q}:{limit}"
    if hit := _cache_get(key):
        return hit
    try:
        info = _extract(f"ytsearch{limit}:{q}", {"extract_flat": True})
    except HTTPException:
        raise
    except Exception as exc:  # yt-dlp hatalari kullaniciya JSON olarak doner
        raise HTTPException(status_code=502, detail=f"Arama basarisiz: {exc}") from exc
    items = [m for m in (_map_entry(e) for e in (info.get("entries") or [])) if m]
    return _cache_set(key, {"items": items, "source": "AZR Local Engine (yt-dlp)"})


@app.get("/api/trending")
def trending(region: str = "US"):
    q = "trending" if region in ("", "US") else f"trending {region}"
    return search(q=q, limit=24)


@app.get("/api/video/{vid}")
def video_info(vid: str):
    if hit := _cache_get(f"video:{vid}"):
        return hit
    try:
        info = _extract(f"https://www.youtube.com/watch?v={vid}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Video alinamadi: {exc}") from exc
    payload = {
        "id": vid,
        "title": info.get("title") or "",
        "channel": info.get("uploader") or info.get("channel") or "YouTube",
        "channelAvatar": info.get("uploader_avatar") or "",
        "views": fmt_views(info.get("view_count")),
        "view_count": info.get("view_count") or 0,
        "age": info.get("upload_date") or "",
        "duration": fmt_sec(info.get("duration")),
        "sec": int(info.get("duration") or 0),
        "likes": info.get("like_count") or 0,
        "dislikes": info.get("dislike_count") or 0,
        "description": (info.get("description") or "")[:500],
        "formats": [
            {
                "format_id": f.get("format_id"),
                "ext": f.get("ext"),
                "height": f.get("height"),
                "protocol": f.get("protocol"),
                "has_audio": f.get("acodec") not in (None, "none"),
                "has_video": f.get("vcodec") not in (None, "none"),
            }
            for f in (info.get("formats") or [])
            if f.get("url")
        ],
    }
    return _cache_set(f"video:{vid}", payload)


# --------------------------------------------------------------------------- #
# AKIS LINKI (asıl iş): dogrudan mp4 / m3u8 coz
# --------------------------------------------------------------------------- #
@app.get("/api/stream/{vid}")
def stream(vid: str):
    if hit := _cache_get(f"stream:{vid}"):
        return hit
    try:
        info = _extract(
            f"https://www.youtube.com/watch?v={vid}",
            {"format": "best[ext=mp4][vcodec^=avc1][acodec!=none]/best[ext=mp4][acodec!=none]/best[acodec!=none]/best"},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Akis cozulemedi: {exc}") from exc
    picked = _pick_stream(info)
    payload = {
        "id": vid,
        "title": info.get("title") or "",
        "channel": info.get("uploader") or "",
        **picked,
    }
    return _cache_set(f"stream:{vid}", payload)


@app.get("/api/play/{vid}")
def play(vid: str):
    """Akis linkine 307 yonlendirir. <video src> veya baska uygulama icin."""
    data = stream(vid)
    return RedirectResponse(url=data["url"], status_code=307)


# --------------------------------------------------------------------------- #
# Yorumlar + SponsorBlock (reklam segmentlerini on yuzden once cek)
# --------------------------------------------------------------------------- #
@app.get("/api/comments/{vid}")
def comments(vid: str):
    try:
        info = _extract(
            f"https://www.youtube.com/watch?v={vid}",
            {
                "getcomments": True,
                "extractor_args": {
                    "youtube": {
                        "player_client": ["android_vr", "android", "web"],
                        "max_comments": ["25"],
                    }
                },
            },
        )
    except Exception as exc:
        return {"comments": [], "error": str(exc)}
    cmts = [
        {
            "author": c.get("author") or "User",
            "avatar": c.get("author_thumbnail") or "",
            "text": c.get("text") or "",
            "time": c.get("time_text") or "",
            "likes": c.get("like_count") or 0,
        }
        for c in (info.get("comments") or [])
    ]
    return {"comments": cmts}


@app.get("/api/sponsorblock/{vid}")
def sponsorblock(vid: str):
    import urllib.request

    url = f"https://sponsor.ajay.app/api/skipSegments?videoID={vid}"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 (sabit host)
            import json

            return JSONResponse(json.loads(resp.read().decode("utf-8")))
    except Exception as exc:
        return JSONResponse({"segments": [], "error": str(exc)})


# --------------------------------------------------------------------------- #
# On yuzdeki "Download server.py" butonlari icin
# --------------------------------------------------------------------------- #
@app.get("/api/download/server.py")
def download_server():
    return FileResponse(Path(__file__), media_type="text/x-python", filename="server.py")


@app.get("/api/download/requirements.txt")
def download_requirements():
    req = BASE_DIR / "requirements.txt"
    if req.is_file():
        return FileResponse(req, media_type="text/plain", filename="requirements.txt")
    return JSONResponse(
        {"content": "fastapi>=0.115\nuvicorn[standard]>=0.30\nyt-dlp>=2025.1.15\n"},
        media_type="text/plain",
    )


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    print(f"AZRTUBE Akis Linki Motoru: http://localhost:{port}  (kapatmak icin Ctrl+C)")
    uvicorn.run(app, host=host, port=port)

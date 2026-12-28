"""
AZRTUBE - Akis Linki Motoru (reklamsiz HTML5 oynatma)

Bu sunucu, YouTube embed yerine dogrudan akis (stream) linkini cozer:
  tarayici  ->  GET /api/stream/{video_id}  ->  yt-dlp ile mp4/m3u8 URL
  tarayici  ->  GET /api/proxy/{video_id}   ->  ayni-kaynakli (Range) medya proxysi
  tarayici  ->  <video src="/api/proxy/..."> -> reklam yok, dogrudan medya

Ek endpoint'ler:
  /api/search?q=...        YouTube axtarisi (yt-dlp, ehtiyat Invidious)
  /api/trending?region=AZ  Trend videolar (Invidious)
  /api/feed?region=AZ      Trend + en yeni paylasilanlar
  /api/channel/{id}        Kanal profili + videolari (@handle, UC..., ad)
  /api/video/{id}          Video melumati + oneriler
  /api/comments/{id}       YouTube serhleri
  /api/sponsorblock/{id}   SponsorBlock segmentleri

Calistirma:
  pip install -r requirements.txt
  python server.py
  Sonra: http://localhost:8765
"""

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse

# yt-dlp agir bir paketdir; ilk istifadeye qeder yuklemeyi gecikdiririk ki,
# server daha tez acilsin (health/feed Invidious ile derhal cavab verir).
yt_dlp = None


def _ytdlp():
    global yt_dlp
    if yt_dlp is None:
        try:
            import yt_dlp as mod  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover
            raise HTTPException(
                status_code=503,
                detail="yt-dlp kurulu degil: pip install -r requirements.txt calistir",
            ) from exc
        yt_dlp = mod
    return yt_dlp

# PyInstaller ile paketlendiginde exe'nin yanindaki index.html kullanilir
# (build-sidecar.mjs onu sidecar/server/ altina kopyalar).
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
COOKIES_FILE = os.environ.get("YT_COOKIES", str(BASE_DIR / "cookies.txt"))

# Acik CORS'lu Invidious aynasi: metadata (feed/kanal/oneriler) ve istemci
# tarafi DASH oynatma icin kullanilir. yt-dlp calismazsa ehtiyatdir.
INVIDIOUS_BASES = [
    b.rstrip("/")
    for b in os.environ.get(
        "AZR_INVIDIOUS", "https://yt.chocolatemoo53.com"
    ).split(",")
    if b.strip()
]

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

app = FastAPI(title="AZRTUBE Akis Linki Motoru", version="1.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Range", "Accept-Ranges", "Content-Length"],
)

# Akis linkleri kisa omurludur; sonucu 4-10 dakika onbellekte tut.
_cache: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 240
META_TTL = 600
STREAM_TTL = 1800

# Eyni video ucun eyni anda gelen sorgulari (video + Range proxy) birlesdiririk.
_locks_guard = threading.Lock()
_resolve_locks: dict[str, threading.Lock] = {}


def _key_lock(key: str) -> threading.Lock:
    with _locks_guard:
        lock = _resolve_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _resolve_locks[key] = lock
        return lock


def _cache_get(key: str):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < hit[1].get("_ttl", CACHE_TTL):
        return dict(hit[1])
    _cache.pop(key, None)
    return None


def _cache_set(key: str, value: dict, ttl: int | None = None):
    data = dict(value)
    if ttl is not None:
        data["_ttl"] = ttl
    _cache[key] = (time.time(), data)
    return value


def _cache_drop(key: str):
    _cache.pop(key, None)


def _ydl(extra: dict | None = None) -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        # "android" tek-dosya mp4 dondurur ve imza/po-token sorununa en az takilan
        # istemcidir. "android_vr" bazi videolarda 403 verdigi icin kullanilmaz.
        "extractor_args": {
            "youtube": {"player_client": ["android", "tv", "web"]}
        },
    }
    if Path(COOKIES_FILE).is_file():
        opts["cookiefile"] = COOKIES_FILE
    if extra:
        opts.update(extra)
    return opts


_FLAT_OPTS = {
    "extract_flat": True,
    "extractor_args": {"youtube": {"player_skip": ["webpage", "configs"]}},
}


def _require_ytdlp():
    return _ytdlp()


# --------------------------------------------------------------------------- #
# Invidious yardimcilari (metadata / ehtiyat)
# --------------------------------------------------------------------------- #
def _strip_html(text: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", text or "")
    text = re.sub(r"(?i)</(p|div|li|h[1-6])>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return unescape(text).strip()


def _inv_get(path: str, timeout: float = 10):
    for attempt in range(2):
        for base in INVIDIOUS_BASES:
            try:
                req = urllib.request.Request(
                    base + path,
                    headers={"User-Agent": UA, "Accept": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                    raw = resp.read().decode("utf-8")
                return json.loads(raw)
            except Exception:
                continue
        if attempt == 0:
            time.sleep(0.4)
    return None


def fmt_views(n) -> str:
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return ""
    if n >= 1_000_000_000:
        return f"{n / 1e9:.1f}B views"
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M views"
    if n >= 1_000:
        return f"{n / 1e3:.1f}K views"
    return f"{n} views" if n else ""


def fmt_subs(n) -> str:
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return ""
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M subscribers"
    if n >= 1_000:
        return f"{n / 1e3:.1f}K subscribers"
    return f"{n} subscribers" if n else ""


def fmt_sec(s) -> str:
    try:
        s = int(s or 0)
    except (TypeError, ValueError):
        return "HD"
    if s <= 0:
        return "HD"
    h, m, sc = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{sc:02d}" if h else f"{m}:{sc:02d}"


def _https(url) -> str:
    url = str(url or "")
    if url.startswith("http://"):
        return "https://" + url[7:]
    if url.startswith("//"):
        return "https:" + url
    return url


def _thumb_avatar(thumbs) -> str:
    if not isinstance(thumbs, list) or not thumbs:
        return ""
    # Invidious authorThumbnails: [{url,width,height}] - orta boyu sec
    t = thumbs[len(thumbs) // 2] if len(thumbs) > 1 else thumbs[0]
    return _https(t.get("url") or "")


def _inv_video(e: dict) -> dict | None:
    vid = e.get("videoId") or ""
    if not vid or len(vid) != 11 or not e.get("title"):
        return None
    live = bool(e.get("liveNow") or e.get("isLive"))
    length = int(e.get("lengthSeconds") or 0)
    return {
        "id": vid,
        "title": e.get("title") or "Video",
        "channel": e.get("author") or "AZRTUBE",
        "channelId": e.get("authorId") or "",
        "channelAvatar": _thumb_avatar(e.get("authorThumbnails")),
        "cat": "Trending",
        "views": (
            "LIVE" if live else (fmt_views(e.get("viewCount")) or (e.get("viewCountText") or ""))
        ),
        "age": e.get("publishedText") or (e.get("published") or ""),
        "duration": "LIVE" if live else fmt_sec(length),
        "sec": length,
        "isLive": live,
        "likes": 0,
    }


def _map_entry(e: dict) -> dict | None:
    vid = e.get("id") or ""
    if not vid or len(vid) != 11 or not e.get("title"):
        return None
    return {
        "id": vid,
        "title": e.get("title") or "Video",
        "channel": e.get("channel") or e.get("uploader") or "AZRTUBE",
        "channelId": e.get("channel_id") or e.get("channelId") or "",
        "channelHandle": e.get("uploader_id") or "",
        "channelAvatar": _https(e.get("uploader_avatar") or e.get("channel_avatar") or ""),
        "cat": "Trending",
        "views": fmt_views(e.get("view_count")),
        "age": e.get("upload_date") or "",
        "duration": fmt_sec(e.get("duration")),
        "sec": int(e.get("duration") or 0),
        "isLive": e.get("live_status") in ("is_live", "is_upcoming"),
        "likes": int(e.get("like_count") or 0),
    }


def _extract(url: str, extra: dict | None = None) -> dict:
    mod = _require_ytdlp()
    with mod.YoutubeDL(_ydl(extra)) as ydl:
        return ydl.extract_info(url, download=False)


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
    version = getattr(getattr(yt_dlp, "version", None), "__version__", None)
    return {
        "ok": True,
        "engine": True,
        "yt_dlp": version,
        "cookies": Path(COOKIES_FILE).is_file(),
        "service": "AZRTUBE Akis Linki Motoru",
        "version": "1.3.0",
    }


# --------------------------------------------------------------------------- #
# Arama / trend / canli akis / video bilgisi / kanal
# --------------------------------------------------------------------------- #
def _inv_search(q: str, typ: str, timeout: float = 8) -> list:
    inv = _inv_get(f"/api/v1/search?q={urllib.parse.quote(q)}&type={typ}", timeout=timeout)
    return inv if isinstance(inv, list) else []


def _inv_channel_cards(channels: list) -> list[dict]:
    out = []
    for c in channels[:6]:
        if isinstance(c, dict) and c.get("authorId"):
            out.append(
                {
                    "id": c.get("authorId"),
                    "name": c.get("author") or "Channel",
                    "handle": c.get("channelHandle") or "",
                    "subs": fmt_subs(c.get("subCount")),
                    "videoCount": c.get("videoCount") or 0,
                    "avatar": _thumb_avatar(c.get("authorThumbnails")),
                    "description": (c.get("description") or "")[:160],
                }
            )
    return out


@app.get("/api/search")
def search(q: str = Query(..., min_length=1), limit: int = 24):
    q = q.strip()
    limit = max(1, min(int(limit or 24), 50))
    key = f"search:{q.lower()}:{limit}"
    if hit := _cache_get(key):
        return hit

    # Invidious eyni anda video + kanal axtarisini qaytarir (~1 san); yt-dlp yalniz ehtiyatdir.
    with ThreadPoolExecutor(max_workers=2) as ex:
        fv = ex.submit(_inv_search, q, "video", 8)
        fc = ex.submit(_inv_search, q, "channel", 8)
        try:
            inv_videos = fv.result()
        except Exception:
            inv_videos = []
        try:
            inv_channels = fc.result()
        except Exception:
            inv_channels = []

    items = [m for m in (_inv_video(e) for e in inv_videos) if m][:limit]
    source = "invidious" if items else ""
    ch_items = _inv_channel_cards(inv_channels)

    if not items:
        try:
            info = _extract(f"ytsearch{limit}:{q}", dict(_FLAT_OPTS, playlistend=limit))
            items = [m for m in (_map_entry(e) for e in (info.get("entries") or [])) if m]
            if items:
                source = "yt-dlp"
        except Exception as exc:
            if not ch_items:
                raise HTTPException(status_code=502, detail=f"Arama basarisiz: {exc}") from exc

    return _cache_set(
        key,
        {"items": items, "channels": ch_items, "source": source or "none"},
        ttl=300,
    )


def _fetch_trending(region: str, limit: int) -> list[dict]:
    inv = _inv_get(f"/api/v1/trending?region={region}", timeout=8)
    items: list[dict] = []
    if isinstance(inv, list):
        items = [m for m in (_inv_video(e) for e in inv) if m][:limit]
    if not items:
        try:
            q = "trending" if region in ("US", "AZ", "") else f"trending {region}"
            info = _extract(f"ytsearch{limit}:{q}", dict(_FLAT_OPTS, playlistend=limit))
            items = [m for m in (_map_entry(e) for e in (info.get("entries") or [])) if m]
        except Exception:
            items = []
    return items


@app.get("/api/trending")
def trending(region: str = "AZ", limit: int = 24):
    region = (region or "AZ").upper()[:2]
    key = f"trending:{region}:{limit}"
    if hit := _cache_get(key):
        return hit
    items = _fetch_trending(region, limit)
    return _cache_set(key, {"items": items, "region": region, "source": "invidious+yt-dlp"}, ttl=300)


@app.get("/api/feed")
def feed(region: str = "AZ", q: str = "", limit: int = 36):
    """Ana sayfa akisi: trend + en yeni paylasilan videolar (paralel)."""
    region = (region or "AZ").upper()[:2]
    key = f"feed:{region}:{q.lower()}:{limit}"
    if hit := _cache_get(key):
        return hit
    latest_path = (
        f"/api/v1/search?q={urllib.parse.quote(q or 'news')}&type=video&sort_by=upload_date"
    )
    with ThreadPoolExecutor(max_workers=2) as ex:
        ft = ex.submit(_fetch_trending, region, limit)
        fl = ex.submit(_inv_get, latest_path, 8)
        try:
            trend = ft.result()
        except Exception:
            trend = []
        try:
            inv = fl.result()
        except Exception:
            inv = None

    merged: dict[str, dict] = {}
    for v in trend:
        merged[v["id"]] = dict(v, cat="Trending")
    latest: list[dict] = []
    if isinstance(inv, list):
        latest = [m for m in (_inv_video(e) for e in inv) if m]
    if not latest:
        try:
            term = q or "today"
            info = _extract(f"ytsearch24:{term}", dict(_FLAT_OPTS, playlistend=24))
            latest = [m for m in (_map_entry(e) for e in (info.get("entries") or [])) if m]
        except Exception:
            latest = []
    for v in latest:
        v = dict(v, cat="Trending", age=v.get("age") or "New")
        merged.setdefault(v["id"], v)

    items = list(merged.values())[:limit]
    return _cache_set(
        key,
        {"items": items, "trending": trend[:16], "latest": latest[:16], "region": region},
        ttl=240,
    )


@app.get("/api/channel/{cid}")
def channel(cid: str, limit: int = 30):
    cid = cid.strip()
    limit = max(1, min(int(limit or 30), 60))
    key = f"channel:{cid.lower()}:{limit}"
    if hit := _cache_get(key):
        return hit

    resolved = cid if cid.startswith("UC") and len(cid) == 24 else ""
    info = None
    if not resolved:
        q = cid.lstrip("@").strip()
        found = _inv_get(f"/api/v1/search?q={urllib.parse.quote(q)}&type=channel", timeout=8)
        if isinstance(found, list) and found:
            first = found[0]
            resolved = first.get("authorId") or resolved
            if not resolved:
                info = first

    yt_url = (
        f"https://www.youtube.com/channel/{resolved}/videos"
        if resolved
        else f"https://www.youtube.com/{cid if cid.startswith('@') else '@' + cid.lstrip('@')}/videos"
    )
    videos: list[dict] = []
    yt_meta: dict = {}
    # Kanal melumati (Invidious) + videolar (yt-dlp) eyni anda yuklenir.
    with ThreadPoolExecutor(max_workers=2) as ex:
        fi = ex.submit(_inv_get, f"/api/v1/channels/{resolved}", 8) if resolved else None
        fy = ex.submit(_extract, yt_url, dict(_FLAT_OPTS, playlistend=limit))
        try:
            yinfo = fy.result() or {}
        except Exception:
            yinfo = {}
        try:
            inv_info = fi.result() if fi else None
        except Exception:
            inv_info = None
    if isinstance(inv_info, dict) and inv_info.get("author"):
        info = inv_info
    if yinfo:
        yt_meta = yinfo
        resolved = resolved or yinfo.get("channel_id") or ""
        videos = [m for m in (_map_entry(e) for e in (yinfo.get("entries") or [])) if m]

    if resolved and not info:
        info = _inv_get(f"/api/v1/channels/{resolved}", timeout=8)

    if not videos and resolved:
        vids = _inv_get(f"/api/v1/channels/{resolved}/videos?page=1", timeout=8)
        if isinstance(vids, dict):
            videos = [m for m in (_inv_video(e) for e in (vids.get("videos") or [])) if m][:limit]
    if not videos and info:
        videos = [m for m in (_inv_video(e) for e in (info.get("latestVideos") or [])) if m][:limit]

    if not info and not videos:
        raise HTTPException(status_code=404, detail="Kanal tapilmadi")

    info = info or {}
    name = info.get("author") or yt_meta.get("channel") or yt_meta.get("uploader") or cid.lstrip("@")
    for v in videos:
        v["channel"] = v.get("channel") or name
        v["channelId"] = v.get("channelId") or resolved

    thumbs = info.get("authorThumbnails") or []
    banners = info.get("authorBanners") or []
    subs_count = info.get("subCount") or yt_meta.get("channel_follower_count") or 0
    payload = {
        "id": resolved or info.get("authorId") or "",
        "name": name,
        "handle": info.get("channelHandle") or yt_meta.get("uploader_id") or "",
        "avatar": _thumb_avatar(thumbs) or _thumb_avatar(yt_meta.get("thumbnails")),
        "banner": _thumb_avatar(banners),
        "subs": fmt_subs(subs_count),
        "subsCount": int(subs_count or 0),
        "totalViews": info.get("totalViews") or 0,
        "joined": info.get("joined") or "",
        "description": info.get("description") or yt_meta.get("description") or "",
        "videos": videos,
        "source": "invidious+yt-dlp",
    }
    return _cache_set(key, payload, ttl=META_TTL)


@app.get("/api/video/{vid}")
def video_info(vid: str):
    if hit := _cache_get(f"video:{vid}"):
        return hit
    inv = _inv_get(f"/api/v1/videos/{vid}", timeout=12)
    if isinstance(inv, dict) and inv.get("title"):
        recs = [m for m in (_inv_video(e) for e in (inv.get("recommendedVideos") or [])) if m]
        payload = {
            "id": vid,
            "title": inv.get("title") or "",
            "channel": inv.get("author") or "AZRTUBE",
            "channelId": inv.get("authorId") or "",
            "channelAvatar": _thumb_avatar(inv.get("authorThumbnails")),
            "channelSubs": inv.get("subCountText") or "",
            "views": (
                "LIVE" if inv.get("liveNow") else fmt_views(inv.get("viewCount"))
            ),
            "view_count": int(inv.get("viewCount") or 0),
            "age": inv.get("publishedText") or "",
            "duration": "LIVE" if inv.get("liveNow") else fmt_sec(inv.get("lengthSeconds")),
            "sec": int(inv.get("lengthSeconds") or 0),
            "likes": int(inv.get("likeCount") or 0),
            "dislikes": int(inv.get("dislikeCount") or 0),
            "isLive": bool(inv.get("liveNow")),
            "description": (
                inv.get("description")
                or _strip_html(inv.get("descriptionHtml") or "")
            )[:4000],
            "recommended": recs,
            "hls_invidious_local": True,
        }
        return _cache_set(f"video:{vid}", payload, ttl=META_TTL)

    try:
        info = _extract(
            f"https://www.youtube.com/watch?v={vid}",
            {"extractor_args": {"youtube": {"player_client": ["tv_simply", "mweb"]}}},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Video alinamadi: {exc}") from exc
    payload = {
        "id": vid,
        "title": info.get("title") or "",
        "channel": info.get("uploader") or info.get("channel") or "AZRTUBE",
        "channelId": info.get("channel_id") or "",
        "channelAvatar": info.get("uploader_avatar") or "",
        "channelSubs": fmt_subs(info.get("channel_follower_count")),
        "views": fmt_views(info.get("view_count")),
        "view_count": info.get("view_count") or 0,
        "age": info.get("upload_date") or "",
        "duration": fmt_sec(info.get("duration")),
        "sec": int(info.get("duration") or 0),
        "likes": info.get("like_count") or 0,
        "dislikes": info.get("dislike_count") or 0,
        "isLive": info.get("live_status") in ("is_live", "is_upcoming"),
        "description": (info.get("description") or "")[:2000],
        "recommended": [],
        "hls_invidious_local": True,
    }
    return _cache_set(f"video:{vid}", payload, ttl=META_TTL)


# --------------------------------------------------------------------------- #
# AKIS LINKI (asil is): dogrudan mp4 / m3u8 coz + ayni-kaynak proxy
# --------------------------------------------------------------------------- #
def _pick_stream(info: dict) -> dict:
    """Tek dosya (ses+goruntu) mp4 tercih et; yoksa HLS (m3u8) dondur."""
    formats = [f for f in (info.get("formats") or []) if f.get("url")]
    combined = [
        f for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") not in (None, "none")
    ]
    # Oncecelikli (progressive) http(s) mp4'lar tercih edilir; HLS (m3u8) yalnizca
    # progressive tapilmadisa secilir (proxy HLS variantlarini cozemez).
    progressive = [
        f for f in combined
        if str(f.get("protocol") or "") in ("", "http", "https")
        and ".m3u8" not in str(f.get("url") or "")
    ]
    if progressive:
        combined = progressive

    def score(f):
        is_mp4 = 1 if f.get("ext") == "mp4" else 0
        is_avc = 1 if str(f.get("vcodec") or "").startswith("avc1") else 0
        height = int(f.get("height") or 0)
        big_penalty = 1 if height > 1080 else 0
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
            "headers": best.get("http_headers") or info.get("http_headers") or {},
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
            "headers": best.get("http_headers") or info.get("http_headers") or {},
        }

    if info.get("url"):
        url = info["url"]
        return {
            "url": url,
            "protocol": "hls" if ".m3u8" in url else "mp4",
            "format": info.get("format_id") or "",
            "ext": info.get("ext") or "",
            "height": info.get("height"),
            "tbr": info.get("tbr"),
            "headers": info.get("http_headers") or {},
        }

    raise HTTPException(status_code=502, detail="Bu video icin oynatilabilir akis bulunamadi")


# Yalniz tv_simply (ve ehtiyatda mweb/tv) oynadila bilen birlesik mp4 qaytarir.
# (android_vr suretlidir, amma URL-i "bytes=0-" acik araliqda 403 verir.)
# Her namized URL 2 baytliq acik-araliq Range ile yoxlanilir.
_STREAM_CLIENTS = [
    ["tv_simply"],
    ["mweb"],
    ["tv"],
]
_STREAM_FORMAT = (
    "best[protocol^=https][ext=mp4][vcodec^=avc1][acodec!=none]"
    "/best[ext=mp4][vcodec^=avc1][acodec!=none]"
    "/best[ext=mp4][acodec!=none]/best[acodec!=none]/best"
)


def _make_stream_payload(vid: str, info: dict) -> dict:
    picked = _pick_stream(info)
    headers = picked.pop("headers", {}) or {}
    return {
        "id": vid,
        "title": info.get("title") or "",
        "channel": info.get("uploader") or info.get("channel") or "",
        "channelId": info.get("channel_id") or "",
        "duration": int(info.get("duration") or 0),
        "_headers": headers,
        **picked,
    }


def _attempt_stream(vid: str, clients: list[str]) -> dict | None:
    info = _extract(
        f"https://www.youtube.com/watch?v={vid}",
        {
            "format": _STREAM_FORMAT,
            "extractor_args": {"youtube": {"player_client": clients}},
        },
    )
    if not info or not (info.get("formats") or info.get("url")):
        return None
    return _make_stream_payload(vid, info)


def _stream_url_ok(payload: dict) -> bool:
    """URL-in həqiqətən oynadığını 2 baytlıq Range sorğusu ilə yoxlayır (403-ləri tez tutur)."""
    if payload.get("protocol") != "mp4":
        return True
    headers = {
        k: v
        for k, v in (payload.get("_headers") or {}).items()
        if k.lower()
        not in ("host", "content-length", "range", "accept-encoding", "connection")
    }
    if not any(k.lower() == "user-agent" for k in headers):
        headers["User-Agent"] = UA
    headers["Range"] = "bytes=0-"
    try:
        req = urllib.request.Request(payload["url"], headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310
            return getattr(resp, "status", 200) in (200, 206) and len(resp.read(2)) == 2
    except Exception:
        return False


def _resolve_stream(vid: str) -> dict:
    key = f"stream:{vid}"
    if hit := _cache_get(key):
        return hit
    with _key_lock(key):
        if hit := _cache_get(key):
            return hit
        winner = None
        hls_backup = None
        errors: list = []
        for clients in _STREAM_CLIENTS:
            try:
                cand = _attempt_stream(vid, clients)
            except Exception as exc:
                errors.append(exc)
                continue
            if not cand:
                continue
            if _stream_url_ok(cand):
                winner = cand
                break
            if cand.get("protocol") != "mp4" and hls_backup is None:
                hls_backup = cand
            errors.append(f"{clients[0]} URL islemedi")
        result = winner or hls_backup
        if not result:
            detail = (
                f"Akis cozulemedi: {errors[0]}" if errors else "Akis cozulemedi"
            )
            raise HTTPException(status_code=502, detail=detail)
        _cache_set(key, result, ttl=STREAM_TTL)
        return result


def _public_stream(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if not k.startswith("_")}


@app.get("/api/stream/{vid}")
def stream(vid: str):
    return _public_stream(_resolve_stream(vid))


@app.get("/api/play/{vid}")
def play(vid: str):
    """Akis linkine 307 yonlendirir. <video src> veya baska uygulama icin."""
    data = _resolve_stream(vid)
    return RedirectResponse(url=data["url"], status_code=307)


@app.api_route("/api/proxy/{vid}", methods=["GET", "HEAD"])
def proxy(vid: str, request: Request):
    """Ayni-kaynakli medya proxysi: Range destekler, Web Audio FX ve mobil icin."""
    range_hdr = request.headers.get("range")
    last_err = "upstream error"
    for attempt in range(2):
        if attempt:
            _cache_drop(f"stream:{vid}")
        data = _resolve_stream(vid)
        headers = {
            k: v
            for k, v in (data.get("_headers") or {}).items()
            if k.lower()
            not in ("host", "content-length", "range", "accept-encoding", "connection")
        }
        if "User-Agent" not in headers and "user-agent" not in {k.lower() for k in headers}:
            headers["User-Agent"] = UA
        if range_hdr:
            headers["Range"] = range_hdr
        req = urllib.request.Request(data["url"], headers=headers)
        try:
            upstream = urllib.request.urlopen(req, timeout=40)  # noqa: S310
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP {exc.code}"
            continue
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            continue

        status = getattr(upstream, "status", 200) or 200
        out_headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
        for h in ("Content-Type", "Content-Length", "Content-Range", "Last-Modified", "ETag"):
            val = upstream.headers.get(h)
            if val:
                out_headers[h] = val
        if "Content-Type" not in out_headers:
            out_headers["Content-Type"] = "video/mp4" if data.get("protocol") == "mp4" else "application/octet-stream"
        if not out_headers.get("Content-Length") and not out_headers.get("Content-Range"):
            out_headers["Accept-Ranges"] = "none"

        if request.method == "HEAD":
            upstream.close()
            return StreamingResponse(iter(()), status_code=status, headers=out_headers)

        def iter_chunks(resp=upstream):
            try:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                try:
                    resp.close()
                except Exception:
                    pass

        return StreamingResponse(iter_chunks(), status_code=status, headers=out_headers)
    raise HTTPException(status_code=502, detail=f"Akis proxysi basarisiz: {last_err}")


# --------------------------------------------------------------------------- #
# Yorumlar + SponsorBlock
# --------------------------------------------------------------------------- #
def _inv_comments(vid: str, sort: str = "top"):
    sort_by = "new" if sort == "new" else "top"
    j = _inv_get(f"/api/v1/comments/{vid}?sort_by={sort_by}", timeout=10)
    if not isinstance(j, dict) or not j.get("comments"):
        return None
    out = []
    for c in j.get("comments") or []:
        replies_raw = c.get("replies")
        replies_raw = replies_raw if isinstance(replies_raw, list) else []
        out.append(
            {
                "id": c.get("commentId") or "",
                "author": c.get("author") or "User",
                "avatar": c.get("authorThumbnail") or "",
                "text": c.get("content") or "",
                "time": c.get("publishedText") or "",
                "likes": c.get("likeCount") or 0,
                "replies": [
                    {
                        "author": r.get("author") or "User",
                        "text": r.get("content") or "",
                        "likes": r.get("likeCount") or 0,
                    }
                    for r in replies_raw
                    if isinstance(r, dict)
                ],
            }
        )
    return {"comments": out, "count": j.get("commentCount") or 0, "source": "invidious"}


@app.get("/api/comments/{vid}")
def comments(vid: str, sort: str = "top"):
    if not vid:
        return {"comments": []}
    try:
        inv = _inv_comments(vid, sort)
        if inv:
            return inv
    except Exception:
        pass
    try:
        info = _extract(
            f"https://www.youtube.com/watch?v={vid}",
            {
                "getcomments": True,
                "extractor_args": {
                    "youtube": {
                        "player_client": ["tv_simply", "mweb"],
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
            "replies": [],
        }
        for c in (info.get("comments") or [])
    ]
    return {"comments": cmts, "count": len(cmts), "source": "yt-dlp"}


@app.get("/api/sponsorblock/{vid}")
def sponsorblock(vid: str):
    url = f"https://sponsor.ajay.app/api/skipSegments?videoID={vid}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310 (sabit host)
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

"""Market data sources for Derte Intelligence. Only real, verifiable sources:

* YouTube Data API v3 (API key, YOUTUBE_API_KEY): public search results, public video and
  channel statistics. Quota-tracked (search = 100 units, list calls = 1 unit).
* Wikimedia Pageviews REST API (no key): monthly article views as a public-interest/demand
  signal with history (trend + seasonality).
* YouTube Analytics API v2 (OAuth, read-only scopes): metrics of the user's own videos.

Google Trends has no generally available public API; it is reported as an unavailable source
(no scraping). Every lookup is cached in `market_cache`; missing sources are reported, never
filled with invented numbers.
"""
from __future__ import annotations

import os
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

import requests

from ..db import dumps, loads, now_iso

UA = "DerteVideos/0.4 (market intelligence; https://videos.derteapp.com) python-requests"
YT = "https://www.googleapis.com/youtube/v3"
YTA = "https://youtubeanalytics.googleapis.com/v2/reports"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/yt-analytics.readonly"]
MONETARY_SCOPE = "https://www.googleapis.com/auth/yt-analytics-monetary.readonly"
UNITS = {"search": 100, "videos": 1, "channels": 1, "playlistItems": 1}


class SourceUnavailable(Exception):
    pass


def daily_quota() -> int:
    return int(os.environ.get("DV_YOUTUBE_DAILY_QUOTA", "8000"))


def _iso_in(hours: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")


class Cache:
    def __init__(self, db):
        self.db = db

    def get(self, key: str):
        r = self.db.one("SELECT data_json, expires_at, fetched_at FROM market_cache WHERE key=?", (key,))
        if r and r["expires_at"] > now_iso():
            return loads(r["data_json"]), r["fetched_at"]
        return None, None

    def put(self, key: str, source: str, data, ttl_h: float) -> None:
        self.db.execute("INSERT INTO market_cache(key, source, data_json, fetched_at, expires_at) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(key) DO UPDATE SET data_json=excluded.data_json, fetched_at=excluded.fetched_at, "
                        "expires_at=excluded.expires_at", (key, source, dumps(data), now_iso(), _iso_in(ttl_h)))


class YouTubeData:
    """Public YouTube Data API v3 client with caching and a daily quota guard."""

    def __init__(self, api_key: str, db, session: requests.Session | None = None):
        self.key, self.db = api_key, db
        self.cache = Cache(db)
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = UA
        self.units_used = 0

    def _spend(self, endpoint: str) -> None:
        cost = UNITS[endpoint]
        day = now_iso()[:10]
        with self.db.tx() as c:
            c.execute("INSERT INTO api_quota(source, day, units) VALUES ('youtube', ?, 0) ON CONFLICT DO NOTHING", (day,))
            used = c.execute("SELECT units FROM api_quota WHERE source='youtube' AND day=?", (day,)).fetchone()[0]
            if used + cost > daily_quota():
                raise SourceUnavailable(f"cuota diaria de YouTube Data API agotada ({used}/{daily_quota()} unidades)")
            c.execute("UPDATE api_quota SET units=units+? WHERE source='youtube' AND day=?", (cost, day))
        self.units_used += cost

    def _get(self, endpoint: str, params: dict, ttl_h: float):
        key = f"yt:{endpoint}:{urllib.parse.urlencode(sorted(params.items()))}"
        hit, _ = self.cache.get(key)
        if hit is not None:
            return hit
        self._spend(endpoint)
        r = self.s.get(f"{YT}/{endpoint}", params={**params, "key": self.key}, timeout=25)
        if r.status_code == 403 and "quota" in r.text.lower():
            raise SourceUnavailable("YouTube Data API: cuota del proyecto agotada")
        if r.status_code >= 400:
            msg = (r.json().get("error", {}) or {}).get("message", "") if r.headers.get("content-type", "").startswith("application/json") else ""
            raise SourceUnavailable(f"YouTube Data API {r.status_code}: {msg[:160]}")
        data = r.json()
        self.cache.put(key, "youtube", data, ttl_h)
        return data

    def search(self, q: str, *, lang: str, region: str, max_results: int = 25, order: str = "relevance") -> dict:
        d = self._get("search", {"part": "snippet", "q": q, "type": "video", "maxResults": max_results, "order": order,
                                 "relevanceLanguage": lang, "regionCode": region, "videoDuration": "any"}, ttl_h=24)
        return {"total_results": (d.get("pageInfo") or {}).get("totalResults"),
                "ids": [i["id"]["videoId"] for i in d.get("items", []) if i.get("id", {}).get("videoId")]}

    def videos(self, ids: list[str]) -> list[dict]:
        out = []
        for i in range(0, len(ids), 50):
            d = self._get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50])}, ttl_h=12)
            for v in d.get("items", []):
                st, sn = v.get("statistics", {}), v.get("snippet", {})
                out.append({"id": v["id"], "title": sn.get("title", ""), "channel_id": sn.get("channelId"),
                            "channel_title": sn.get("channelTitle", ""), "published_at": sn.get("publishedAt"),
                            "language": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage"),
                            "views": int(st["viewCount"]) if "viewCount" in st else None,
                            "likes": int(st["likeCount"]) if "likeCount" in st else None,
                            "comments": int(st["commentCount"]) if "commentCount" in st else None,
                            "duration_s": iso_duration(v.get("contentDetails", {}).get("duration", "")),
                            "url": f"https://www.youtube.com/watch?v={v['id']}"})
        return out

    def channels(self, ids: list[str]) -> dict[str, dict]:
        out = {}
        ids = [i for i in dict.fromkeys(ids) if i]
        for i in range(0, len(ids), 50):
            d = self._get("channels", {"part": "statistics,snippet,contentDetails", "id": ",".join(ids[i:i + 50])}, ttl_h=48)
            for ch in d.get("items", []):
                st = ch.get("statistics", {})
                out[ch["id"]] = {"title": ch.get("snippet", {}).get("title", ""),
                                 "subscribers": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
                                 "videos": int(st.get("videoCount", 0)), "views": int(st.get("viewCount", 0)),
                                 "uploads": ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")}
        return out

    def recent_uploads(self, uploads_playlist: str, n: int = 20) -> list[str]:
        d = self._get("playlistItems", {"part": "contentDetails", "playlistId": uploads_playlist, "maxResults": min(50, n)}, ttl_h=12)
        return [i["contentDetails"]["videoId"] for i in d.get("items", [])]

    def video_stats_live(self, vid: str) -> dict | None:
        """Uncached single-video statistics (for follow-up snapshots)."""
        self._spend("videos")
        r = self.s.get(f"{YT}/videos", params={"part": "statistics,snippet", "id": vid, "key": self.key}, timeout=25)
        if r.status_code >= 400:
            raise SourceUnavailable(f"YouTube Data API {r.status_code}")
        items = r.json().get("items", [])
        if not items:
            return None
        st, sn = items[0].get("statistics", {}), items[0].get("snippet", {})
        return {"views": int(st.get("viewCount", 0)), "likes": int(st["likeCount"]) if "likeCount" in st else None,
                "comments": int(st["commentCount"]) if "commentCount" in st else None,
                "published_at": sn.get("publishedAt"), "channel_id": sn.get("channelId"), "title": sn.get("title")}


def iso_duration(s: str) -> int | None:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


class Wikimedia:
    """Monthly pageviews of the most relevant Wikipedia article(s) — public interest over time."""

    def __init__(self, db, session: requests.Session | None = None):
        self.cache = Cache(db)
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = UA

    def find_article(self, query: str, lang: str) -> str | None:
        key = f"wiki:search:{lang}:{query.lower()}"
        hit, _ = self.cache.get(key)
        if hit is not None:
            return hit.get("title")
        r = self.s.get(f"https://{lang}.wikipedia.org/w/api.php", params={"action": "query", "list": "search", "srsearch": query,
                                                                            "srlimit": 1, "format": "json"}, timeout=20)
        r.raise_for_status()
        res = r.json().get("query", {}).get("search", [])
        title = res[0]["title"] if res else None
        self.cache.put(key, "wikimedia", {"title": title}, 24 * 7)
        return title

    def monthly_views(self, title: str, lang: str, months: int = 36) -> list[dict]:
        end = datetime.now(timezone.utc).replace(day=1) - timedelta(days=1)
        start = (end - timedelta(days=31 * months)).replace(day=1)
        art = urllib.parse.quote(title.replace(" ", "_"), safe="")
        key = f"wiki:pv:{lang}:{art}:{start:%Y%m}:{end:%Y%m}"
        hit, _ = self.cache.get(key)
        if hit is not None:
            return hit
        url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{lang}.wikipedia/all-access/user/"
               f"{art}/monthly/{start:%Y%m}0100/{end:%Y%m%d}00")
        r = self.s.get(url, timeout=20)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        series = [{"month": i["timestamp"][:6], "views": i["views"]} for i in r.json().get("items", [])]
        self.cache.put(key, "wikimedia", series, 24 * 7)
        return series


class YouTubeAnalytics:
    """Read-only analytics of the authorised channel (OAuth refresh token)."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, session: requests.Session | None = None):
        self.cid, self.secret, self.refresh = client_id, client_secret, refresh_token
        self.s = session or requests.Session()
        self._token = None

    def token(self) -> str:
        if not self._token:
            r = self.s.post(TOKEN_URL, data={"client_id": self.cid, "client_secret": self.secret, "refresh_token": self.refresh,
                                             "grant_type": "refresh_token"}, timeout=20)
            if r.status_code >= 400:
                raise SourceUnavailable("YouTube Analytics: autorización caducada o revocada; vuelve a conectar el canal")
            self._token = r.json()["access_token"]
        return self._token

    def report(self, video_id: str, start: str, end: str, metrics: str, dimensions: str | None = None) -> dict:
        p = {"ids": "channel==MINE", "startDate": start, "endDate": end, "metrics": metrics, "filters": f"video=={video_id}"}
        if dimensions:
            p["dimensions"] = dimensions
        r = self.s.get(YTA, params=p, headers={"Authorization": f"Bearer {self.token()}"}, timeout=25)
        if r.status_code >= 400:
            raise SourceUnavailable(f"YouTube Analytics {r.status_code}")
        d = r.json()
        cols = [h["name"] for h in d.get("columnHeaders", [])]
        return {"columns": cols, "rows": d.get("rows", [])}

    def video_metrics(self, video_id: str, published: str, monetary: bool) -> dict:
        start = published[:10]
        end = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        base = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,likes,comments,shares"
        out: dict = {}
        t = self.report(video_id, start, end, base)
        if t["rows"]:
            out.update(dict(zip(t["columns"], t["rows"][0])))
        try:
            ts = self.report(video_id, start, end, "views,estimatedMinutesWatched", "insightTrafficSourceType")
            out["traffic_sources"] = {r[0]: {"views": r[1], "minutes": r[2]} for r in ts["rows"]}
        except SourceUnavailable:
            pass
        try:
            rt = self.report(video_id, start, end, "audienceWatchRatio", "elapsedVideoTimeRatio")
            out["retention_curve"] = [[r[0], r[1]] for r in rt["rows"]]
        except SourceUnavailable:
            pass
        if monetary:
            try:
                m = self.report(video_id, start, end, "estimatedRevenue,playbackBasedCpm")
                if m["rows"]:
                    out.update(dict(zip(m["columns"], m["rows"][0])))
            except SourceUnavailable:
                out["revenue_note"] = "sin permiso monetario o canal no monetizado"
        out["not_available_via_api"] = ["impressions", "impressionsClickThroughRate"]
        return out


def oauth_config() -> tuple[str, str, str] | None:
    cid, sec = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", ""), os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "")
    redirect = os.environ.get("GOOGLE_OAUTH_REDIRECT_URI", "")
    return (cid, sec, redirect) if cid and sec and redirect else None


def auth_url(state: str, monetary: bool) -> str:
    cid, _, redirect = oauth_config()
    scopes = SCOPES + ([MONETARY_SCOPE] if monetary else [])
    return AUTH_URL + "?" + urllib.parse.urlencode({"client_id": cid, "redirect_uri": redirect, "response_type": "code",
                                                    "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent",
                                                    "include_granted_scopes": "true", "state": state})


def exchange_code(code: str, session: requests.Session | None = None) -> dict:
    cid, sec, redirect = oauth_config()
    r = (session or requests).post(TOKEN_URL, data={"code": code, "client_id": cid, "client_secret": sec, "redirect_uri": redirect,
                                                   "grant_type": "authorization_code"}, timeout=20)
    if r.status_code >= 400:
        raise SourceUnavailable("Google rechazó la autorización")
    return r.json()


def parse_video_id(s: str) -> str | None:
    s = (s or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})", s)
    return m.group(1) if m else None


# Tests replace this to inject offline doubles (never used by production code paths).
SOURCE_FACTORY = None


def build(db, creds) -> dict:
    if SOURCE_FACTORY:
        return SOURCE_FACTORY(db, creds)
    return {"youtube": YouTubeData(creds.get("youtube"), db) if creds.has("youtube") else None, "wikimedia": Wikimedia(db)}

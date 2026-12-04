"""External media sources with documented APIs and verifiable licences.

Every candidate carries a normalised licence and flags; only licences that
allow commercial use AND modification are accepted (no NC, no ND).
Status: implemented against each public API; not verified live from the build
environment (no outbound network). Envato Elements has no public download API:
see `EnvatoElements` (import + acquisition queue only).
"""
from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import requests

UA = "DerteVideos/0.2 (https://github.com/; contacto: admin@dertevideos.local) python-requests"


@dataclass
class Candidate:
    provider: str
    provider_asset_id: str
    kind: str                 # video | image | music | sfx
    title: str
    description: str
    download_url: str
    preview_url: str = ""
    page_url: str = ""
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    license: str = "unknown"
    license_url: str = ""
    attribution: str = ""
    commercial_ok: bool = False
    requires_attribution: bool = False
    tags: list[str] = field(default_factory=list)
    cost_usd: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def normalise_license(short: str, url: str = "") -> tuple[str, bool, bool]:
    """Return (licence id, usable_commercially_with_modification, requires_attribution)."""
    s = f"{short} {url}".lower()
    if re.search(r"(?:^|[-\s/])nc(?:[-\s/.]|$)|non-?commercial", s):
        return ("cc-nc", False, True)
    if re.search(r"(?:^|[-\s/])nd(?:[-\s/.]|$)|noderiv", s):
        return ("cc-nd", False, True)
    if "cc0" in s or "publicdomain/zero" in s:
        return ("cc0", True, False)
    if "public domain" in s or "publicdomain/mark" in s or s.strip().startswith("pd"):
        return ("pd", True, False)
    if "by-sa" in s or "cc-by-sa" in s:
        v = re.search(r"(\d\.\d)", s)
        return (f"cc-by-sa-{v.group(1) if v else 'x'}", True, True)
    if "cc-by" in s or "cc by" in s or "/by/" in s:
        v = re.search(r"(\d\.\d)", s)
        return (f"cc-by-{v.group(1) if v else 'x'}", True, True)
    return ("unknown", False, True)


class MediaSource:
    name = "base"
    needs_key = True
    kinds: tuple[str, ...] = ()

    def __init__(self, key: str = ""):
        self.key = key
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def search(self, query: str, kind: str, limit: int = 8) -> list[Candidate]:
        raise NotImplementedError

    def download(self, c: Candidate, dest: Path, max_bytes: int = 2 * 1024**3) -> Path:
        with self.s.get(c.download_url, stream=True, timeout=120) as r:
            r.raise_for_status()
            total = 0
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError("descarga demasiado grande")
                    f.write(chunk)
        return dest


class WikimediaCommons(MediaSource):
    name, needs_key, kinds = "wikimedia", False, ("image", "video")
    API = "https://commons.wikimedia.org/w/api.php"

    def search(self, query, kind, limit=8):
        q = f"filetype:{'video' if kind == 'video' else 'bitmap'} {query}"
        r = self.s.get(self.API, timeout=30, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrsearch": q,
            "gsrlimit": limit * 2, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 3840})
        r.raise_for_status()
        out = []
        for p in (r.json().get("query", {}).get("pages", {}) or {}).values():
            ii = (p.get("imageinfo") or [{}])[0]
            md = ii.get("extmetadata", {})
            val = lambda k: html.unescape(re.sub(r"<[^>]+>", "", (md.get(k) or {}).get("value", ""))).strip()  # noqa: E731
            lic, ok, attr = normalise_license(val("LicenseShortName"), val("LicenseUrl"))
            if not ok:
                continue
            mime = ii.get("mime", "")
            k = "video" if mime.startswith("video") else "image"
            if k != kind:
                continue
            out.append(Candidate(
                provider=self.name, provider_asset_id=str(p.get("pageid")), kind=k, title=p.get("title", ""),
                description=val("ImageDescription")[:500], download_url=ii.get("url", ""),
                preview_url=ii.get("thumburl", ""), page_url=ii.get("descriptionurl", ""), width=ii.get("width"),
                height=ii.get("height"), duration_s=ii.get("duration"), license=lic, license_url=val("LicenseUrl"),
                attribution=f"{val('Artist') or 'Autor desconocido'} / Wikimedia Commons ({val('LicenseShortName')})",
                commercial_ok=ok, requires_attribution=attr or val("AttributionRequired") == "true",
                tags=[t for t in val("Categories").split("|") if t][:15]))
            if len(out) >= limit:
                break
        return out


class Pexels(MediaSource):
    name, kinds = "pexels", ("video", "image")

    def search(self, query, kind, limit=8):
        h = {"Authorization": self.key}
        if kind == "video":
            r = self.s.get("https://api.pexels.com/videos/search", headers=h, timeout=30,
                           params={"query": query, "per_page": limit, "orientation": "landscape"})
            r.raise_for_status()
            out = []
            for v in r.json().get("videos", []):
                files = sorted([f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")],
                               key=lambda f: f["width"], reverse=True)
                best = next((f for f in files if f["width"] <= 3840), None)
                if not best:
                    continue
                out.append(Candidate(provider=self.name, provider_asset_id=str(v["id"]), kind="video",
                                     title=v.get("url", "").rstrip("/").split("/")[-1].replace("-", " "),
                                     description="", download_url=best["link"], preview_url=v.get("image", ""),
                                     page_url=v.get("url", ""), width=best["width"], height=best.get("height"),
                                     duration_s=v.get("duration"), license="pexels", license_url="https://www.pexels.com/license/",
                                     attribution=f"{v.get('user', {}).get('name', '')} / Pexels", commercial_ok=True))
            return out
        r = self.s.get("https://api.pexels.com/v1/search", headers=h, timeout=30,
                       params={"query": query, "per_page": limit, "orientation": "landscape"})
        r.raise_for_status()
        return [Candidate(provider=self.name, provider_asset_id=str(p["id"]), kind="image", title=p.get("alt", ""),
                          description=p.get("alt", ""), download_url=p["src"]["original"], preview_url=p["src"].get("medium", ""),
                          page_url=p.get("url", ""), width=p.get("width"), height=p.get("height"), license="pexels",
                          license_url="https://www.pexels.com/license/", attribution=f"{p.get('photographer', '')} / Pexels",
                          commercial_ok=True) for p in r.json().get("photos", [])]


class Pixabay(MediaSource):
    name, kinds = "pixabay", ("video", "image")

    def search(self, query, kind, limit=8):
        url = "https://pixabay.com/api/videos/" if kind == "video" else "https://pixabay.com/api/"
        r = self.s.get(url, timeout=30, params={"key": self.key, "q": query[:100], "per_page": max(3, limit),
                                                "safesearch": "true", **({} if kind == "video" else {"image_type": "photo"})})
        r.raise_for_status()
        out = []
        for h in r.json().get("hits", []):
            if kind == "video":
                v = h.get("videos", {})
                best = v.get("large") if v.get("large", {}).get("url") else v.get("medium", {})
                if not best.get("url"):
                    continue
                dl, w, hh, dur = best["url"], best.get("width"), best.get("height"), h.get("duration")
                h["previewURL"] = best.get("thumbnail") or h.get("previewURL", "")
            else:
                dl, w, hh, dur = h.get("largeImageURL") or h.get("webformatURL"), h.get("imageWidth"), h.get("imageHeight"), None
            out.append(Candidate(provider=self.name, provider_asset_id=str(h["id"]), kind=kind, title=h.get("tags", ""),
                                 description=h.get("tags", ""), download_url=dl, page_url=h.get("pageURL", ""),
                                 preview_url=h.get("previewURL", "") or h.get("webformatURL", ""), width=w, height=hh,
                                 duration_s=dur, license="pixabay", license_url="https://pixabay.com/service/license-summary/",
                                 attribution=f"{h.get('user', '')} / Pixabay", commercial_ok=True,
                                 tags=[t.strip() for t in h.get("tags", "").split(",")]))
        return out


class InternetArchive(MediaSource):
    name, needs_key, kinds = "internet_archive", False, ("video", "music")

    def search(self, query, kind, limit=8):
        media = "movies" if kind == "video" else "audio"
        q = f'({query}) AND mediatype:({media}) AND (licenseurl:*publicdomain* OR licenseurl:*creativecommons*)'
        r = self.s.get("https://archive.org/advancedsearch.php", timeout=30, params={
            "q": q, "fl[]": ["identifier", "title", "description", "licenseurl", "creator"], "rows": limit * 2, "output": "json"})
        r.raise_for_status()
        out = []
        for d in r.json().get("response", {}).get("docs", []):
            lic, ok, attr = normalise_license("", d.get("licenseurl", ""))
            if not ok:
                continue
            md = self.s.get(f"https://archive.org/metadata/{d['identifier']}", timeout=30).json()
            exts = (".mp4",) if kind == "video" else (".mp3", ".ogg", ".flac")
            files = [f for f in md.get("files", []) if f.get("name", "").lower().endswith(exts)]
            if not files:
                continue
            f = max(files, key=lambda f: int(f.get("size", 0) or 0)) if kind == "video" else files[0]
            desc = d.get("description", "")
            desc = desc[0] if isinstance(desc, list) else desc
            out.append(Candidate(provider=self.name, provider_asset_id=d["identifier"], kind=kind, title=d.get("title", ""),
                                 description=re.sub(r"<[^>]+>", "", str(desc))[:500],
                                 download_url=f"https://archive.org/download/{d['identifier']}/{f['name']}",
                                 page_url=f"https://archive.org/details/{d['identifier']}",
                                 width=int(f["width"]) if f.get("width") else None, height=int(f["height"]) if f.get("height") else None,
                                 duration_s=float(f["length"]) if str(f.get("length", "")).replace(".", "").isdigit() else None,
                                 license=lic, license_url=d.get("licenseurl", ""),
                                 attribution=f"{d.get('creator', 'Internet Archive')} / Internet Archive", commercial_ok=ok,
                                 requires_attribution=attr))
            if len(out) >= limit:
                break
        return out


class EnvatoMarket(MediaSource):
    """Envato Market buyer API (personal token): lists the user's purchases and
    returns authorised download links for items they bought (VideoHive/AudioJungle)."""
    name, kinds = "envato", ("video", "music", "sfx", "template")

    def search(self, query, kind, limit=8):
        r = self.s.get("https://api.envato.com/v3/market/buyer/list-purchases", timeout=30,
                       headers={"Authorization": f"Bearer {self.key}"}, params={"filter_by": "", "page": 1})
        r.raise_for_status()
        words = set(query.lower().split())
        out = []
        for p in r.json().get("results", []):
            item = p.get("item", {})
            text = f"{item.get('name', '')} {' '.join(item.get('tags', []))}".lower()
            if words and not words & set(re.findall(r"\w+", text)):
                continue
            out.append(Candidate(provider=self.name, provider_asset_id=str(item.get("id")), kind=kind, title=item.get("name", ""),
                                 description=item.get("description", "")[:300], download_url="", page_url=item.get("url", ""),
                                 license="envato_market", license_url="https://codecanyon.net/licenses/standard",
                                 attribution="", commercial_ok=True, tags=item.get("tags", [])))
        return out[:limit]

    def download(self, c, dest, max_bytes=2 * 1024**3):
        r = self.s.get("https://api.envato.com/v3/market/buyer/download", timeout=30,
                       headers={"Authorization": f"Bearer {self.key}"}, params={"item_id": c.provider_asset_id})
        r.raise_for_status()
        c.download_url = r.json().get("download_url", "")
        if not c.download_url:
            raise ValueError("Envato no devolvió enlace de descarga")
        return super().download(c, dest, max_bytes)


class EnvatoElements:
    """No public download API is known for Envato Elements. Supported flow:
    the system queues wanted assets (acquisition_queue); the user downloads them
    from Elements with their subscription and imports them here with the licence
    code, which is recorded per project as Elements requires."""
    name = "envato_elements"
    automated_download = False


def build_sources(creds) -> list[MediaSource]:
    srcs: list[MediaSource] = [WikimediaCommons()]
    if creds.has("pexels"):
        srcs.append(Pexels(creds.get("pexels")))
    if creds.has("pixabay"):
        srcs.append(Pixabay(creds.get("pixabay")))
    if creds.has("envato"):
        srcs.append(EnvatoMarket(creds.get("envato")))
    srcs.append(InternetArchive())
    return srcs

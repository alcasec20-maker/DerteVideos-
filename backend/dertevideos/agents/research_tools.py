"""Researcher tools: Wikipedia (MediaWiki API) search + plain-text extracts.
Real HTTP; sources are kept with id, title, URL and language."""
from __future__ import annotations

import requests

from ..providers.media_sources import UA


def wikipedia_sources(queries: list[str], langs=("es", "en"), per_query: int = 2, max_chars: int = 6000,
                      max_sources: int = 12, timeout: float = 20) -> tuple[list[dict], list[str]]:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    sources, errors, seen = [], [], set()
    for lang in langs:
        api = f"https://{lang}.wikipedia.org/w/api.php"
        for q in queries:
            if len(sources) >= max_sources:
                break
            try:
                r = s.get(api, timeout=timeout, params={"action": "query", "list": "search", "srsearch": q,
                                                        "srlimit": per_query, "format": "json"})
                r.raise_for_status()
                titles = [h["title"] for h in r.json().get("query", {}).get("search", [])]
                if not titles:
                    continue
                r = s.get(api, timeout=timeout, params={"action": "query", "prop": "extracts|info", "explaintext": 1,
                                                        "exsectionformat": "plain", "inprop": "url", "titles": "|".join(titles),
                                                        "format": "json"})
                r.raise_for_status()
                for p in r.json().get("query", {}).get("pages", {}).values():
                    key = (lang, p.get("title"))
                    if key in seen or not p.get("extract"):
                        continue
                    seen.add(key)
                    sources.append({"id": f"S{len(sources) + 1}", "title": p["title"], "lang": lang,
                                    "url": p.get("fullurl", f"https://{lang}.wikipedia.org/wiki/{p['title']}"),
                                    "extract": p["extract"][:max_chars]})
            except requests.RequestException as e:
                errors.append(f"{lang}:{q}: {type(e).__name__}")
    return sources, errors

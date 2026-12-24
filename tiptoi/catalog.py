"""Local copy of the Ravensburger audio-file catalog, to name what is on the pen."""
from __future__ import annotations

import html
import json
import os
import re
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher

from .online import BASE, DATA_DIR, _get

CACHE = os.path.join(os.path.dirname(DATA_DIR), "catalog.json")
ROOT = BASE + "/tiptoi%C2%AE/tiptoi%C2%AE_Audiodateien"


@dataclass
class Entry:
    title: str
    category: str
    numbers: list[str]
    url: str
    gmes: list[str] = field(default_factory=list)


def norm(s: str) -> str:
    s = s.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s)
    s = re.sub(r"\.gme$", "", s)
    s = re.sub(r"(wieso weshalb warum|wieso\? weshalb\? warum\?)", "www", s)
    return re.sub(r"[^a-z0-9]", "", s)


def _entry(url: str) -> Entry | None:
    try:
        with _get(url) as r:
            page = r.read().decode("utf-8", "replace")
    except Exception:
        return None
    m = re.search(r"<title>([^<]*)", page)
    title = html.unescape(m.group(1)) if m else ""
    title = re.sub(r"\s*-\s*Serviceportal Ravensburger$", "", title)
    title = re.sub(r"^tiptoi®\s*(Audiodatei\s*)?", "", title).replace("\xa0", " ").strip()
    parts = urllib.parse.unquote(url).split("/")
    cat = re.sub(r"^Audiodateien tiptoi® ", "", parts[-2].replace("_", " ")) if len(parts) > 1 else ""
    gmes = sorted({urllib.parse.unquote(u.rsplit("/", 1)[1])
                   for u in re.findall(r'https?://[^"\'<>\s]+?\.gme', page)})
    return Entry(re.sub(r"\s+\d{4,6}(\s+und\s+\d{4,6})*$", "", title), cat,
                 re.findall(r"\d{4,6}", title), url, gmes)


def build(progress=None) -> list[Entry]:
    with _get(ROOT) as r:
        root = r.read().decode("utf-8", "replace")
    urls = sorted({u for u in re.findall(r'href="(https://service\.ravensburger\.de/tiptoi%C2%AE/tiptoi%C2%AE_Audiodateien/[^"]+)"', root)
                   if re.search(r"\d{4,6}$", urllib.parse.unquote(u))})
    out: list[Entry] = []
    with ThreadPoolExecutor(8) as ex:
        for i, e in enumerate(ex.map(_entry, urls), 1):
            if e:
                out.append(e)
            if progress:
                progress(i, len(urls))
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w") as f:
        json.dump([asdict(e) for e in out], f, ensure_ascii=False)
    return out


def load(progress=None, refresh: bool = False) -> list[Entry]:
    if not refresh and os.path.exists(CACHE):
        with open(CACHE) as f:
            return [Entry(**d) for d in json.load(f)]
    return build(progress)


def match(filename: str, cat: list[Entry]) -> Entry | None:
    """Catalog entry for a pen file: exact .gme name first, then fuzzy title match."""
    n = norm(filename)
    for e in cat:
        if any(norm(g) == n for g in e.gmes):
            return e
    best, score = None, 0.0
    for e in cat:
        for cand in [e.title] + e.gmes:
            r = SequenceMatcher(None, n, norm(cand)).ratio()
            if r > score:
                best, score = e, r
    return best if score >= 0.85 else None


_refreshed = False


def ensure(progress=None, offline: bool = False) -> tuple[list[Entry], str | None]:
    """Refresh the catalog once per program run; fall back to the cached copy.

    Returns (entries, error) – error is set if the refresh failed."""
    global _refreshed
    if offline or _refreshed:
        return (load() if os.path.exists(CACHE) else []), None
    _refreshed = True
    try:
        return build(progress), None
    except Exception as e:
        return (load() if os.path.exists(CACHE) else []), str(e)

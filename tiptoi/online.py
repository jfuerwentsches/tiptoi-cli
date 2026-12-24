"""Search and download official audio files (.gme) from the Ravensburger service portal."""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

BASE = "https://service.ravensburger.de"
UA = "tiptoi-cli/0.1"
DATA_DIR = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "tiptoi-cli", "gme")


@dataclass
class Result:
    title: str
    url: str
    page_id: str
    numbers: list[str]

    @property
    def ids(self) -> str:
        return "/".join(self.numbers) or "–"


@dataclass
class GmeLink:
    name: str
    url: str


def _get(url: str, timeout: int = 30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout)


def search(query: str, limit: int = 100) -> list[Result]:
    """Audio-file pages matching the query (the portal's search also returns FAQs etc.)."""
    q = urllib.parse.urlencode({"q": query + " Audiodatei", "type": "wiki", "limit": limit,
                                "dream.out.format": "json"})
    with _get(f"{BASE}/@api/deki/site/search?{q}") as r:
        d = json.load(r)
    pages = d.get("page", [])
    if isinstance(pages, dict):
        pages = [pages]
    out = []
    for p in pages:
        url = p.get("uri.ui", "")
        last = urllib.parse.unquote(url).rstrip("/").rsplit("/", 1)[-1]
        # product pages end in the product number, category pages do not
        if "Audiodateien" not in urllib.parse.unquote(url) or not re.search(r"\d{4,6}$", last):
            continue
        raw = p.get("title", "").replace("\xa0", " ")
        raw = re.sub(r"^tiptoi®\s*(Audiodatei\s*)?", "", raw).strip() or raw
        title = re.sub(r"\s+\d{4,6}(\s+und\s+\d{4,6})*$", "", raw)
        nums = re.findall(r"\d{4,6}", raw)
        if any(r.page_id == str(p["@id"]) or (r.title, r.numbers) == (title, nums) for r in out):  # duplicates
            continue
        out.append(Result(title, url, str(p["@id"]), re.findall(r"\d{4,6}", raw)))
    return out


def gme_links(page_id: str) -> list[GmeLink]:
    with _get(f"{BASE}/@api/deki/pages/{page_id}/contents?dream.out.format=json") as r:
        text = r.read().decode("utf-8", "replace")
    urls = sorted(set(re.findall(r"https?://[^\"'\\\s<>]+?\.gme", text)))
    return [GmeLink(urllib.parse.unquote(u.rsplit("/", 1)[1]), u) for u in urls]


def download(link: GmeLink, dest_dir: str = DATA_DIR,
             progress: Callable[[int, int], None] | None = None) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, link.name)
    tmp = dest + ".part"
    with _get(link.url, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(256 * 1024):
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    os.replace(tmp, dest)
    return dest

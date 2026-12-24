"""Find a connected TipToi pen (USB mass storage) and list / install its .gme files."""
from __future__ import annotations

import os
import shutil
import struct
from dataclasses import dataclass

from .gme import MAGIC, GmeError


@dataclass
class PenFile:
    name: str
    path: str
    size: int
    product_id: int
    comment: str
    date: str
    lang: str


@dataclass
class Pen:
    mount: str
    files: list[PenFile]
    other: list[tuple[str, int]]       # non-gme files in root
    free: int
    total: int
    log: list[str]


def peek(path: str) -> PenFile | None:
    """Read just the header of a .gme (fast, even for 50 MB files)."""
    try:
        with open(path, "rb") as f:
            h = f.read(0x100)
        size = os.path.getsize(path)
    except OSError:
        return None
    if len(h) < 0x60 or struct.unpack_from("<I", h, 8)[0] != MAGIC:
        return None
    n = h[0x20]
    comment = h[0x21:0x21 + n].decode("latin1")
    p = 0x21 + n
    date = lang = ""
    if h[p:p + 8].isdigit():
        date = h[p:p + 8].decode()
        q = p + 8
        while q < 0x60 and 65 <= h[q] <= 90:
            q += 1
        lang = h[p + 8:q].decode()
    return PenFile(os.path.basename(path), path, size, struct.unpack_from("<I", h, 0x14)[0],
                   comment, date, lang)


def _mounts() -> list[str]:
    out = []
    try:
        for line in open("/proc/mounts"):
            dev, mp, fs = line.split()[:3]
            if fs in ("vfat", "exfat", "msdos", "fuseblk", "fat"):
                out.append(mp.replace("\\040", " "))
    except OSError:
        pass
    return out


def find_pens() -> list[str]:
    cands = []
    for mp in _mounts():
        try:
            names = os.listdir(mp)
        except OSError:
            continue
        label = os.path.basename(mp).lower()
        if ".tiptoi.log" in names or "tiptoi" in label or any(
                n.lower().endswith(".gme") and peek(os.path.join(mp, n)) for n in names):
            cands.append(mp)
    return cands


def read_pen(mount: str) -> Pen:
    files, other = [], []
    for n in sorted(os.listdir(mount), key=str.lower):
        p = os.path.join(mount, n)
        if not os.path.isfile(p):
            continue
        pf = peek(p) if n.lower().endswith(".gme") else None
        if pf:
            files.append(pf)
        else:
            other.append((n, os.path.getsize(p)))
    du = shutil.disk_usage(mount)
    log: list[str] = []
    lp = os.path.join(mount, ".tiptoi.log")
    if os.path.exists(lp):
        with open(lp, "r", errors="replace") as f:
            log = [l.rstrip() for l in f.readlines()[:40]]
    return Pen(mount, files, other, du.free, du.total, log)


def install(src: str, mount: str, overwrite: bool = False, progress=None) -> str:
    if not peek(src):
        raise GmeError("Keine gültige GME-Datei")
    dest = os.path.join(mount, os.path.basename(src))
    existing = os.path.getsize(dest) if os.path.exists(dest) else 0
    if existing and not overwrite:
        raise GmeError(f"{os.path.basename(src)} liegt schon auf dem Stift")
    need = os.path.getsize(src)
    if need - existing > shutil.disk_usage(mount).free:
        raise GmeError("Nicht genug freier Speicher auf dem Stift")
    done = 0
    with open(src, "rb") as fi, open(dest, "wb") as fo:
        while chunk := fi.read(1024 * 1024):
            fo.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, need)
        fo.flush()
        os.fsync(fo.fileno())
    return dest


REMOVED_DIR = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")),
                           "tiptoi-cli", "removed")


def remove(path: str, mount: str) -> str:
    """Delete a .gme from the pen. A copy is kept in REMOVED_DIR first; returns that copy's path."""
    real, root = os.path.realpath(path), os.path.realpath(mount)
    if os.path.dirname(real) != root or not real.lower().endswith(".gme") or not peek(real):
        raise GmeError("Nur .gme-Dateien direkt im Stammverzeichnis des Stifts können entfernt werden")
    os.makedirs(REMOVED_DIR, exist_ok=True)
    keep = os.path.join(REMOVED_DIR, os.path.basename(real))
    shutil.copy2(real, keep)
    if os.path.getsize(keep) != os.path.getsize(real):
        raise GmeError("Sicherungskopie unvollständig – nichts gelöscht")
    os.remove(real)
    os.sync()
    return keep

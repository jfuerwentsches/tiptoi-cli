"""Command line interface: `python -m tiptoi <command> FILE ...`"""
from __future__ import annotations

import argparse
import os
import shutil
import sys

from .audio import Player, to_pen_audio
from . import catalog, online, pen as penmod
from .gme import Gme, GmeError, ranges
from .online import DATA_DIR


def fmt_dur(d: float | None) -> str:
    return "   ?  " if d is None else f"{d:6.1f}s"


def cmd_info(g: Gme, a) -> None:
    kinds: dict[str, int] = {}
    for m in g.media:
        kinds[m.kind] = kinds.get(m.kind, 0) + 1
    print(f"Datei:        {g.path} ({len(g.data) / 1e6:.1f} MB)")
    print(f"Produkt-ID:   {g.product_id} (0x{g.product_id:X})")
    print(f"Format:       {g.comment}")
    print(f"Datum/Sprache:{g.date} {g.lang or '(keine)'}")
    print(f"XOR-Schlüssel:0x{g.xor_key:02X}")
    print(f"Audio:        {len(g.media)} Dateien ({', '.join(f'{v} {k}' for k, v in kinds.items())})")
    print(f"OID-Bereich:  {g.first_oid}–{g.last_oid}, {len(g.scripts)} mit Script, {len(g.free_oids())} frei")
    print(f"Spiele:       {len(g.games)} (Typen: {', '.join(str(x.type) for x in g.games) or '-'})")
    if g.u32(0xA0) or g.u32(0x98) or g.u32(0x90):
        print("Hinweis:      enthält eingebettete Spiel-Binaries (Logik teils im Stift)")


def cmd_media(g: Gme, a) -> None:
    users = g.media_users()
    for m in g.media:
        if a.range and not (a.range[0] <= m.index <= a.range[1]):
            continue
        u = users.get(m.index, [])
        us = ranges(u[:20]) + ("…" if len(u) > 20 else "")
        print(f"{m.index:6d}  {m.kind:4s} {m.size:8d} B {fmt_dur(g.duration(m.index) if a.durations else None)}  OIDs: {us}")


def cmd_oids(g: Gme, a) -> None:
    for oid in sorted(g.scripts):
        for ln in g.scripts[oid]:
            s = str(ln)
            print(f"{oid:6d}  {s if len(s) < 100 else s[:97] + '...'}")


def cmd_extract(g: Gme, a) -> None:
    os.makedirs(a.out, exist_ok=True)
    idx = range(len(g.media)) if a.all else a.index
    for i in idx:
        m = g.media[i]
        p = os.path.join(a.out, f"{i:05d}.{m.kind if m.kind != '?' else 'bin'}")
        with open(p, "wb") as f:
            f.write(g.audio(i))
    print(f"{len(list(idx))} Datei(en) nach {a.out}/")


def cmd_play(g: Gme, a) -> None:
    import time
    p = Player()
    for i in a.index:
        print(f"▶ {i}")
        if not p.play(g.audio(i)):
            sys.exit("Kein Audio-Player (mpv/ffplay/paplay) gefunden")
        while p.proc and p.proc.poll() is None:
            time.sleep(0.05)
    p.stop()


def add_content(g: Gme, files: list[str], oid: str | None, out: str | None) -> str:
    """Shared by CLI and TUI. Returns a status message."""
    if oid and len(files) > 8:
        raise GmeError("An eine OID können höchstens 8 Audiodateien gebunden werden")
    blobs = [to_pen_audio(f) for f in files]
    bind: dict[int, list[int]] = {}
    msg_oid = ""
    if oid:
        if oid == "auto":
            free = g.free_oids()
            if not free:
                raise GmeError("Keine freie OID im Produktbereich")
            n = free[0]
        else:
            n = int(oid)
        if n in g.scripts:
            msg_oid = f" (ersetzt Script von OID {n})"
        bind[n] = list(range(len(blobs)))
        msg_oid = f" → OID {n}{msg_oid}"
    target = out or g.path
    if target == g.path:
        bdir = os.path.join(os.path.dirname(DATA_DIR), "backup")
        os.makedirs(bdir, exist_ok=True)
        bak = os.path.join(bdir, os.path.basename(g.path) + ".bak")
        if not os.path.exists(bak):
            shutil.copy2(g.path, bak)
    first_idx = len(g.media)
    g.add_content(blobs, bind)
    g.save(target)
    # reload to prove the result parses
    ng = Gme.load(target)
    g.__dict__.update(ng.__dict__)
    return f"{len(blobs)} Datei(en) als Audio #{first_idx}–{first_idx + len(blobs) - 1}{msg_oid} gespeichert"


def _pen_mount(path: str | None) -> str:
    if path:
        return path
    m = penmod.find_pens()
    if not m:
        raise GmeError("Kein Stift gefunden (mit --path den Mountpoint angeben)")
    return m[0]


def _catalog(offline: bool = False):
    def prog(i, n):
        print(f"\rKatalog aktualisieren … {i}/{n}", end="", file=sys.stderr, flush=True)
    cat, err = catalog.ensure(prog, offline)
    if not offline:
        print("\r" + " " * 40 + "\r", end="", file=sys.stderr)
    if err:
        print(f"Katalog-Update fehlgeschlagen ({err}) – nutze gespeicherte Version", file=sys.stderr)
    return cat


def cmd_pen(a) -> None:
    p = penmod.read_pen(_pen_mount(a.path))
    cat = _catalog(a.offline)
    rows = []
    for f in p.files:
        e = catalog.match(f.name, cat)
        if not e:
            continue                      # nicht im Katalog (Anleitung, Sticker …): ausblenden
        rows.append((e.title, e.category, " / ".join(e.numbers), f.size))
    rows.sort(key=lambda r: (r[1], r[0].lower()))
    w = max((len(r[0]) for r in rows), default=10)
    print(f"{len(rows)} Titel auf dem Stift   (frei {p.free / 1e6:.0f} MB von {p.total / 1e6:.0f} MB)\n")
    for t, c, n, sz in rows:
        print(f"  {t:{w}s}  {c:10s}  {n:14s} {sz / 1e6:5.1f} MB")


def cmd_pen_install(a) -> None:
    mount = _pen_mount(a.path)
    dest = penmod.install(a.file, mount, overwrite=a.force)
    print(f"→ {dest}\nJetzt sicher auswerfen (udisksctl unmount / Dateimanager)!")


def cmd_pen_remove(a) -> None:
    mount = _pen_mount(a.path)
    p = penmod.read_pen(mount)
    cat = catalog.load() if os.path.exists(catalog.CACHE) else []
    q = a.title.lower()
    hits = []
    for f in p.files:
        e = catalog.match(f.name, cat)
        if q in f.name.lower() or (e and q in e.title.lower()):
            hits.append((f, e.title if e else f.name))
    if not hits:
        raise GmeError(f"Kein Titel auf dem Stift passt zu '{a.title}'")
    if len(hits) > 1:
        for f, t in hits:
            print(f"  {t}   ({f.name})")
        raise GmeError("Mehrere Treffer – bitte genauer angeben")
    f, t = hits[0]
    if not a.yes and input(f"'{t}' ({f.size / 1e6:.0f} MB) vom Stift löschen? [j/N] ").lower() != "j":
        raise GmeError("Abgebrochen")
    keep = penmod.remove(f.path, mount)
    print(f"Gelöscht. Kopie liegt in {keep}\nJetzt sicher auswerfen!")


def cmd_search(a) -> None:
    for i, r in enumerate(online.search(a.query), 1):
        print(f"{i:3d}  {r.ids:12s} {r.title}")


def cmd_get(a) -> None:
    res = online.search(a.query)
    if not res:
        raise GmeError("Keine Treffer")
    if a.n is None and len(res) > 1:
        for i, r in enumerate(res, 1):
            print(f"{i:3d}  {r.ids:12s} {r.title}")
        raise GmeError("Mehrere Treffer – mit -n NR einen auswählen")
    r = res[(a.n or 1) - 1]
    links = online.gme_links(r.page_id)
    if not links:
        raise GmeError(f"'{r.title}' enthält keine .gme-Datei")
    if a.version is None and len(links) > 1:
        for i, l in enumerate(links, 1):
            print(f"{i:3d}  {l.name}")
        raise GmeError("Mehrere Versionen – mit -v NR eine auswählen")
    link = links[(a.version or 1) - 1]
    print(f"Lade {link.name} …")
    path = online.download(link, a.dir)
    print(path)
    if a.install:
        print("→", penmod.install(path, _pen_mount(a.path), overwrite=True))


def cmd_add(g: Gme, a) -> None:
    print(add_content(g, a.files, a.oid, a.output))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tiptoi", description="TipToi GME-Dateien ansehen und erweitern")
    from . import __version__
    ap.add_argument("--version", action="version", version=f"tiptoi-cli {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    def common(p):
        p.add_argument("gme", help=".gme-Datei")
        return p

    sub.add_parser("tui", help="interaktive Oberfläche").add_argument("gme", nargs="?", help=".gme-Datei (optional)")
    p = sub.add_parser("pen", help="Titel auf dem angeschlossenen Stift (mit Katalogdaten)")
    p.add_argument("--path", help="Mountpoint des Stifts (sonst automatisch)")
    p.add_argument("--offline", action="store_true", help="Katalog nicht aktualisieren")
    p.set_defaults(fn=cmd_pen, nofile=True)
    p = sub.add_parser("pen-install", help=".gme auf den Stift kopieren")
    p.add_argument("file")
    p.add_argument("--path")
    p.add_argument("-f", "--force", action="store_true", help="vorhandene Datei überschreiben")
    p.set_defaults(fn=cmd_pen_install, nofile=True)
    p = sub.add_parser("pen-remove", help="Titel vom Stift löschen (Kopie bleibt auf dem Rechner)")
    p.add_argument("title", help="Teil des Titels oder Dateinamens")
    p.add_argument("--path")
    p.add_argument("-y", "--yes", action="store_true", help="ohne Rückfrage")
    p.set_defaults(fn=cmd_pen_remove, nofile=True)
    p = sub.add_parser("search", help="online nach Audiodateien suchen (Ravensburger-Serviceportal)")
    p.add_argument("query")
    p.set_defaults(fn=cmd_search, nofile=True)
    p = sub.add_parser("get", help="Audiodatei suchen und herunterladen")
    p.add_argument("query")
    p.add_argument("-n", type=int, help="Nr. des Treffers")
    p.add_argument("-v", "--version", type=int, help="Nr. der Version, falls mehrere")
    p.add_argument("-d", "--dir", default=DATA_DIR)
    p.add_argument("--install", action="store_true", help="danach auf den Stift kopieren")
    p.add_argument("--path", help="Mountpoint des Stifts")
    p.set_defaults(fn=cmd_get, nofile=True)
    common(sub.add_parser("info", help="Kopfdaten anzeigen")).set_defaults(fn=cmd_info)
    p = common(sub.add_parser("media", help="Audiodateien auflisten"))
    p.add_argument("-r", "--range", type=lambda s: tuple(map(int, s.split("-"))), help="z. B. 100-200")
    p.add_argument("-d", "--durations", action="store_true", help="Dauer berechnen")
    p.set_defaults(fn=cmd_media)
    common(sub.add_parser("oids", help="OID-Scripts auflisten")).set_defaults(fn=cmd_oids)
    p = common(sub.add_parser("extract", help="Audio exportieren"))
    p.add_argument("index", nargs="*", type=int)
    p.add_argument("--all", action="store_true")
    p.add_argument("-o", "--out", default="extracted")
    p.set_defaults(fn=cmd_extract)
    p = common(sub.add_parser("play", help="Audio abspielen"))
    p.add_argument("index", nargs="+", type=int)
    p.set_defaults(fn=cmd_play)
    p = common(sub.add_parser("add", help="Audiodateien hinzufügen und optional an eine OID binden"))
    p.add_argument("files", nargs="+", help="mp3/wav/ogg/… (wird per ffmpeg konvertiert)")
    p.add_argument("--oid", help="OID-Nummer oder 'auto' (erste freie OID)")
    p.add_argument("-o", "--output", help="in neue Datei schreiben statt Original (Backup .bak) zu ändern")
    p.set_defaults(fn=cmd_add)

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return
    try:
        if getattr(a, "nofile", False):
            a.fn(a)
        elif a.cmd == "tui":
            from .tui import run
            run(Gme.load(a.gme) if a.gme else None)
        else:
            a.fn(Gme.load(a.gme), a)
    except (GmeError, OSError, ValueError, IndexError, KeyboardInterrupt) as e:
        sys.exit(f"Fehler: {e}")

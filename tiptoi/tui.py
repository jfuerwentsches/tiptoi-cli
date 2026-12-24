"""curses UI: pen contents, online search, and browsing/extending a .gme."""
from __future__ import annotations

import curses
import os
import threading
import time

from . import catalog, online, pen as penmod
from .audio import Player
from .cli import add_content, fmt_dur
from .gme import Gme, GmeError, ranges

TABS = ["Suchen", "Auf dem Stift", "Info", "Audio", "OIDs"]
ONLINE, PEN, INFO, AUDIO, OIDS = range(5)
HELP = {
    ONLINE: "/ Neue Suche  ←↑↓→ wählen  Enter auf Stift kopieren  d nur laden  v Inhalt ansehen  Tab Stift  q Ende",
    PEN: "Tab Suchen  x Titel entfernen  r neu einlesen  Enter Inhalt ansehen  q Ende",
    INFO: "Tab Weiter  o andere Datei öffnen  q Ende",
    AUDIO: "Enter abspielen  s Stopp  / Filter  e Export  a Hinzufügen  Tab Weiter  q Ende",
    OIDS: "Enter abspielen  s Stopp  / Filter  e Export  a Hinzufügen  Tab Weiter  q Ende",
}


def human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return ""


class App:
    def __init__(self, scr, g: Gme | None):
        self.scr, self.g = scr, g
        self.tab = INFO if g else ONLINE
        self.started = False
        self.switch_view = False
        self.pos = [0] * 5
        self.top = [0] * 5
        self.filter = ""
        self.msg = ""
        self.player = Player()
        self.pen: penmod.Pen | None = None
        self.cat: list[catalog.Entry] = []
        self.cat_new: list[catalog.Entry] | None = None
        self.cat_done = False
        self.entries: dict[str, catalog.Entry | None] = {}
        self.results: list[online.Result] = []
        self.last_query = ""
        self._last_draw = 0.0
        self.start_catalog_refresh()
        self.scan_pen()
        if g:
            self.refresh_data()

    # ------------------------------------------------------------------ data
    def refresh_data(self) -> None:
        self.users = self.g.media_users()
        self.oids = sorted(self.g.scripts)
        self.free = self.g.free_oids()

    def scan_pen(self) -> None:
        mounts = penmod.find_pens()
        self.pen = penmod.read_pen(mounts[0]) if mounts else None
        self.pos[PEN] = 0
        self.rematch()

    def rematch(self) -> None:
        if not self.pen:
            return
        self.entries = {f.name: catalog.match(f.name, self.cat) for f in self.pen.files}
        self.pen.files.sort(key=lambda f: ((self.entries[f.name].category if self.entries[f.name] else "~"),
                                           self.title_of(f).lower()))

    def start_catalog_refresh(self) -> None:
        """Once per start, in the background; the cached catalog is used meanwhile."""
        self.cat_state = (0, 0)
        self.cat_done = False
        self.cat_err: str | None = None
        try:
            self.cat = catalog.load()
        except Exception:
            self.cat = []

        def work():
            def prog(i, n):
                self.cat_state = (i, n)
            cat, err = catalog.ensure(prog)
            self.cat_new, self.cat_err, self.cat_done = cat, err, True
        threading.Thread(target=work, daemon=True).start()

    def on_pen_urls(self) -> set[str]:
        return {e.url for e in self.entries.values() if e}

    def title_of(self, f) -> str:
        e = self.entries.get(f.name)
        return e.title if e else f.name.removesuffix(".gme")

    def open_gme(self, path: str) -> None:
        self.say("Lade …")
        self.g = Gme.load(path)
        self.refresh_data()
        self.tab = INFO
        self.filter = ""
        self.pos[AUDIO] = self.pos[OIDS] = self.top[AUDIO] = self.top[OIDS] = 0

    def visible(self) -> list[int]:
        return list(range(5)) if self.g else [ONLINE, PEN]

    def say(self, msg: str) -> None:
        self.msg = msg
        self.draw()

    def progress(self, label: str):
        def cb(done: int, total: int) -> None:
            if time.time() - self._last_draw > 0.15:
                pct = f" {done * 100 // total}%" if total else ""
                self.msg = f"{label} {human(done)}{pct}"
                self.draw()
                self._last_draw = time.time()
        return cb

    # ------------------------------------------------------------------ rows
    def rows(self) -> list:
        f = self.filter.lower()
        if self.tab == PEN:
            return [f for f in self.pen.files if self.entries.get(f.name)] if self.pen else []
        if self.tab == ONLINE:
            return self.results
        if not self.g:
            return []
        if self.tab == AUDIO:
            if not f:
                return list(range(len(self.g.media)))
            return [i for i, m in enumerate(self.g.media)
                    if f in str(i) or f == m.kind or any(f == str(o) for o in self.users.get(i, []))]
        if self.tab == OIDS:
            return [o for o in self.oids if not f or f in str(o)]
        return []

    def row_text(self, item) -> str:
        if self.tab == PEN:
            e = self.entries.get(item.name)
            return f"{self.title_of(item):58.58s} {e.category if e else '–':10.10s} {' / '.join(e.numbers) if e else '–':14.14s} {human(item.size):>8s}"
        if self.tab == ONLINE:
            return ("✓ " if item.url in self.on_pen_urls() else "  ") + f"{item.ids:<12.12s} {item.title}"
        if self.tab == AUDIO:
            m = self.g.media[item]
            u = self.users.get(item, [])
            us = ranges(u[:6]) + ("…" if len(u) > 6 else "")
            return f"{item:6d}  {m.kind:4s} {m.size:9,d} B {fmt_dur(self.g.duration(item))}  OIDs: {us or '-'}"
        return f"{item:6d}  " + " | ".join(str(l) for l in self.g.scripts[item])

    def details(self, cur) -> tuple[str, str]:
        if self.tab == PEN:
            e = self.entries.get(cur.name)
            if e:
                return e.title, f"Art.-Nr. {' / '.join(e.numbers)}  ·  {e.category}  ·  Datei: {cur.name}  ·  {e.url}"
            return cur.name.removesuffix(".gme"), "nicht im Ravensburger-Katalog gefunden (z. B. Anleitung/Sticker)"
        if self.tab == ONLINE:
            return f"{cur.ids}  {cur.title}", ("✓ schon auf dem Stift   " if cur.url in self.on_pen_urls() else "") + cur.url
        if self.tab == AUDIO:
            m = self.g.media[cur]
            u = self.users.get(cur, [])
            return f"Audio #{cur}  ({m.kind}, {m.size} B)", "verwendet von OID: " + (ranges(u) if u else "–")
        m = self.media_of(cur)
        return (f"OID {cur}: " + " | ".join(str(l) for l in self.g.scripts[cur]),
                f"{len(m)} Audio-Referenz(en): {ranges(m[:50])}")

    def media_of(self, item: int) -> list[int]:
        if self.tab == AUDIO:
            return [item]
        out: list[int] = []
        for ln in self.g.scripts[item]:
            out += ln.media()
        return out

    def current(self):
        rows = self.rows()
        if not rows:
            return None
        self.pos[self.tab] = max(0, min(self.pos[self.tab], len(rows) - 1))
        return rows[self.pos[self.tab]]

    # ---------------------------------------------------------------- drawing
    # ---------------------------------------------------------------- drawing
    def put(self, y: int, x: int, text: str, attr: int = 0) -> None:
        h, w = self.scr.getmaxyx()
        if 0 <= y < h and 0 <= x < w:
            try:
                self.scr.addstr(y, x, text[: max(0, w - x)], attr)
            except curses.error:          # writing the very last cell
                pass

    def box(self, y: int, x: int, hh: int, ww: int, title: str = "", attr: int = 0) -> None:
        if hh < 2 or ww < 4:
            return
        self.put(y, x, "╭" + "─" * (ww - 2) + "╮", attr)
        self.put(y + hh - 1, x, "╰" + "─" * (ww - 2) + "╯", attr)
        for r in range(1, hh - 1):
            self.put(y + r, x, "│", attr)
            self.put(y + r, x + ww - 1, "│", attr)
        if title:
            self.put(y, x + 2, f" {title} "[: ww - 4], attr | curses.A_BOLD)

    def draw(self) -> None:
        s = self.scr
        s.erase()
        h, w = s.getmaxyx()
        if h < 12 or w < 50:
            self.put(0, 0, "Terminal zu klein (mind. 50×12)")
            s.refresh()
            return
        x = 1
        for i in self.visible():
            label = f" {i + 1} {TABS[i]} "
            self.put(0, x, label, curses.A_REVERSE | curses.A_BOLD if i == self.tab else curses.A_DIM)
            x += len(label) + 1
        if self.g:
            title = f"{os.path.basename(self.g.path)}  ID {self.g.product_id}"
            if x + len(title) + 2 < w:
                self.put(0, w - len(title) - 1, title, curses.A_BOLD)
        if self.tab == INFO:
            self.draw_info(h, w)
        else:
            self.draw_list(h, w)
        status = self.msg or HELP[self.tab]
        if not self.msg and not self.cat_done:
            i, n = self.cat_state
            status = f"Katalog wird aktualisiert … {i}/{n}   " + status
        if self.filter and self.tab in (AUDIO, OIDS):
            status = f"Filter: {self.filter}   " + status
        self.put(h - 1, 0, (" " + status)[: w - 1].ljust(w - 1), curses.A_REVERSE)
        s.refresh()

    def draw_info(self, h: int, w: int) -> None:
        g = self.g
        self.box(1, 0, h - 2, w, "Datei")
        if not g:
            self.put(3, 3, "Keine Datei geöffnet – im Reiter Suchen oder Auf dem Stift eine auswählen.")
            return
        kinds: dict[str, int] = {}
        for m in g.media:
            kinds[m.kind] = kinds.get(m.kind, 0) + 1
        lines = [
            ("Datei", g.path),
            ("Größe", f"{len(g.data) / 1e6:.1f} MB"),
            ("Produkt-ID", f"{g.product_id} (0x{g.product_id:X})"),
            ("Format", g.comment),
            ("Datum", f"{g.date}  Sprache: {g.lang or '(keine)'}"),
            ("Audio", f"{len(g.media)} Dateien: " + ", ".join(f"{v} {k}" for k, v in kinds.items())),
            ("OID-Bereich", f"{g.first_oid}–{g.last_oid}  ({len(g.scripts)} belegt, {len(self.free)} frei)"),
            ("Spiele", f"{len(g.games)}  Typen: {', '.join(str(x.type) for x in g.games) or '-'}"),
        ]
        for i, (k, v) in enumerate(lines):
            self.put(3 + i, 3, f"{k:13s}", curses.A_BOLD)
            self.put(3 + i, 17, v[: w - 20])

    def draw_list(self, h: int, w: int) -> None:
        t = self.tab
        top = 1                                   # first row of the list box
        if t == ONLINE:                           # framed search field above the results
            self.box(1, 0, 3, w, "Suche", curses.A_BOLD)
            if self.last_query:
                self.put(2, 2, f"🔍 {self.last_query}", curses.A_BOLD)
                self.put(2, max(3, w - 14), f"{len(self.results)} Treffer", curses.A_DIM)
            else:
                self.put(2, 2, "🔍 Titel suchen …   (Taste / drücken)", curses.A_DIM)
            top = 4
        title = {ONLINE: "Ergebnisse", PEN: "Auf dem Stift", AUDIO: "Audio", OIDS: "OIDs"}[t]
        if t == PEN and self.pen:
            title = f"Auf dem Stift · {len(self.rows())} Titel · frei {human(self.pen.free)} von {human(self.pen.total)}"
        elif t == AUDIO and self.filter or t == OIDS and self.filter:
            title += f" · Filter: {self.filter}"
        list_h = h - 5 - top                      # rows of box incl. border (details box takes 4 + status 1)
        self.box(top, 0, list_h, w, title)
        self.box(h - 5, 0, 4, w, "Details")
        inner = list_h - 2
        rows = self.rows()
        if t == PEN and not self.pen:
            self.put(top + 2, 3, "Kein Stift gefunden – per USB anschließen und r drücken.")
            return
        if t == ONLINE and not self.results:
            self.put(top + 2, 3, "Beispiele:  Dinosaurier · Zahlen · Wieso Weshalb Warum · Wimmelbuch")
            self.put(top + 3, 3, "Gefunden wird im offiziellen Ravensburger-Katalog.", curses.A_DIM)
            return
        if not rows:
            self.put(top + 2, 3, "(keine Einträge)")
            return
        cur = self.current()
        cols = 2 if t == ONLINE else 1            # search results are shown in two columns
        nrows = (len(rows) + cols - 1) // cols
        prow = self.pos[t] // cols
        if prow < self.top[t]:
            self.top[t] = prow
        if prow >= self.top[t] + inner:
            self.top[t] = prow - inner + 1
        cw = (w - 3) // cols
        for r in range(inner):
            row = self.top[t] + r
            if row >= nrows:
                break
            for c in range(cols):
                i = row * cols + c
                if i >= len(rows):
                    break
                x = 1 + c * cw
                text = (" " + self.row_text(rows[i]))[: cw - 1 if cols > 1 else cw].ljust(cw - 1 if cols > 1 else cw)
                self.put(top + 1 + r, x, text, curses.A_REVERSE if i == self.pos[t] else 0)
            if cols > 1:
                self.put(top + 1 + r, cw, "│", curses.A_DIM)
        if nrows > inner:                         # scrollbar on the right border
            thumb = self.top[t] * (inner - 1) // max(1, nrows - inner)
            self.put(top + 1 + min(inner - 1, thumb), w - 1, "█")
        d1, d2 = self.details(cur)
        self.put(h - 4, 2, d1[: w - 4], curses.A_BOLD)
        self.put(h - 3, 2, d2[: w - 4])
        self.put(top + list_h - 1, w - 12, f" {self.pos[t] + 1}/{len(rows)} ", curses.A_DIM)

    # ------------------------------------------------------------------ input
    def prompt(self, label: str, initial: str = "") -> str | None:
        s = self.scr
        h, w = s.getmaxyx()
        buf = list(initial)
        curses.curs_set(1)
        s.timeout(-1)
        while True:
            txt = label + "".join(buf)
            s.addstr(h - 1, 0, txt[-(w - 1):].ljust(w - 1), curses.A_BOLD)
            s.move(h - 1, min(len(txt), w - 2))
            ch = s.get_wch()
            if ch in ("\n", "\r") or ch == curses.KEY_ENTER:
                res = "".join(buf).strip()
                break
            if ch == "\x1b":
                res = None
                break
            if ch == "\t" and label.startswith("Wonach"):    # search box: Tab = to the next view
                self.switch_view = True
                res = None
                break
            if ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                if buf:
                    buf.pop()
            elif isinstance(ch, str) and ch.isprintable():
                buf.append(ch)
        curses.curs_set(0)
        s.timeout(250)
        return res

    def ask_path(self, label: str) -> str | None:
        p = self.prompt(label)
        if not p:
            return None
        p = os.path.expanduser(p.strip("'\""))
        if not os.path.isfile(p):
            self.msg = f"Nicht gefunden: {p}"
            return None
        return p

    # ---------------------------------------------------------------- actions
    def play_current(self) -> None:
        cur = self.current()
        if cur is None:
            return
        media = self.media_of(cur)
        if not media:
            self.msg = "Kein Audio an dieser Stelle"
            return
        i = media[0]
        if self.player.play(self.g.audio(i)):
            self.msg = f"▶ Audio #{i}" + (f" (erstes von {len(media)})" if len(media) > 1 else "")
        else:
            self.msg = "Kein Player gefunden (mpv/ffplay/paplay)"

    def export_current(self) -> None:
        cur = self.current()
        if cur is None:
            return
        os.makedirs("extracted", exist_ok=True)
        media = self.media_of(cur)[:200]
        for i in media:
            with open(f"extracted/{i:05d}.{self.g.media[i].kind}", "wb") as f:
                f.write(self.g.audio(i))
        self.msg = f"{len(media)} Datei(en) nach ./extracted/ exportiert"

    def add(self) -> None:
        paths = self.prompt("Audiodatei(en) (Komma-getrennt, max. 8): ")
        if not paths:
            self.msg = "Abgebrochen"
            return
        files = [os.path.expanduser(p.strip()) for p in paths.split(",") if p.strip()]
        missing = [f for f in files if not os.path.isfile(f)]
        if missing:
            self.msg = f"Nicht gefunden: {missing[0]}"
            return
        default = str(self.current()) if self.tab == OIDS and self.current() else "auto"
        oid = self.prompt(f"An OID binden (Zahl, 'auto' ≈ {self.free[0] if self.free else '-'}, leer = nur Audio): ", default)
        if oid is None:
            self.msg = "Abgebrochen"
            return
        self.say("Konvertiere und schreibe …")
        try:
            self.msg = add_content(self.g, files, oid or None, None)
        except (GmeError, ValueError, OSError) as e:
            self.msg = f"Fehler: {e}"
        self.refresh_data()

    def do_search(self) -> None:
        self.switch_view = False
        q = self.prompt("Wonach suchst du? (Enter = suchen · Tab = Stift · Esc = abbrechen) ", self.last_query)
        if self.switch_view:
            self.switch_view = False
            v = self.visible()
            self.tab = v[(v.index(self.tab) + 1) % len(v)]
            return
        if not q:
            return
        self.say("Suche …")
        try:
            self.results = online.search(q)
            self.last_query = q
            self.pos[ONLINE] = self.top[ONLINE] = 0
            self.msg = "" if self.results else "Keine Treffer"
        except Exception as e:
            self.msg = f"Suche fehlgeschlagen: {e}"

    def fetch_selected(self) -> str | None:
        """Download the selected search hit; returns local path."""
        r = self.current()
        if r is None:
            return None
        self.say("Hole Download-Links …")
        try:
            links = online.gme_links(r.page_id)
            if not links:
                self.msg = "Auf dieser Seite gibt es keine .gme-Datei"
                return None
            link = links[0]
            if len(links) > 1:
                choice = self.prompt("Version: " + "  ".join(f"{i + 1}) {l.name}" for i, l in enumerate(links)) + "  Nr.: ", "1")
                if not choice or not choice.isdigit() or not 1 <= int(choice) <= len(links):
                    self.msg = "Abgebrochen"
                    return None
                link = links[int(choice) - 1]
            local = os.path.join(online.DATA_DIR, link.name)
            if os.path.exists(local):
                return local
            return online.download(link, progress=self.progress(f"Lade {link.name}"))
        except Exception as e:
            self.msg = f"Download fehlgeschlagen: {e}"
            return None

    def install_to_pen(self, src: str) -> None:
        if not self.pen:
            self.msg = "Kein Stift verbunden"
            return
        name = os.path.basename(src)
        ow = any(f.name == name for f in self.pen.files)
        if ow and (self.prompt(f"{name} ist schon auf dem Stift – überschreiben? (j/N) ") or "").lower() != "j":
            self.msg = "Abgebrochen"
            return
        try:
            penmod.install(src, self.pen.mount, overwrite=ow, progress=self.progress(f"Kopiere {name}"))
            self.scan_pen()
            self.msg = f"{name} auf den Stift kopiert – erst jetzt sicher auswerfen!"
        except (GmeError, OSError) as e:
            self.msg = f"Fehler: {e}"

    def remove_current(self) -> None:
        cur = self.current()
        if cur is None or not self.pen:
            return
        title = self.title_of(cur)
        ans = self.prompt(f"„{title}“ ({human(cur.size)}) vom Stift LÖSCHEN? Kopie bleibt auf dem Rechner. (j/N) ")
        if (ans or "").lower() != "j":
            self.msg = "Abgebrochen"
            return
        self.say("Sichere und lösche …")
        try:
            penmod.remove(cur.path, self.pen.mount)
            self.scan_pen()
            self.msg = f"„{title}“ entfernt (Kopie in {penmod.REMOVED_DIR}) – erst jetzt sicher auswerfen!"
        except (GmeError, OSError) as e:
            self.msg = f"Fehler: {e}"

    def activate(self) -> None:
        """Enter key."""
        cur = self.current()
        if self.tab == PEN:
            if cur is not None:
                try:
                    self.open_gme(cur.path)
                except (GmeError, OSError) as e:
                    self.msg = f"Fehler: {e}"
        elif self.tab == ONLINE:
            if cur is None:
                self.do_search()
                return
            path = self.fetch_selected()
            if path:
                if self.pen:
                    self.install_to_pen(path)
                else:
                    self.msg = f"Geladen: {path}  (kein Stift verbunden)"
        elif self.g:
            self.play_current()

    # ------------------------------------------------------------------- loop
    def loop(self) -> None:
        curses.curs_set(0)
        self.scr.timeout(250)
        while True:
            if not self.started:
                self.started = True
                if self.tab == ONLINE:
                    self.draw()
                    self.do_search()
            if self.cat_done and self.cat_new is not None:
                self.cat, self.cat_new = self.cat_new, None
                self.rematch()
                self.msg = (f"Katalog-Update fehlgeschlagen ({self.cat_err}) – gespeicherte Version" if self.cat_err
                            else f"Katalog aktualisiert ({len(self.cat)} Titel)")
            self.draw()
            try:
                ch = self.scr.get_wch()
            except curses.error:
                continue                  # timeout: just redraw
            except KeyboardInterrupt:
                break
            self.msg = ""
            t = self.tab
            if ch in ("q", "Q"):
                break
            elif ch == "\t":
                v = self.visible()
                self.tab = v[(v.index(t) + 1) % len(v)]
            elif ch == curses.KEY_BTAB:
                v = self.visible()
                self.tab = v[(v.index(t) - 1) % len(v)]
            elif ch in ("1", "2", "3", "4", "5") and int(ch) - 1 in self.visible():
                self.tab = int(ch) - 1
            elif ch == "o":
                p = self.ask_path("GME-Datei öffnen: ")
                if p:
                    try:
                        self.open_gme(p)
                    except (GmeError, OSError) as e:
                        self.msg = f"Fehler: {e}"
            elif ch in (curses.KEY_DOWN, "j"):
                self.pos[t] += 2 if t == ONLINE else 1
            elif ch in (curses.KEY_UP, "k"):
                self.pos[t] -= 2 if t == ONLINE else 1
            elif ch in (curses.KEY_RIGHT, "l") and t == ONLINE:
                self.pos[t] += 1
            elif ch in (curses.KEY_LEFT, "h") and t == ONLINE:
                self.pos[t] -= 1
            elif ch == curses.KEY_NPAGE:
                self.pos[t] += (self.scr.getmaxyx()[0] - 7) * (2 if t == ONLINE else 1)
            elif ch == curses.KEY_PPAGE:
                self.pos[t] -= (self.scr.getmaxyx()[0] - 7) * (2 if t == ONLINE else 1)
            elif ch in (curses.KEY_HOME, "g"):
                self.pos[t] = 0
            elif ch in (curses.KEY_END, "G"):
                self.pos[t] = 10 ** 9
            elif ch in ("\n", curses.KEY_ENTER) or (ch in (" ", "p") and t in (AUDIO, OIDS)):
                self.activate()
            elif ch == "/":
                if t == ONLINE:
                    self.do_search()
                elif t in (AUDIO, OIDS) and self.g:
                    f = self.prompt("Filter (Nr./OID, bei Audio auch ogg/wav; leer = aus): ", self.filter)
                    if f is not None:
                        self.filter = f
                        self.pos[t] = self.top[t] = 0
            elif ch == "s":
                self.player.stop()
            elif ch in ("x", curses.KEY_DC) and t == PEN:
                self.remove_current()
            elif ch == "r" and t == PEN:
                self.scan_pen()
                self.msg = "Stift gefunden" if self.pen else "Kein Stift gefunden"
            elif ch == "i" and t == PEN:
                p = self.ask_path("Lokale .gme auf den Stift kopieren: ")
                if p:
                    self.install_to_pen(p)
            elif ch == "d" and t == ONLINE:
                path = self.fetch_selected()
                if path:
                    self.msg = f"Geladen: {path}"
            elif ch == "v" and t == ONLINE:
                path = self.fetch_selected()
                if path:
                    try:
                        self.open_gme(path)
                    except (GmeError, OSError) as e:
                        self.msg = f"Fehler: {e}"
            elif ch == "e" and t in (AUDIO, OIDS):
                self.export_current()
            elif ch == "a" and t in (AUDIO, OIDS):
                self.add()
        self.player.stop()


def run(g: Gme | None) -> None:
    def main(scr):
        curses.use_default_colors()
        App(scr, g).loop()
    curses.wrapper(main)

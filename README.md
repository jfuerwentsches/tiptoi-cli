# tiptoi-cli

Terminal-Oberfläche (TUI) und Kommandozeile für den **tiptoi®-Stift**: Sieh, was auf deinem Stift ist, suche neue
Titel im offiziellen Ravensburger-Katalog, spiele sie mit einem Tastendruck auf den Stift oder entferne Titel wieder.

> Inoffizielles Hobbyprojekt. Nicht von Ravensburger. „tiptoi“ und „Ravensburger“ sind Marken der Ravensburger AG.
> Das Repository enthält keine Audiodateien; Titel werden direkt von Ravensburger geladen.

```
  1 Suchen   2 Auf dem Stift
╭─ Suche ──────────────────────────────────────────────────────────────────────────────────────────╮
│ 🔍 Dinosaurier                                                                      82 Treffer   │
╰──────────────────────────────────────────────────────────────────────────────────────────────────╯
╭─ Ergebnisse ─────────────────────────────────────────────────────────────────────────────────────╮
│   55399        Expedition Wissen Dinosaurier  │   55407        Pocket Wissen Dinosaurier         █
│   00165        Quiz Dinosaurier               │   49286        Wir entdecken die Dinosaurier     │
│   00198        Puzzle Dinosaurier             │   80277        Spielfiguren Dinosaurier          │
│   00746        Tier-Set Im Zeitalter der Dinos│   49294        Wieso? Weshalb? Warum? junior D   │
│   32924        Wieso? Weshalb? Warum? Wir entd│   55400        Ägypten                           │
│   49287        Weltatlas                      │   00196        Mein Zuhause                      │
│   55414        Cars                           │   00837        Die Welt der Technik              │
│   00202        Paw Patrol Rettungseinsatz     │   00736        Rund um die Uhr                   │
│   38593        Im Garten der Feen             │   55408        Pferde und Ponys                  │
│   00518        Der Ponyhof                    │   00237        Mein Lieder-Spiel                 │
│   00560        Dein Körper und Du             │   38594        Jan und die Piraten               │
╰─────────────────────────────────────────────────────────────────────────────────────── 1/82 ─────╯
╭─ Details ────────────────────────────────────────────────────────────────────────────────────────╮
│ 55399  Expedition Wissen Dinosaurier                                                             │
│ https://service.ravensburger.de/tiptoi%C2%AE/tiptoi%C2%AE_Audiodateien/Audiodateien_tiptoi%C2%AE │
╰──────────────────────────────────────────────────────────────────────────────────────────────────╯
```

## Funktionen

- **Suchen**: Volltextsuche im Ravensburger-Serviceportal, Ergebnisse mit Artikelnummer (ID); Titel, die schon auf dem Stift sind, sind mit ✓ markiert. Der Katalog (~270 Titel) wird bei jedem Start im Hintergrund aktualisiert.
- **Auf den Stift kopieren**: `Enter` auf einem Treffer lädt die `.gme`-Datei und kopiert sie auf den Stift (Speicherplatz wird geprüft, vor dem Überschreiben wird gefragt).
- **Auf dem Stift**: Der Stift wird automatisch erkannt (USB-Laufwerk). Angezeigt werden nur die Titel mit Reihe, Artikelnummer und Größe – keine Dateinamen oder Header-Metadaten.
- **Entfernen**: `x` löscht einen Titel vom Stift. Vorher bleibt eine Kopie unter `~/.local/share/tiptoi-cli/removed/`.
- **Inhalt ansehen** (optional): GME-Dateien lesen, Audio abspielen/exportieren, OID-Scripts ansehen.
- **Eigene Audios hinzufügen** (experimentell): Audio an eine freie OID binden, siehe unten.

## Installation

### Arch Linux

```sh
git clone https://github.com/jfuerwentsches/tiptoi-cli.git
cd tiptoi-cli
makepkg -si
```

Optional: `mpv` (Abspielen) und `ffmpeg` (Abspielen, eigene Audios konvertieren).

### Andere Systeme

Python ≥ 3.10, keine Abhängigkeiten:

```sh
pipx install git+https://github.com/jfuerwentsches/tiptoi-cli.git
# oder ohne Installation:  python -m tiptoi tui
```

## Benutzung

```sh
tiptoi tui                     # interaktiv (startet mit der Suche)
tiptoi pen                     # Titel auf dem Stift, mit Katalogdaten (--offline: Katalog nicht aktualisieren)
tiptoi search "Dinosaurier"    # im Katalog suchen
tiptoi get "Wir spielen Schule" -n 1 -v 1 --install    # laden und auf den Stift kopieren
tiptoi pen-install DATEI.gme   # lokale Datei auf den Stift kopieren
tiptoi pen-remove "Zoo"        # Titel vom Stift entfernen (fragt nach)
```

Tasten in der TUI: `Tab` Reiter wechseln · `/` suchen · `←↑↓→` wählen · `Enter` auf Stift kopieren ·
`d` nur laden · `v` Inhalt ansehen · `x` vom Stift entfernen · `q` Ende.

Der Stift wird als USB-Laufwerk (FAT, meist `tiptoi`) erkannt; sonst `--path /Pfad/zum/Stift`.
**Nach dem Kopieren oder Löschen den Stift sicher auswerfen.** Ravensburger-Dateien sind deutsch; der Stift
akzeptiert nur Dateien, die zu seiner Sprache passen. Downloads liegen in `~/.local/share/tiptoi-cli/gme/`.

## Eigene Audios (experimentell)

```sh
tiptoi add Buch.gme ton.mp3 --oid auto     # Audio anhängen und an die erste freie OID binden
```

Die Datei wird nur *angehängt* (Audio, neue Tabellen, Prüfsumme), bestehende Daten bleiben gültig; ein Backup
liegt unter `~/.local/share/tiptoi-cli/backup/`. Die geänderte Datei lässt sich wieder einlesen, **ob ein
echter Stift sie abspielt, ist nicht getestet**. Die OID muss zusätzlich als Punktecode gedruckt werden
(z. B. mit [tttool](https://github.com/entropia/tip-toi-reveng) `oid-code`). Produkte mit eingebetteten
Spiel-Binaries können eigene OIDs abfangen.

## Hintergrund

Das GME-Format ist nicht offiziell dokumentiert; die Umsetzung folgt der Reverse-Engineering-Arbeit von
[tip-toi-reveng / tttool](https://github.com/entropia/tip-toi-reveng). Katalogdaten stammen aus dem
öffentlichen [Ravensburger-Serviceportal](https://service.ravensburger.de/tiptoi%C2%AE/tiptoi%C2%AE_Audiodateien).

Das Tool schreibt auf deinen Stift (kopieren, löschen). Das ist normales Dateikopieren, trotzdem: auf eigene Verantwortung.

## Lizenz

MIT, siehe [LICENSE](LICENSE).

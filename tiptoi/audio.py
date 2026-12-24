"""Audio helpers: conversion with ffmpeg, playback with mpv/ffplay/paplay."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

from .gme import GmeError, sniff


def to_pen_audio(path: str) -> bytes:
    """Return Ogg/Vorbis (mono, 22.05 kHz), the format official products use."""
    if not shutil.which("ffmpeg"):
        raise GmeError("ffmpeg wird zum Konvertieren benötigt (nicht gefunden)")
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "22050",
         "-c:a", "libvorbis", "-q:a", "3", "-f", "ogg", "-"],
        capture_output=True,
    )
    if r.returncode != 0 or sniff(r.stdout) != "ogg":
        raise GmeError(f"Konvertierung von {path} fehlgeschlagen: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def _player_cmd(path: str) -> list[str] | None:
    if shutil.which("mpv"):
        return ["mpv", "--no-video", "--really-quiet", path]
    if shutil.which("ffplay"):
        return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]
    if shutil.which("paplay"):
        return ["paplay", path]
    return None


class Player:
    """Plays one decoded media blob at a time, in the background."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.tmp: str | None = None

    def play(self, data: bytes) -> bool:
        self.stop()
        suffix = "." + sniff(data) if sniff(data) != "?" else ".bin"
        fd, self.tmp = tempfile.mkstemp(suffix=suffix, prefix="tiptoi-")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        cmd = _player_cmd(self.tmp)
        if not cmd:
            return False
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None
        if self.tmp and os.path.exists(self.tmp):
            os.unlink(self.tmp)
        self.tmp = None

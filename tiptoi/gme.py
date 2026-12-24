"""Reader/patcher for TipToi .gme files.

Format reference: https://github.com/entropia/tip-toi-reveng (GME-Format.md)

Reading is complete for what the TUI shows (header, media, scripts, games).
Writing is *append only*: existing bytes stay where they are, new media files,
a new media table and a new script table are appended, and the header
pointers are redirected.  That keeps every pointer inside games, binaries and
old scripts valid.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

MAGIC = 0x0000238B
NO_SCRIPT = 0xFFFFFFFF

CMP_OPS = {
    0xFFF9: "==", 0xFFFA: ">", 0xFFFB: "<", 0xFFFC: "==",
    0xFFFD: ">=", 0xFFFE: "<=", 0xFFFF: "!=",
}
ARITH_OPS = {
    0xFFF0: "+=", 0xFFF1: "-=", 0xFFF2: "*=", 0xFFF3: "%=", 0xFFF4: "/=",
    0xFFF5: "&=", 0xFFF6: "|=", 0xFFF7: "^=", 0xFFF9: ":=",
}
CMD_PLAY_IDX = 0xFFE8
CMD_PLAY_ALL = 0xFFE1
CMD_PLAY_RANDOM = 0xFFE0


class GmeError(Exception):
    pass


def xor_buf(data: bytes, key: int) -> bytes:
    """The GME 'encryption': 0, 0xFF, key and key^0xFF are left alone."""
    table = bytearray(range(256))
    for b in range(256):
        if b not in (0, 0xFF, key, key ^ 0xFF):
            table[b] = b ^ key
    return data.translate(bytes(table))


def ranges(nums: list[int]) -> str:
    """[1,2,3,7,9,10] -> '1-3,7,9-10'"""
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ",".join(out)


def sniff(data: bytes) -> str:
    if data[:4] == b"OggS":
        return "ogg"
    if data[:4] == b"RIFF":
        return "wav"
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "mp3"
    if data[:4] == b"fLaC":
        return "flac"
    return "?"


@dataclass
class Condition:
    left: tuple[int, int]      # (type 0=reg 1=value, number)
    op: int
    right: tuple[int, int]

    def __str__(self) -> str:
        f = lambda t: f"${t[1]}" if t[0] == 0 else str(t[1])
        return f"{f(self.left)}{CMP_OPS.get(self.op, '?%04X' % self.op)}{f(self.right)}?"


@dataclass
class Action:
    reg: int
    cmd: int
    rtype: int
    value: int

    def describe(self, playlist: list[int]) -> str:
        v = f"${self.value}" if self.rtype == 0 else str(self.value)
        c = self.cmd
        if c in ARITH_OPS:
            return f"${self.reg}{ARITH_OPS[c]}{v}"
        if c == CMD_PLAY_IDX:
            i = self.value
            return f"P({playlist[i]})" if i < len(playlist) else f"P(idx {i}?)"
        if c == CMD_PLAY_ALL:
            return "PA*(" + ranges(playlist) + ")"
        if c == CMD_PLAY_RANDOM:
            return "P*(" + ranges(playlist) + ")"
        if c == 0xFB00:
            lo, hi = self.value & 0xFF, self.value >> 8
            return f"PA({playlist[lo:hi + 1]})"
        if c == 0xFC00:
            lo, hi = self.value & 0xFF, self.value >> 8
            return f"P?({playlist[lo:hi + 1]})"
        if c == 0xFD00:
            return f"G({self.value})"
        if c == 0xF8FF:
            return f"J({self.value})"
        if c == 0xFAFF:
            return "C"
        if c == 0xFF00:
            return f"T(${self.reg},{self.value})"
        if c == 0xFE00:
            return f"AT({self.value})"
        if c == 0xFEFF:
            return "CT"
        return f"?{c:04X}(${self.reg},{v})"

    def plays(self, playlist: list[int]) -> list[int]:
        """Media indices this action would play (best effort)."""
        c = self.cmd
        if c == CMD_PLAY_IDX and self.value < len(playlist):
            return [playlist[self.value]]
        if c in (CMD_PLAY_ALL, CMD_PLAY_RANDOM):
            return list(playlist)
        if c in (0xFB00, 0xFC00):
            return playlist[self.value & 0xFF:(self.value >> 8) + 1]
        return []


@dataclass
class Line:
    conds: list[Condition]
    actions: list[Action]
    playlist: list[int]

    def __str__(self) -> str:
        cs = " ".join(map(str, self.conds))
        acts = " ".join(a.describe(self.playlist) for a in self.actions)
        if not self.actions and self.playlist:
            acts = "playlist[" + ranges(self.playlist) + "]"
        return (cs + " " if cs else "") + acts

    def media(self) -> list[int]:
        if not self.actions:        # binary-driven products: bare playlist
            return list(self.playlist)
        out: list[int] = []
        for a in self.actions:
            out += a.plays(self.playlist)
        return out


@dataclass
class Media:
    index: int
    offset: int
    size: int
    kind: str = "?"


@dataclass
class Game:
    index: int
    type: int
    subgames: int = 0
    rounds: int = 0


@dataclass
class Gme:
    path: str
    data: bytearray
    product_id: int = 0
    xor_key: int = 0
    comment: str = ""
    date: str = ""
    lang: str = ""
    script_table: int = 0
    media_table: int = 0
    first_oid: int = 0
    last_oid: int = 0
    media: list[Media] = field(default_factory=list)
    scripts: dict[int, list[Line]] = field(default_factory=dict)  # oid -> lines
    script_offsets: dict[int, int] = field(default_factory=dict)
    games: list[Game] = field(default_factory=list)
    media_table_relocated: bool = False

    # ---------------------------------------------------------------- reading
    @classmethod
    def load(cls, path: str) -> "Gme":
        with open(path, "rb") as f:
            data = bytearray(f.read())
        g = cls(path=path, data=data)
        g._parse()
        return g

    def u8(self, o): return self.data[o]
    def u16(self, o): return struct.unpack_from("<H", self.data, o)[0]
    def u32(self, o): return struct.unpack_from("<I", self.data, o)[0]

    def _parse(self) -> None:
        d = self.data
        if len(d) < 0x200:
            raise GmeError("Datei zu kurz für eine GME-Datei")
        if self.u32(0x08) != MAGIC:
            raise GmeError("Kein TipToi-GME (Magic-Zahl an 0x08 stimmt nicht)")
        self.script_table = self.u32(0x00)
        self.media_table = self.u32(0x04)
        self.product_id = self.u32(0x14)

        n = self.u8(0x20)
        self.comment = bytes(d[0x21:0x21 + n]).decode("latin1")
        p = 0x21 + n
        if d[p:p + 8].isdigit():
            self.date = bytes(d[p:p + 8]).decode()
            p += 8
            q = p
            while q < 0x60 and 65 <= d[q] <= 90:
                q += 1
            self.lang = bytes(d[p:q]).decode()

        self._parse_media()
        self._parse_scripts()
        self._parse_games()

    def _parse_media(self) -> None:
        t = self.media_table
        first = self.u32(t)
        end_of_audio = len(self.data) - 4
        if first < t:
            # Relocated table (written by this tool): it is the last thing
            # before the checksum.
            count = (end_of_audio - t) // 8
            self.media_table_relocated = True
        else:
            count = (first - t) // 8
        entries = [(self.u32(t + 8 * i), self.u32(t + 8 * i + 4)) for i in range(count)]
        if not entries:
            return
        # find XOR key: make first file read OggS / RIFF
        o, s = entries[0]
        head = bytes(self.data[o:o + 4])
        key = None
        for k in range(256):
            h = xor_buf(head, k)
            if h in (b"OggS", b"RIFF"):
                key = k
                break
        if key is None:
            raise GmeError("XOR-Schlüssel konnte nicht ermittelt werden")
        self.xor_key = key
        for i, (o, s) in enumerate(entries):
            kind = sniff(xor_buf(bytes(self.data[o:o + 4]), key)) if s >= 4 else "?"
            self.media.append(Media(i, o, s, kind))

    def audio(self, index: int) -> bytes:
        m = self.media[index]
        return xor_buf(bytes(self.data[m.offset:m.offset + m.size]), self.xor_key)

    def _parse_scripts(self) -> None:
        t = self.script_table
        self.last_oid, self.first_oid = self.u32(t), self.u32(t + 4)
        n = self.last_oid - self.first_oid + 1
        if n < 0 or n > 200000:
            raise GmeError("Unplausible Script-Tabelle")
        for i in range(n):
            off = self.u32(t + 8 + 4 * i)
            if off in (NO_SCRIPT, 0) or off >= len(self.data):
                continue
            oid = self.first_oid + i
            try:
                self.scripts[oid] = self._parse_script(off)
                self.script_offsets[oid] = off
            except (struct.error, IndexError):
                pass

    def _parse_script(self, off: int) -> list[Line]:
        cnt = self.u16(off)
        lines = []
        for i in range(cnt):
            p = self.u32(off + 2 + 4 * i)
            nc = self.u16(p); p += 2
            conds = []
            for _ in range(nc):
                t1, a, c, t2, b = struct.unpack_from("<BHHBH", self.data, p)
                conds.append(Condition((t1, a), c, (t2, b)))
                p += 8
            na = self.u16(p); p += 2
            acts = []
            for _ in range(na):
                r, c, t, m = struct.unpack_from("<HHBH", self.data, p)
                acts.append(Action(r, c, t, m))
                p += 7
            npl = self.u16(p); p += 2
            pl = list(struct.unpack_from(f"<{npl}H", self.data, p))
            lines.append(Line(conds, acts, pl))
        return lines

    def _parse_games(self) -> None:
        g = self.u32(0x10)
        if not g or g + 4 > len(self.data):
            return
        n = self.u32(g)
        if n > 1000:
            return
        for i in range(n):
            o = self.u32(g + 4 + 4 * i)
            if o == 0 or o + 6 > len(self.data):
                self.games.append(Game(i, 0))
                continue
            typ = self.u16(o)
            sub = self.u16(o + 2) if typ != 253 else 0
            rounds = self.u16(o + 4) if typ != 253 else 0
            self.games.append(Game(i, typ, sub, rounds))

    # -------------------------------------------------------------- queries
    def media_users(self) -> dict[int, list[int]]:
        """media index -> OIDs whose scripts reference it."""
        users: dict[int, list[int]] = {}
        for oid, lines in self.scripts.items():
            for ln in lines:
                for m in ln.media():
                    users.setdefault(m, [])
                    if oid not in users[m]:
                        users[m].append(oid)
        return users

    def free_oids(self) -> list[int]:
        return [o for o in range(self.first_oid, self.last_oid + 1) if o not in self.scripts]

    def duration(self, index: int) -> float | None:
        """Duration in seconds; exact for WAV, estimated from the last Ogg page."""
        try:
            a = self.audio(index)
        except Exception:
            return None
        if a[:4] == b"OggS":
            rate = struct.unpack_from("<I", a, 40)[0] if len(a) > 44 else 0
            i = a.rfind(b"OggS")
            if rate and i >= 0 and i + 14 <= len(a):
                gp = struct.unpack_from("<q", a, i + 6)[0]
                if gp > 0:
                    return gp / rate
        elif a[:4] == b"RIFF" and len(a) > 44:
            try:
                byte_rate = struct.unpack_from("<I", a, 28)[0]
                dpos = a.find(b"data")
                dsize = struct.unpack_from("<I", a, dpos + 4)[0]
                fmt = struct.unpack_from("<H", a, 20)[0]
                if fmt == 1 and byte_rate:
                    return dsize / byte_rate
                if fmt == 0x11:  # IMA ADPCM
                    block = struct.unpack_from("<H", a, 32)[0]
                    rate = struct.unpack_from("<I", a, 24)[0]
                    spb = (block - 4) * 2 + 1
                    return dsize // block * spb / rate
            except struct.error:
                pass
        return None

    # -------------------------------------------------------------- writing
    @staticmethod
    def build_script(media_idx: list[int]) -> tuple[bytes, int]:
        """A play script with one line: play every given media file in order.

        Returns (bytes, offset_of_line_relative_to_script_start)."""
        if not 1 <= len(media_idx) <= 8:
            raise GmeError("Ein Script kann 1–8 Audiodateien abspielen")
        line = struct.pack("<H", 0)                       # no conditions
        line += struct.pack("<H", len(media_idx))         # actions
        for i in range(len(media_idx)):
            line += struct.pack("<HHBH", 0, CMD_PLAY_IDX, 1, i)
        line += struct.pack("<H", len(media_idx))
        line += struct.pack(f"<{len(media_idx)}H", *media_idx)
        return line, 0

    def add_content(self, audio_files: list[bytes], bindings: dict[int, list[int]]) -> None:
        """Append audio files and bind OIDs to them.

        audio_files: raw (decoded) Ogg/WAV bytes; they are XORed on the way in.
        bindings:    oid -> list of indices into the *new* audio_files list.
        """
        d = self.data
        body = bytearray(d[:-4])                 # strip checksum
        old_count = len(self.media)

        # 1. media contents
        new_entries = []
        for a in audio_files:
            if sniff(a) not in ("ogg", "wav"):
                raise GmeError("Nur Ogg/Vorbis und WAV werden unterstützt")
            enc = xor_buf(a, self.xor_key)
            new_entries.append((len(body), len(enc)))
            body += enc
            while len(body) % 4:
                body += b"\0"

        # 2. scripts for the new OIDs
        script_offs: dict[int, int] = {}
        for oid, idxs in bindings.items():
            line, _ = self.build_script([old_count + i for i in idxs])
            line_off = len(body) + 2 + 4
            body += struct.pack("<HI", 1, line_off) + line
            script_offs[oid] = len(body) - len(line) - 6
            while len(body) % 4:
                body += b"\0"

        # 3. new script table
        if bindings:
            first = min(self.first_oid, *bindings)
            last = max(self.last_oid, *bindings)
            while len(body) % 4:
                body += b"\0"
            tbl_off = len(body)
            body += struct.pack("<II", last, first)
            for oid in range(first, last + 1):
                if oid in script_offs:
                    off = script_offs[oid]
                elif oid in self.script_offsets:
                    off = self.script_offsets[oid]
                else:
                    off = NO_SCRIPT
                body += struct.pack("<I", off)
            struct.pack_into("<I", body, 0x00, tbl_off)

        # 4. optional media flag table (0x8C) gets zero flags for new files
        flag_ptr = self.u32(0x8C) if len(d) > 0x90 else 0
        if flag_ptr and audio_files:
            flags = [self.u32(flag_ptr + 4 * i) for i in range(old_count)]
            flags += [0] * len(audio_files)
            new_flag = len(body)
            body += struct.pack(f"<{len(flags)}I", *flags)
            struct.pack_into("<I", body, 0x8C, new_flag)

        # 5. new media table — must be the last block before the checksum
        if audio_files:
            old = [(m.offset, m.size) for m in self.media] + new_entries
            mt = len(body)
            for o, s in old:
                body += struct.pack("<II", o, s)
            struct.pack_into("<I", body, 0x04, mt)
            if self.u32(0x60) == self.media_table:
                struct.pack_into("<I", body, 0x60, mt)

        body += struct.pack("<I", sum(body) & 0xFFFFFFFF)
        self.data = body

    def save(self, path: str | None = None) -> None:
        import os
        path = path or self.path
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(self.data)
        os.replace(tmp, path)

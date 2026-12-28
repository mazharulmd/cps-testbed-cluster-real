"""IEEE C37.118.2 frames: configuration (CFG-2), data and command (C4).

Encoding and decoding only, no network. Supports 16-bit integer and floating point values, polar
and rectangular phasors, several PMUs in a stream, analog and digital channels (skipped)."""
import math
import struct
from dataclasses import dataclass, field
from typing import List

from .frame import Frame, Quality

DATA, HEADER, CFG1, CFG2, COMMAND = 0, 1, 2, 3, 4
STOP, START, SEND_HEADER, SEND_CFG1, SEND_CFG2 = 1, 2, 3, 4, 5
TIME_BASE = 1_000_000
MAX_FRAME = 65535
# time quality code (4 bits) -> largest clock error in seconds
TIME_ERROR = {0: 0.0, **{k: 10.0 ** (k - 10) for k in range(1, 12)}, 15: float("inf")}


class FrameError(ValueError):
    pass


def crc(data):
    """CRC-CCITT, start value 0xFFFF."""
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021) & 0xFFFF if c & 0x8000 else c << 1 & 0xFFFF
    return c


# table-driven version for the data stream; the function above documents what it does
_TABLE = [crc(bytes([b])) ^ crc(b"\x00") for b in range(256)]


def _crc(data):
    c = 0xFFFF
    for b in data:
        c = (c << 8 & 0xFFFF) ^ _TABLE[(c >> 8) ^ b]
    return c


@dataclass
class Station:
    """One PMU in a configuration frame."""
    name: str
    id: int
    phasors: List[str]
    kinds: List[str]                                    # V or I per phasor
    phasor_float: bool = True
    polar: bool = False
    freq_float: bool = True
    analog_float: bool = True
    analogs: int = 0
    digitals: int = 0
    units: List[float] = field(default_factory=list)    # integer phasors: value of one count
    nominal_hz: int = 60


@dataclass
class Config:
    id: int
    stations: List[Station]
    rate: float
    time_base: int = TIME_BASE


def _wrap(kind, idcode, t, body, time_base=TIME_BASE, quality=0):
    soc = math.floor(t)
    frac = round((t - soc) * time_base)
    if frac >= time_base:
        soc, frac = soc + 1, 0
    head = struct.pack(">BBHHII", 0xAA, kind << 4 | 1, 14 + len(body) + 2, idcode, soc, quality << 24 | frac)
    return head + body + struct.pack(">H", _crc(head + body))


def unwrap(raw):
    """(type, id, seconds, fraction word, body) of a checked frame."""
    if len(raw) < 16 or raw[0] != 0xAA:
        raise FrameError("not a C37.118 frame")
    _, kind, size, idcode, soc, frac = struct.unpack(">BBHHII", raw[:14])
    if size != len(raw):
        raise FrameError(f"frame of {len(raw)} bytes says it has {size}")
    if struct.unpack(">H", raw[-2:])[0] != _crc(raw[:-2]):
        raise FrameError("wrong checksum")
    return kind >> 4 & 7, idcode, soc, frac, raw[14:-2]


def command(idcode, code, t):
    return _wrap(COMMAND, idcode, t, struct.pack(">H", code))


def parse_command(raw):
    kind, idcode, _, _, body = unwrap(raw)
    if kind != COMMAND or len(body) < 2:
        raise FrameError("not a command frame")
    return idcode, struct.unpack(">H", body[:2])[0]


def _name(text):
    return text.encode("ascii", "replace")[:16].ljust(16)


def config_frame(cfg, t):
    b = struct.pack(">IH", cfg.time_base, len(cfg.stations))
    for s in cfg.stations:
        fmt = s.freq_float << 3 | s.analog_float << 2 | s.phasor_float << 1 | s.polar
        b += _name(s.name) + struct.pack(">HHHHH", s.id, fmt, len(s.phasors), s.analogs, s.digitals)
        b += b"".join(map(_name, s.phasors)) + _name("") * (s.analogs + 16 * s.digitals)
        for i, kind in enumerate(s.kinds):
            unit = round((s.units[i] if s.units else 0) * 1e5)
            b += struct.pack(">I", (kind == "I") << 24 | min(unit, 0xFFFFFF))
        b += struct.pack(">I", 0) * (s.analogs + s.digitals)
        b += struct.pack(">HH", s.nominal_hz == 50, 0)
    rate = round(cfg.rate) if cfg.rate >= 1 else -round(1 / cfg.rate)
    return _wrap(CFG2, cfg.id, t, b + struct.pack(">h", rate), cfg.time_base)


def parse_config(raw):
    kind, idcode, _, _, b = unwrap(raw)
    if kind not in (CFG1, CFG2):
        raise FrameError("not a configuration frame")
    try:
        base, count = struct.unpack_from(">IH", b, 0)
        base &= 0xFFFFFF
        if not base:
            raise FrameError("time base 0")
        at, stations = 6, []
        text = lambda i: b[i:i + 16].decode("ascii", "replace").strip(" \x00")
        for _ in range(count):
            name = text(at)
            sid, fmt, np_, na, nd = struct.unpack_from(">HHHHH", b, at + 16)
            at += 26
            names = [text(at + 16 * i) for i in range(np_)]
            at += 16 * (np_ + na + 16 * nd)
            units = struct.unpack_from(f">{np_}I", b, at)
            at += 4 * (np_ + na + nd)
            nominal = struct.unpack_from(">HH", b, at)[0]
            at += 4
            stations.append(Station(name, sid, names, ["I" if u >> 24 else "V" for u in units], bool(fmt & 2), bool(fmt & 1), bool(fmt & 8),
                                    bool(fmt & 4), na, nd, [(u & 0xFFFFFF) * 1e-5 for u in units], 50 if nominal & 1 else 60))
        rate = struct.unpack_from(">h", b, at)[0]
    except struct.error:
        raise FrameError("configuration frame is cut short")
    if not rate:
        raise FrameError("data rate 0")
    return Config(idcode, stations, rate if rate > 0 else -1 / rate, base)


def data_frame(cfg, frames):
    """frames: one Frame per station of cfg, all of the same time."""
    b = b""
    for s, f in zip(cfg.stations, frames):
        q = f.quality
        b += struct.pack(">H", (0 if q.valid else 2) << 14 | (not q.synced) << 13)
        for i, name in enumerate(s.phasors):
            v = f.phasors.get(name, 0j)
            pair = (abs(v), math.atan2(v.imag, v.real)) if s.polar else (v.real, v.imag)
            if s.phasor_float:
                b += struct.pack(">ff", *pair)
            else:
                unit = s.units[i]
                limit = lambda x, a, z: max(a, min(z, round(x)))
                b += struct.pack(">Hh", limit(pair[0] / unit, 0, 65535), limit(pair[1] * 1e4, -31416, 31416)) if s.polar else \
                    struct.pack(">hh", *(limit(x / unit, -32767, 32767) for x in pair))
        freq, rocof = f.freq if f.freq is not None else s.nominal_hz, f.rocof or 0.0
        b += struct.pack(">ff", freq, rocof) if s.freq_float else \
            struct.pack(">hh", round((freq - s.nominal_hz) * 1000), round(rocof * 100))
        b += b"\x00" * (s.analogs * (4 if s.analog_float else 2) + 2 * s.digitals)
    error = max((f.quality.time_error_s for f in frames), default=0.0)
    code = next((k for k, e in TIME_ERROR.items() if error <= e * (1 + 1e-9)), 15)
    return _wrap(DATA, cfg.id, frames[0].t, b, cfg.time_base, code)


def parse_data(raw, cfg):
    kind, idcode, soc, word, b = unwrap(raw)
    if kind != DATA:
        raise FrameError("not a data frame")
    t, error, at, out = soc + (word & 0xFFFFFF) / cfg.time_base, TIME_ERROR.get(word >> 24 & 15, float("inf")), 0, []
    try:
        for s in cfg.stations:
            stat = struct.unpack_from(">H", b, at)[0]
            at += 2
            ph = {}
            for i, name in enumerate(s.phasors):
                if s.phasor_float:
                    x, y = struct.unpack_from(">ff", b, at)
                    at += 8
                else:
                    x, y = struct.unpack_from(">Hh" if s.polar else ">hh", b, at)
                    at += 4
                    x, y = (x * s.units[i], y * 1e-4) if s.polar else (x * s.units[i], y * s.units[i])
                ph[name] = complex(x * math.cos(y), x * math.sin(y)) if s.polar else complex(x, y)
            if s.freq_float:
                freq, rocof = struct.unpack_from(">ff", b, at)
                at += 8
            else:
                freq, rocof = struct.unpack_from(">hh", b, at)
                at += 4
                freq, rocof = s.nominal_hz + freq / 1000, rocof / 100
            at += s.analogs * (4 if s.analog_float else 2) + 2 * s.digitals
            finite = all(math.isfinite(v.real) and math.isfinite(v.imag) for v in ph.values()) and math.isfinite(freq)
            out.append(Frame(s.id, t, ph, freq, rocof, Quality(stat >> 14 == 0 and finite, not stat >> 13 & 1, error)))
    except struct.error:
        raise FrameError("data frame is shorter than its configuration says")
    if at != len(b):
        raise FrameError("data frame does not match its configuration")
    return out


async def read_frame(reader):
    """One whole frame from an asyncio stream."""
    head = await reader.readexactly(4)
    if head[0] != 0xAA:
        raise FrameError("lost the start of a frame")
    size = struct.unpack(">H", head[2:])[0]
    if size < 16:
        raise FrameError("impossible frame size")
    return head + await reader.readexactly(size - 4)

"""MADE68 PRO+ raw HID lighting protocol (MelGeek Hive keyboard family).

Protocol reverse-engineered from the vendor web driver (community project
Bobboom0921/MelGeek-Reactive-RGB) and verified on MADE68PRO+ ZG
(VID 0416/PID 0110, raw HID on MI_01, usage_page 0xFF60 usage 0x61).

Report shape (65 bytes):
  [0]=report id 0x00  [1]=prefix (0x07 frame-open / 0x0F control)
  [2]=command (0x86 frame data / 0x85 / 0x83 frame entry)
  [3]=payload length  [7:9]=CRC16-CCITT-FALSE(payload, little-endian)
  [9:9+len]=payload

A frame starts with three begin packets, then data packets carrying a start
lamp plus up to 17 RGB triplets; the keyboard holds 285 lamps. Frames are
transient: the keyboard reverts to its stored (Hive) lighting ~2-3s after
the last frame, so a status tool refreshes continuously.
"""

from __future__ import annotations

import math
import threading
import time

RAW_USAGE_PAGE = 0xFF60
RAW_USAGE = 0x61
VENDOR_ID = 0x0416
PRODUCT_ID = 0x0110
LAMP_COUNT = 285
CHUNK_SIZE = 17
REPORT_SIZE = 65
REPORT_ID = 0x00
CMD_FRAME_DATA = 0x86

# lamp map verified against the vendor params table:
# 0-254 keys, 255-258 front edge, 259-271 left side plate, 272-284 right side
ZONE_PRESETS = {
    "all": [(0, 284)],
    "keys": [(0, 254)],
    "front": [(255, 258)],
    "sides": [(259, 284)],
    "left": [(259, 271)],
    "right": [(272, 284)],
    "none": [],
}
BLACK = (0, 0, 0)


def crc16_ccitt_false(data: bytes, init: int = 0xFFFF) -> int:
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def make_packet(prefix: int, command: int, payload: bytes) -> bytes:
    if len(payload) > 56:
        raise ValueError("payload too long")
    packet = bytearray(REPORT_SIZE)
    packet[0] = REPORT_ID
    packet[1] = prefix
    packet[2] = command
    packet[3] = len(payload)
    packet[7:9] = crc16_ccitt_false(payload).to_bytes(2, "little")
    packet[9:9 + len(payload)] = payload
    return bytes(packet)


def begin_packets() -> list[bytes]:
    return [
        make_packet(0x07, 0x86, b"\x00" * 6),
        make_packet(0x0F, 0x85, b"\x01"),
        make_packet(0x0F, 0x83, b"\x07"),
    ]


def data_packets(colors: list[tuple[int, int, int]]) -> list[bytes]:
    """Full 285-lamp frame as data packets (no begin packets)."""
    padded = list(colors[:LAMP_COUNT])
    padded.extend([BLACK] * (LAMP_COUNT - len(padded)))
    packets = []
    for start in range(0, LAMP_COUNT, CHUNK_SIZE):
        chunk = padded[start:start + CHUNK_SIZE]
        payload = bytearray()
        payload.append((start >> 8) & 0xFF)
        payload.append(len(chunk) & 0xFF)
        payload.append(0x00)
        payload.extend(start.to_bytes(2, "little"))
        for rgb in chunk:
            payload.extend(max(0, min(255, c)) for c in rgb)
        packets.append(make_packet(0x0F, CMD_FRAME_DATA, bytes(payload)))
    return packets


def parse_zone(spec: str) -> list[int]:
    """Zone spec -> sorted lamp indices. Preset names or ranges "259-271,272-284"."""
    spec = (spec or "").strip().lower()
    if not spec or spec in ("none", "off"):
        return []
    ranges = ZONE_PRESETS.get(spec)
    if ranges is None:
        ranges = []
        for part in spec.replace("，", ",").split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                a, b = part.split("-", 1)
                ranges.append((int(a), int(b)))
            else:
                ranges.append((int(part), int(part)))
    lamps: set[int] = set()
    for a, b in ranges:
        if a > b:
            a, b = b, a
        lamps.update(range(max(0, a), min(LAMP_COUNT - 1, b) + 1))
    return sorted(lamps)


def parse_color(value) -> tuple[int, int, int]:
    """"#rrggbb" / "rrggbb" / "R,G,B" / (r,g,b) -> clamped RGB tuple."""
    if isinstance(value, (tuple, list)):
        r, g, b = (int(value[0]), int(value[1]), int(value[2]))
    else:
        s = str(value).strip().lstrip("#").replace(" ", "")
        if "," in s:
            parts = [int(p) for p in s.split(",")]
            if len(parts) != 3:
                raise ValueError(f"bad color: {value!r}")
            r, g, b = parts
        else:
            if len(s) != 6:
                raise ValueError(f"bad color: {value!r}")
            r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return tuple(max(0, min(255, c)) for c in (r, g, b))


def effect_factor(effect: str, t: float) -> float:
    """Brightness multiplier for an effect at time t (seconds)."""
    effect = (effect or "static").lower()
    if effect == "blink":
        return 1.0 if int(t * 2) % 2 == 0 else 0.0
    if effect == "breath":
        phase = (t % 2.4) / 2.4
        return 0.35 + 0.65 * (0.5 - 0.5 * math.cos(2 * math.pi * phase))
    return 1.0


def _hid_module():
    # Imported lazily so --set-state / --clear-state work without hidapi.
    import hid
    return hid


def find_raw_path() -> bytes:
    """Locate the keyboard raw HID interface (usage_page 0xFF60, usage 0x61).

    Windows exposes usage info for every collection. Some Linux hidraw
    backends report usage only for the top-level collection, so fall back to
    the keyboard's VID/PID and the MI_01 interface number."""
    devices = _hid_module().enumerate()
    for d in devices:
        if d.get("usage_page") == RAW_USAGE_PAGE and d.get("usage") == RAW_USAGE:
            return d["path"]
    candidates = [d for d in devices
                  if d.get("vendor_id") == VENDOR_ID and d.get("product_id") == PRODUCT_ID]
    for d in candidates:
        if d.get("interface_number") == 1:
            return d["path"]
    if candidates:
        return candidates[0]["path"]
    raise RuntimeError("MADE68 raw HID interface (0xFF60/0x61) not found")


class Made68:
    """Keyboard connection: begin + continuous data frames, auto-reconnect."""

    def __init__(self, max_failures: int = 5) -> None:
        self.handle: hid.device | None = None
        self.lock = threading.Lock()
        self.max_failures = max_failures
        self._fails = 0
        self._needs_begin = True

    def open(self) -> None:
        if self.handle is None:
            h = _hid_module().device()
            h.open_path(find_raw_path())
            h.set_nonblocking(False)
            self.handle = h
            self._needs_begin = True

    def _begin(self) -> None:
        assert self.handle is not None
        for p in begin_packets():
            self.handle.write(p)
        self._needs_begin = False

    def push(self, colors: list[tuple[int, int, int]]) -> None:
        """Push one full frame; on repeated failures reopen and restart the frame."""
        packets = data_packets(colors)
        with self.lock:
            try:
                self.open()
                assert self.handle is not None
                if self._needs_begin:
                    self._begin()
                for p in packets:
                    if self.handle.write(p) <= 0:
                        raise OSError("HID write returned <= 0")
                self._fails = 0
            except (OSError, RuntimeError):
                self._fails += 1
                if self.handle is not None:
                    try:
                        self.handle.close()
                    except Exception:
                        pass
                    self.handle = None
                if self._fails >= self.max_failures:
                    self._fails = 0
                    time.sleep(0.5)
                    raise
                time.sleep(0.1)
                self.open()

    def restart_frame(self) -> None:
        """Re-send the frame-entry packets on the next push (after a
        hands-off gap: the keyboard reverts to its own mode when frames stop)."""
        self._needs_begin = True

    def close(self) -> None:
        with self.lock:
            if self.handle is not None:
                try:
                    self.handle.close()
                except Exception:
                    pass
                self.handle = None

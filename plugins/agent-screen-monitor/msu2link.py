"""MSU2_MINI programmable USB screen - serial link client.

Transport: USB CDC serial (VID_1A86&PID_FE0C, MI_00 -> COM port on Windows,
/dev/ttyACM* on Linux), 19200 "baud" (virtual for USB CDC - real throughput
is USB speed).

Frame formats:
  register set (6B):  02 <reg> <v_hi> <v_lo> [<v2_hi> <v2_lo>]
      reg 00: XY        reg 01: WxH       reg 02: FG/BG color
  commit (6B):        02 03 <op> <p1> <p2> <p3>
      op 07: apply drawing window (after reg 00 + 01)
      op 0A: LCD state (orientation)
      op 0B: fill window rect with color <p1><p2>   (after reg 00+01)
      op 03: draw one GB2312 16x16 char <p1><p2>    (after reg 00 + reg 02)
      op 08: commit one 256B data chunk <p1=full?1:0> <p2=rem_bytes> 00
  bulk data:          02 04 <dominant 4-byte word, big-endian>
                      04 <word_idx 0-63> <4-byte word, big-endian>  (per differing word)
  handshake: device broadcasts 00 'M''S''N'<digit><digit> on port open;
             host answers 00 'M''S''N''C''N', device echoes 00 'M''S''N''C''N'.
Every small command is echoed by the device (first 2 bytes checked).
"""

from __future__ import annotations

import struct
import time

import serial
import serial.tools.list_ports

VID = 0x1A86
PID = 0xFE0C
BAUD = 19200

# Optional traffic logger, set by the monitor's main module — one line per
# commit/push so a device wedge can be correlated with preceding traffic.
debug_log = None

# RGB565 constants (same values as vendor globals)
RED = 0xF800
GREEN = 0x07E0
BLUE = 0x001F
WHITE = 0xFFFF
BLACK = 0x0000
YELLOW = 0xFFE0


class LinkError(Exception):
    """Device link failed (port gone / no echo)."""


def rgb565(r: int, g: int, b: int) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def image_to_rgb565(img) -> bytes:
    """PIL Image (any mode) -> RGB565 big-endian byte stream (hi, lo per pixel)."""
    rgb = img.convert("RGB")
    data = rgb.tobytes()  # row-major R,G,B per pixel
    out = bytearray(len(data) // 3 * 2)
    po = 0
    for i in range(0, len(data), 3):
        v = ((data[i] & 0xF8) << 8) | ((data[i + 1] & 0xFC) << 3) | (data[i + 2] >> 3)
        out[po] = v >> 8
        out[po + 1] = v & 0xFF
        po += 2
    return bytes(out)


def scan_ports(timeout: float = 0.35, port: str | None = None) -> list[tuple[str, int]]:
    """Probe candidate serial ports for the MSN device. The device broadcasts
    its hello on open; when none arrives in time (port freshly released / CDC
    setup), fall back to a direct handshake probe (device echoes 00
    'M''S''N''C''N'), reporting type 1. On auto-scan, unrelated USB serial
    adapters are skipped by VID; ports whose VID is unknown are still probed."""
    found = []
    for p in serial.tools.list_ports.comports():
        if port is not None and p.device.upper() != port.upper():
            continue
        if port is None and p.device.startswith("/dev/ttyS"):
            continue  # legacy platform UARTs, never the USB screen
        if port is None and getattr(p, "vid", None) is not None and p.vid != VID:
            continue
        try:
            with serial.Serial(p.device, BAUD, timeout=timeout) as ser:
                # the device broadcasts hellos continuously on an open port;
                # accumulate until a complete one shows up
                deadline = time.time() + timeout
                buf = b""
                while time.time() < deadline and buf.find(b"\x00MSN") < 0:
                    buf += ser.read(ser.in_waiting or 1)
                if buf.find(b"\x00MSN") < 0:
                    buf = b""
                    ser.write(b"\x00MSNCN")
                    deadline = time.time() + 0.2
                    while time.time() < deadline and b"MSNCN" not in buf:
                        buf += ser.read(ser.in_waiting or 1)
        except (serial.SerialException, OSError) as exc:
            if debug_log: debug_log(f"probe {p.device} failed: {exc}")
            continue
        dev_type = None
        i = buf.find(b"\x00MSN")
        if i >= 0 and len(buf) >= i + 6:
            tail = buf[i + 4 : i + 6]
            if all(48 <= c <= 57 for c in tail):
                dev_type = (tail[0] - 48) * 10 + (tail[1] - 48)
        if dev_type is None and b"MSNCN" in buf:
            dev_type = 1  # handshake answered; device type unknown, assume MINI
        if dev_type is not None:
            found.append((p.device, dev_type))
        elif debug_log:
            debug_log(f"probe {p.device} no MSN identity (rx={buf[-24:].hex(' ') or 'empty'})")
    return found


class MSU2:
    def __init__(self, port: str | None = None):
        self.ser: serial.Serial | None = None
        self.port = port
        self.device_type: int | None = None
        if port:
            self._open(port)

    # ---- link management -------------------------------------------------

    @staticmethod
    def find(timeout: float = 0.35) -> "MSU2 | None":
        """Scan ports, return a connected MSU2 or None."""
        for name, dev_type in scan_ports(timeout):
            try:
                link = MSU2(name)
                link.device_type = dev_type
                return link
            except LinkError:
                continue
        return None

    def _open(self, port: str) -> None:
        try:
            self.ser = serial.Serial(port, BAUD, timeout=0.3)
        except serial.SerialException as e:
            raise LinkError(f"cannot open {port}: {e}") from e
        try:
            time.sleep(0.25)
            buf = b""
            if self.ser.in_waiting:
                buf = self.ser.read(self.ser.in_waiting)
            i = buf.find(b"\x00MSN")
            tail = buf[i + 4 : i + 6] if i >= 0 else b""
            if len(tail) == 2 and all(48 <= c <= 57 for c in tail):
                self.device_type = (tail[0] - 48) * 10 + (tail[1] - 48)
            self.ser.write(b"\x00MSNCN")
            # hellos keep streaming while we wait; accumulate until the echo
            echo = b""
            deadline = time.time() + 0.4
            while time.time() < deadline and b"MSNCN" not in echo:
                echo += self.ser.read(self.ser.in_waiting or 1)
            if b"MSNCN" not in echo:
                # the device can skip the handshake echo (e.g. it still
                # considers itself paired with a previous host); a commit
                # frame echo proves the link just as well
                self.ser.write(b"\x02\x03\x07\x00\x00\x00")
                probe = b""
                deadline = time.time() + 0.3
                while time.time() < deadline and b"\x02\x03\x07" not in probe:
                    probe += self.ser.read(self.ser.in_waiting or 1)
                if b"\x02\x03\x07" not in probe:
                    self.close()
                    raise LinkError(f"{port}: handshake rejected")
        except serial.SerialException as e:
            self.close()
            raise LinkError(f"{port}: link failed: {e}") from e
        # swallow any hello broadcast / echo tail that lands after the handshake
        time.sleep(0.15)
        self.drain()
        self.port = port

    def close(self) -> None:
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None

    @property
    def connected(self) -> bool:
        return self.ser is not None and self.ser.is_open

    def drain(self) -> None:
        """Discard pending RX by reading it. reset_input_buffer() (PURGE_RX)
        cancels usbser.sys pending reads and is the one thing every wedging
        configuration did and every clean one (vendor demo, op07-only soak)
        didn't — suspected of wedging the device's IN path."""
        try:
            if self.ser and self.ser.in_waiting:
                self.ser.read(self.ser.in_waiting)
        except serial.SerialException as e:
            self.close()
            raise LinkError(f"device gone (drain): {e}") from e

    def keepalive(self) -> None:
        """Send the window commit mid-session. The device's command context
        decays after a few seconds without transactions — echoes then stop
        and the firmware wedges until its watchdog resets — so idle polls
        touch it to keep the context alive."""
        self._tx(bytes((2, 3, 7, 0, 0, 0)))
        if debug_log:
            debug_log("keepalive")

    # ---- low level -------------------------------------------------------

    def _tx(self, frame: bytes, expect_echo: bool = True) -> None:
        """Send a frame. Commit frames (02 03 ..) are echoed by the device;
        register-set frames (02 00/01/02) are fire-and-forget (vendor behavior)."""
        if not self.connected:
            raise LinkError("port closed")
        self.drain()
        try:
            self.ser.write(frame)
        except serial.SerialException as e:
            self.close()
            raise LinkError(f"write failed: {e}") from e
        if not expect_echo:
            return
        # The device echoes commit frames byte-for-byte, but hello broadcasts
        # land on the same RX line at any moment and can arrive interleaved
        # with the echo — so search for the exact frame instead of matching
        # the buffer head. First transaction after a fresh open can be slow
        # (USB CDC setup), hence the generous window; steady-state echoes
        # arrive in ~1 ms.
        deadline = time.time() + 0.5
        buf = b""
        while time.time() < deadline:
            try:
                if self.ser.in_waiting:
                    buf += self.ser.read(self.ser.in_waiting)
            except serial.SerialException as e:
                self.close()
                raise LinkError(f"device gone (echo): {e}") from e
            if frame in buf:
                if debug_log:
                    debug_log(f"tx {frame.hex(' ')}")
                return
            time.sleep(0.002)
        # empty RX means the device stopped answering (firmware wedge);
        # hello bytes mean the echo itself was lost
        sample = buf[-24:].hex(" ")
        raise LinkError(f"no echo for {frame.hex(' ')} (rx={sample or 'empty'})")

    def _reg(self, reg: int, v1: int, v2: int | None = None) -> None:
        f = bytes((2, reg, (v1 >> 8) & 0xFF, v1 & 0xFF))
        if v2 is not None:
            f += bytes(((v2 >> 8) & 0xFF, v2 & 0xFF))
        else:
            f += b"\x00\x00"
        self._tx(f, expect_echo=False)

    def _flash_exchange(self, command: bytes, prefix: bytes, timeout: float = 2) -> bytes:
        if not self.connected:
            raise LinkError("port closed")
        self.drain()
        self.ser.write(command)
        deadline = time.monotonic() + timeout
        data = b""
        while time.monotonic() < deadline:
            data += self.ser.read(self.ser.in_waiting or 1)
            offset = data.find(prefix)
            if offset >= 0 and len(data) >= offset + 6:
                return data[offset:offset + 6]
        raise LinkError(f"flash reply timeout: {command.hex(' ')}")

    def erase_flash_pages(self, start: int, count: int) -> None:
        if not (0 <= start < 4096 and 0 < count <= 4096 - start):
            raise ValueError("flash page range outside device")
        command = bytes((3, 2)) + start.to_bytes(2, "big") + count.to_bytes(2, "big")
        self._flash_exchange(command, command[:2], timeout=10)

    def write_flash_page(self, page: int, data: bytes) -> None:
        if not (0 <= page < 4096) or len(data) != 256:
            raise ValueError("need one 256-byte flash page in range")
        # Vendor Write_Flash_Page_fast: 64 indexed 4-byte words then 03 03.
        stream = b"".join(bytes((4, i)) + data[i*4:i*4+4] for i in range(64))
        for offset in range(0, len(stream), 256):
            self.ser.write(stream[offset:offset+256])
            time.sleep(0.002)
        command = bytes((3, 3)) + page.to_bytes(3, "big") + b"\x01"
        self._flash_exchange(command, command[:2])

    def read_flash_byte(self, address: int) -> int:
        if not 0 <= address < 1024 * 1024:
            raise ValueError("flash byte address outside device")
        command = bytes((3, 0)) + address.to_bytes(3, "big") + b"\x00"
        return self._flash_exchange(command, command[:5])[5]

    # ---- drawing API -----------------------------------------------------

    def set_xy(self, x: int, y: int) -> None:
        self._reg(0, x, y)

    def set_size(self, w: int, h: int) -> None:
        self._reg(1, w, h)

    def set_color(self, fg: int, bg: int) -> None:
        self._reg(2, fg, bg)

    def window(self, x: int, y: int, w: int, h: int) -> None:
        """Set the drawing window (source region for bulk writes / fills)."""
        self.set_xy(x, y)
        self.set_size(w, h)
        self._tx(bytes((2, 3, 7, 0, 0, 0)))

    def lcd_state(self, s: int) -> None:
        self._tx(bytes((2, 3, 10, s & 0xFF, 0, 0)))

    def fill_rect(self, x: int, y: int, w: int, h: int, color: int) -> None:
        self.set_xy(x, y)
        self.set_size(w, h)
        self._tx(bytes((2, 3, 11, (color >> 8) & 0xFF, color & 0xFF, 0)))

    def draw_gb16(self, x: int, y: int, ch: str, fg: int, bg: int) -> None:
        """Draw one GB2312 16x16 glyph from the on-device font."""
        data = ch.encode("gb2312")
        if len(data) != 2:
            raise ValueError(f"not a GB2312 char: {ch!r}")
        self.set_xy(x, y)
        self.set_color(fg, bg)
        self._tx(bytes((2, 3, 3, data[0], data[1], 0)))

    # ---- bulk frame ------------------------------------------------------

    def push_frame(self, x: int, y: int, w: int, h: int, rgb565: bytes) -> None:
        """Push an RGB565 region (hi,lo per pixel, row-major, len == w*h*2)."""
        need = w * h * 2
        if len(rgb565) != need:
            raise ValueError(f"need {need} bytes, got {len(rgb565)}")
        self.window(x, y, w, h)

        stream = bytearray()
        n_chunks = (need + 255) // 256
        for c in range(n_chunks):
            chunk = rgb565[c * 256 : (c + 1) * 256]
            if len(chunk) < 256:
                chunk = chunk + b"\xff" * (256 - len(chunk))
            words = [chunk[i * 4 : i * 4 + 4] for i in range(64)]
            dom = max(set(words), key=words.count)
            stream += bytes((2, 4)) + dom
            for i, word in enumerate(words):
                if word != dom:
                    stream += bytes((4, i)) + word
            rem = need - (c + 1) * 256
            if rem >= 0:
                stream += bytes((2, 3, 8, 1, 0, 0))
            else:
                stream += bytes((2, 3, 8, 0, need - c * 256, 0))
        if debug_log:
            debug_log(f"push {need}B @({x},{y}) {n_chunks} chunk(s)")
        # Write in 256-byte pieces with a small gap: the device parses the
        # command stream as it arrives, and one large burst can overrun its
        # RX buffer and wedge the firmware until its watchdog resets (seen
        # as ~12 s of silence, then recovery).
        data = bytes(stream)
        try:
            for off in range(0, len(data), 256):
                self.ser.write(data[off : off + 256])
                time.sleep(0.002)
        except serial.SerialException as e:
            self.close()
            raise LinkError(f"write failed: {e}") from e
        time.sleep(0.02)  # let trailing commit echoes land, then swallow them
        self.drain()


if __name__ == "__main__":
    print("MSN devices:", scan_ports() or "none")

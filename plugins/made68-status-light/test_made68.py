"""Unit tests for the made68-status-light protocol layer + state resolution."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from made68hid import (LAMP_COUNT, REPORT_SIZE, begin_packets, crc16_ccitt_false,
                       data_packets, effect_factor, make_packet, parse_color,
                       parse_zone)
import main as monitor_main

PASS = 0


def ok(cond, msg):
    global PASS
    if not cond:
        raise AssertionError(msg)
    PASS += 1
    print(f"  ok: {msg}")


def test_crc():
    # CRC16-CCITT-FALSE("123456789") is the standard check value 0x29B1
    ok(crc16_ccitt_false(b"123456789") == 0x29B1,
       f"CRC check vector: {crc16_ccitt_false(b'123456789'):#06x}")
    ok(crc16_ccitt_false(b"") == 0xFFFF, "CRC empty payload keeps init")


def test_packets():
    p = make_packet(0x0F, 0x86, b"\x01\x02\x03")
    ok(len(p) == REPORT_SIZE, f"report size {len(p)}")
    ok(p[0] == 0x00 and p[1] == 0x0F and p[2] == 0x86 and p[3] == 3,
       "header fields: id/prefix/cmd/len")
    ok(p[9:12] == b"\x01\x02\x03", "payload placed at offset 9")
    ok(int.from_bytes(p[7:9], "little") == crc16_ccitt_false(b"\x01\x02\x03"),
       "CRC stored little-endian at [7:9]")
    begins = begin_packets()
    ok(len(begins) == 3, "three frame-begin packets")
    ok(begins[1][2] == 0x85 and begins[2][2] == 0x83, "begin commands 0x85/0x83")
    frames = data_packets([(255, 0, 255)] * 12 + [(0, 0, 0)] * (LAMP_COUNT - 12))
    ok(len(frames) == (LAMP_COUNT + 16) // 17, f"{len(frames)} chunks for {LAMP_COUNT} lamps")
    # first chunk payload: start_hi, len, 0x00, start_lo, start_hi, RGB...
    pay = frames[0][9:9 + 3 + 5 + 17 * 3]
    ok(pay[0] == 0 and pay[1] == 17 and pay[3] == 0 and pay[4] == 0,
       "chunk header: start=0, 17 lamps")
    ok(pay[5:8] == b"\xff\x00\xff", "first lamp RGB")
    last = frames[-1]
    ok(last[2] == 0x86, "data command on every chunk")


def test_zone():
    ok(parse_zone("all") == list(range(285)), "zone all = 285 lamps")
    ok(parse_zone("sides") == list(range(259, 285)), "zone sides = 259-284")
    ok(parse_zone("left") == list(range(259, 272)), "zone left = 259-271")
    ok(parse_zone("right") == list(range(272, 285)), "zone right = 272-284")
    ok(parse_zone("front") == list(range(255, 259)), "zone front = 255-258")
    ok(parse_zone("none") == [], "zone none empty")
    ok(parse_zone("0-5,10") == [0, 1, 2, 3, 4, 5, 10], "custom ranges dedup+sort")
    ok(parse_zone("300-350") == [], "fully out-of-range range is empty")
    ok(parse_zone("280-350") == [280, 281, 282, 283, 284], "ranges clamp to lamp count")
    ok(parse_zone("20-15") == [15, 16, 17, 18, 19, 20], "reversed range normalized")


def test_color():
    ok(parse_color("#ff8800") == (255, 136, 0), "hex #rrggbb")
    ok(parse_color("ff8800") == (255, 136, 0), "hex without #")
    ok(parse_color("255,136,0") == (255, 136, 0), "decimal triple")
    ok(parse_color((10, 20, 30)) == (10, 20, 30), "tuple passthrough")
    ok(parse_color("300,-5,0") == (255, 0, 0), "channel clamping")
    for bad in ("ff88", "1,2", "zzzz"):
        try:
            parse_color(bad)
            raise AssertionError(f"bad color accepted: {bad!r}")
        except ValueError:
            pass
    ok(True, "bad colors rejected")


def test_effect():
    ok(effect_factor("static", 0.0) == 1.0, "static full brightness")
    ok(effect_factor("blink", 0.0) == 1.0 and effect_factor("blink", 0.5) == 0.0,
       "blink 1Hz square")
    b0, b1 = effect_factor("breath", 0.0), effect_factor("breath", 1.2)
    ok(0.3 < b0 < 0.4, f"breath trough {b0:.2f}")
    ok(0.95 < b1 <= 1.0, f"breath crest {b1:.2f}")


def test_render_and_state():
    cfg = monitor_main.load_config()
    ok(cfg.get("zone") == "all", "default config loads, zone all")
    rgb, effect, zone = monitor_main.state_style(cfg, "running")
    ok(rgb == (0, 216, 255) and effect == "breath", "running style from config")
    rgb, effect, zone = monitor_main.state_style(cfg, "idle")
    ok(rgb == (0, 255, 90) and effect == "static", "idle green static")
    rgb, effect, zone = monitor_main.state_style(cfg, "done")
    ok(rgb == (0, 255, 90) and effect == "blink"
       and (cfg.get("states") or {}).get("done", {}).get("ttl") == 10,
       "done green blink, 10s then falls to idle steady green")
    rgb, effect, zone = monitor_main.state_style(cfg, "error")
    ok(rgb == (255, 34, 34) and effect == "blink", "error red blink")
    rgb, effect, zone = monitor_main.state_style(cfg, "offline")
    ok(rgb is None, "offline hands-off (color null)")
    ok(monitor_main.render_frame(cfg, "offline", 0.0) is None,
       "hands-off state renders None")
    colors = monitor_main.render_frame(cfg, "running", 1.2)
    ok(len(colors) == LAMP_COUNT, "render full frame")
    ok(colors[100][1] > 200 and colors[100][2] > 200, "running cyan near crest")
    colors_dark = monitor_main.render_frame(cfg, "running", 0.0)
    ok(colors_dark[100][1] < colors[100][1], "breath modulates brightness")

    cfg2 = dict(cfg, zone="sides")
    colors = monitor_main.render_frame(cfg2, "idle", 0.0)
    ok(colors[0] == (0, 0, 0) and colors[260] != (0, 0, 0),
       "zone sides: keys dark, side plate lit")


def test_override(tmp: Path):
    monitor_main.STATE_FILE = tmp / "override.json"
    monitor_main.write_override("waiting", "ff8800", "sides", 60)
    o = json.loads(monitor_main.STATE_FILE.read_text(encoding="utf-8"))
    ok(o["state"] == "waiting" and list(o["color"]) == [255, 136, 0] and o["zone"] == "sides",
       "override written with parsed color/zone")
    cfg = {"states": {}, "zone": "all"}
    got = monitor_main.read_override(cfg)
    ok(got is not None and got[0] == "waiting" and got[1] == (255, 136, 0) and got[2] == "sides",
       "override read back")

    # expired override is dropped
    o["expire_at"] = time.time() - 1
    monitor_main.STATE_FILE.write_text(json.dumps(o), encoding="utf-8")
    ok(monitor_main.read_override(cfg) is None, "expired override dropped")


def test_device_discovery():
    from types import SimpleNamespace
    from unittest.mock import patch
    import made68hid

    keyboard = {"path": b"/dev/hidraw3", "vendor_id": 0x0416,
                "product_id": 0x0110, "interface_number": 1,
                "usage_page": 0xFF60, "usage": 0x61}
    with patch.object(made68hid, "_hid_module",
                      lambda: SimpleNamespace(enumerate=lambda: [keyboard])):
        ok(made68hid.find_raw_path() == b"/dev/hidraw3",
           "usage_page/usage selects the raw interface")

    # Linux hidraw may omit usage; fall back to VID/PID + interface 1
    hidraw = dict(keyboard)
    hidraw.pop("usage_page"); hidraw.pop("usage")
    with patch.object(made68hid, "_hid_module",
                      lambda: SimpleNamespace(enumerate=lambda: [hidraw])):
        ok(made68hid.find_raw_path() == b"/dev/hidraw3",
           "VID/PID + MI_01 fallback for hidraw")


def main():
    print("== crc16")
    test_crc()
    print("== packets")
    test_packets()
    print("== zone")
    test_zone()
    print("== color")
    test_color()
    print("== effect")
    test_effect()
    print("== render + state style")
    test_render_and_state()
    print("== device discovery")
    test_device_discovery()
    with tempfile.TemporaryDirectory() as td:
        print("== override")
        test_override(Path(td))
    print(f"\nALL {PASS} CHECKS PASSED")


if __name__ == "__main__":
    main()

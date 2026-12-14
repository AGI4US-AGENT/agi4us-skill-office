"""Hardware self-test for the MSU2_MINI link.

Draws (1) color bars, (2) a full-frame RGB565 gradient, (3) a GB2312 glyph,
so the user can visually confirm protocol correctness (byte order,
orientation, window addressing).

Usage:  python selftest.py
"""

import sys
import time

from PIL import Image

from msu2link import BLUE, GREEN, RED, WHITE, YELLOW, MSU2, image_to_rgb565


def main() -> int:
    print("scanning for MSN device ...")
    link = MSU2.find()
    if link is None:
        print("no device found")
        return 1
    print(f"connected: {link.port}  device_type={link.device_type}")

    W, H = 160, 80

    # 1) color bars via fill_rect
    bars = [RED, GREEN, BLUE, YELLOW, WHITE]
    bw = W // len(bars)
    for i, c in enumerate(bars):
        link.fill_rect(i * bw, 0, bw, H, c)
    print("color bars drawn - check the screen")
    time.sleep(1.5)

    # 2) full-frame gradient push
    img = Image.new("RGB", (W, H))
    px = img.load()
    for xx in range(W):
        for yy in range(H):
            px[xx, yy] = (xx * 255 // (W - 1), 255 - xx * 255 // (W - 1), yy * 255 // (H - 1))
    t0 = time.perf_counter()
    link.push_frame(0, 0, W, H, image_to_rgb565(img))
    dt = time.perf_counter() - t0
    print(f"gradient frame pushed in {dt * 1000:.0f} ms ({1 / dt:.1f} fps)")
    time.sleep(1.5)

    # 3) solid bg + GB2312 glyphs from device font
    link.fill_rect(0, 0, W, H, 0x0000)
    for i, ch in enumerate("运行中"):
        link.draw_gb16(16 + i * 24, 32, ch, YELLOW, 0x0000)
    print("gb2312 glyphs drawn - check the screen")

    link.close()
    print("selftest done")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Render the live XHS login QR (.cfox/qr_live.txt) into a big, scan-friendly PNG."""
import base64
import io
import os
import sys
import time
from pathlib import Path

from PIL import Image

BASE = Path(
    os.environ.get("XHS_STATE_DIR")
    or Path(os.environ.get("CFOX_ROOT") or Path.cwd()) / ".cfox"
)
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "qr_live.txt"
OUTDIR = Path(sys.argv[2]) if len(sys.argv) > 2 else Path.cwd() / "qr_out"


def main():
    src = SRC.read_text().strip().strip('"')
    if "," in src:
        src = src.split(",", 1)[1]
    raw = base64.b64decode(src)
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    scale = 4
    im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
    pad = 48
    out = Image.new("RGB", (im.width + pad * 2, im.height + pad * 2), "white")
    out.paste(im, (pad, pad))
    OUTDIR.mkdir(parents=True, exist_ok=True)
    p = OUTDIR / (time.strftime("%H%M%S") + "_xhs_login_qr_v002.png")
    out.save(p)
    print("src bytes=%d" % len(src))
    print("saved", p, out.size)
    try:
        import cv2  # type: ignore
        import numpy as np

        det = cv2.QRCodeDetector()
        data, pts, _ = det.detectAndDecode(np.array(out)[:, :, ::-1])
        print("decode:", (data[:120] if data else "<FAILED>"))
    except Exception as e:  # pragma: no cover
        print("decode skipped: %r" % (e,))


if __name__ == "__main__":
    main()

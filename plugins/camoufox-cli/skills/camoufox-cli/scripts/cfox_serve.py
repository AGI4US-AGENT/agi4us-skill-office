import os

from camoufox.server import launch_server

kwargs = dict(headless=True, geoip=True, humanize=True, os=["windows"])

# Camoufox farbles canvas readback by default, which turns canvas-drawn QR
# codes into vertical noise stripes. Opt out only when a page needs the real
# pixels back (e.g. scanning a login QR).
if os.environ.get("CFOX_PLAIN_CANVAS") == "1":
    kwargs.update(canvas_noise=False, i_know_what_im_doing=True)

launch_server(**kwargs)

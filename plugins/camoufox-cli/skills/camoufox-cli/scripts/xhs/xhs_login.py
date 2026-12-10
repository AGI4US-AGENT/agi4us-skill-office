#!/usr/bin/env python3
"""Standalone Xiaohongshu QR login helper v2.

Why v2: XHS hands every *guest* a `web_session` cookie, and
/api/sns/web/v1/user/selfinfo answers 500 for guests. So neither the presence
of `web_session` nor a selfinfo probe can prove a login.

Real success signals, in order of reliability:
  1. window.__INITIAL_STATE__.user.loggedIn === true, confirmed by a reload
  2. the QR modal disappears and the sidebar stops offering 登录

The script keeps its own browser alive, republishes the live QR to
.cfox/qr_live.txt, and dumps storage_state once a login is confirmed.
"""
import json
import os
import time
from pathlib import Path

from camoufox.sync_api import Camoufox

STATE = Path(
    os.environ.get("XHS_STATE_DIR")
    or Path(os.environ.get("CFOX_ROOT") or Path.cwd()) / ".cfox"
)
QR = STATE / "qr_live.txt"
RESULT = STATE / "login_result.json"
STATE_JSON = STATE / "xhs_state.json"
LOG = STATE / "login.log"
REFRESH_FLAG = STATE / "refresh.flag"

INFO_JS = """() => {
  const st = window.__INITIAL_STATE__ || {};
  const u = st.user || {};
  const info = u.userInfo || u.user || {};
  const nick = info.nickname || info.nickName || info.name || '';
  const side = (document.querySelector('.side-bar') || {}).innerText || '';
  const profile = document.querySelector('.side-bar a[href*="/user/profile/"]');
  return {
    loggedIn: !!(u.loggedIn || profile || (nick && !u.guest)),
    profile: profile ? profile.getAttribute('href') : '',
    nickname: nick,
    guest: !!u.guest,
    hasQr: !!document.querySelector('img.qrcode-img'),
    hasMask: !!document.querySelector('.login-container'),
    sideLogin: side.indexOf('登录') >= 0
  };
}"""


def log(msg):
    line = time.strftime("%H:%M:%S ") + str(msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    for p in (QR, RESULT, STATE_JSON):
        if p.exists():
            p.unlink()
    log("starting browser (v2)")
    with Camoufox(
        headless=True,
        geoip=True,
        humanize=True,
        os=["windows"],
        canvas_noise=False,
        i_know_what_im_doing=True,
    ) as b:
        ctx = b.contexts[0] if b.contexts else b.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(45000)
        page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
        log("page loaded: %s" % page.url)
        time.sleep(3)

        def cookie_map():
            return {c["name"]: c.get("value", "") for c in ctx.cookies()}

        base = cookie_map()
        guest_ws = base.get("web_session", "")
        log("cookies at start: %s" % ",".join(sorted(base)))
        log("guest web_session prefix: %s (%d chars)" % (guest_ws[:12], len(guest_ws)))

        def ensure_login_panel():
            if page.evaluate("() => !!document.querySelector('img.qrcode-img')"):
                return True
            for sel in ("text=登录", "button:has-text('登录')", ".login-btn"):
                try:
                    loc = page.locator(sel).first
                    if loc.count():
                        loc.click(timeout=4000)
                        page.wait_for_timeout(2500)
                        return page.evaluate(
                            "() => !!document.querySelector('img.qrcode-img')"
                        )
                except Exception:
                    pass
            return False

        def qr_src():
            try:
                return page.evaluate(
                    "() => { const i = document.querySelector('img.qrcode-img');"
                    " return i && i.src ? i.src : ''; }"
                )
            except Exception:
                return ""

        def refresh_qr():
            """Try the in-modal refresh control first, then fall back to a reload."""
            for sel in (".qrcode-refresh", "text=点击刷新", "text=刷新",
                        "text=二维码已过期", "img.qrcode-img"):
                try:
                    loc = page.locator(sel).first
                    if loc.count():
                        loc.click(timeout=3000, force=True)
                        page.wait_for_timeout(1800)
                        src = qr_src()
                        if src and src != last_src:
                            return src
                except Exception:
                    pass
            try:
                page.reload(wait_until="domcontentloaded")
                time.sleep(2)
            except Exception:
                pass
            ensure_login_panel()
            return qr_src()

        log("login panel: %s" % ensure_login_panel())

        def finish(nick, how):
            ctx.storage_state(path=str(STATE_JSON))
            RESULT.write_text(json.dumps({
                "ok": True,
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "nickname": nick,
                "detected_by": how,
                "url": page.url,
                "cookies": sorted(cookie_map()),
            }, ensure_ascii=False, indent=1))
            log("LOGIN_OK nickname=%r via=%s -> %s" % (nick, how, STATE_JSON))

        deadline = time.time() + 900
        last_src = None
        last_ws = guest_ws
        next_hb = 0.0
        next_panel = 0.0
        auto_refresh = os.environ.get("XHS_AUTO_REFRESH") == "1"
        next_refresh = time.time() + 70 if auto_refresh else float("inf")
        while time.time() < deadline:
            try:
                info = page.evaluate(INFO_JS)
                now = time.time()

                ws = cookie_map().get("web_session", "")
                if ws and ws != last_ws:
                    log("web_session CHANGED (%d -> %d chars) - scan likely registered"
                        % (len(last_ws), len(ws)))
                    last_ws = ws
                    # Never lose a session again: snapshot immediately, even if
                    # the page-level confirmation has not landed yet.
                    try:
                        ctx.storage_state(path=str(STATE / "xhs_state_snapshot.json"))
                        log("snapshot written on cookie change")
                    except Exception as e:
                        log("snapshot failed: %r" % (e,))

                if info.get("loggedIn") and not info.get("guest"):
                    log("state says logged in (%r), reloading to confirm"
                        % info.get("nickname"))
                    page.reload(wait_until="domcontentloaded")
                    time.sleep(4)
                    info2 = page.evaluate(INFO_JS)
                    if info2.get("loggedIn") and not info2.get("guest"):
                        finish(info2.get("nickname"), "initial_state")
                        return
                    log("reload did not confirm login: %s" % info2)

                if info.get("hasQr"):
                    src = page.evaluate(
                        "() => { const i = document.querySelector('img.qrcode-img');"
                        " return i && i.src ? i.src : ''; }"
                    )
                    if src and src != last_src:
                        QR.write_text(src)
                        last_src = src
                        log("qr published (%d bytes)" % len(src))
                elif not info.get("hasMask") and not info.get("sideLogin"):
                    log("no QR, no mask, sidebar has no 登录 -> reload check")
                    page.reload(wait_until="domcontentloaded")
                    time.sleep(4)
                    info3 = page.evaluate(INFO_JS)
                    if info3.get("loggedIn") and not info3.get("guest"):
                        finish(info3.get("nickname"), "ui_modal_gone")
                        return
                elif now > next_panel:
                    next_panel = now + 10
                    log("login panel missing, reopening")
                    ensure_login_panel()

                if now > next_hb:
                    next_hb = now + 20
                    log("hb qr=%s mask=%s sideLogin=%s loggedIn=%s ws=%s"
                        % (info.get("hasQr"), info.get("hasMask"),
                           info.get("sideLogin"), info.get("loggedIn"),
                           (last_ws or "-")[:8]))

                manual = REFRESH_FLAG.exists()
                if (manual or now > next_refresh) and not info.get("loggedIn"):
                    if manual:
                        try:
                            REFRESH_FLAG.unlink()
                        except Exception:
                            pass
                    next_refresh = now + 70
                    try:
                        src = refresh_qr()
                        if src and (src != last_src or manual):
                            QR.write_text(src)
                            last_src = src
                            log("qr refreshed (%d bytes) manual=%s"
                                % (len(src), manual))
                        else:
                            log("qr refresh did not produce a new image (manual=%s)"
                                % manual)
                    except Exception as e:
                        log("refresh error: %r" % (e,))
            except Exception as e:
                log("loop error: %r" % (e,))
            time.sleep(1.5)

        RESULT.write_text(json.dumps({"ok": False, "reason": "timeout"}))
        log("TIMEOUT without login")


if __name__ == "__main__":
    main()

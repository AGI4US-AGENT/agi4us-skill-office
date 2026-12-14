"""160x80 dashboard renderer for the MSU2_MINI screen (Pillow -> RGB565).

Focus layout: only one agent is shown at a time (the most significant
waiting/running one, else the most recently active), using the full screen:

  row 1   <TOOL>  ● <state>          16 px
  row 2   <detail>                   16 px
  row 3   会话 <tokens> · <n> 轮      14 px
  bar     余¥54 [gauge] 54%   <HH:MM>  14 px on dark strip
          (unlimited accounts: ¥<spent>  <tokens>, no gauge)
          (Codex focused: GPT [gauge] NN% — its own OpenAI rate limit)

Every waiting state takes the whole screen as an approval panel: yellow
background, "审批" in the top row, the blocked tool name beside it. The
transcript says nothing while a prompt is open, so this state comes from the
PermissionRequest hook (<host>/.made68-status-light/pending.json), not from
the watchers. Explicit watcher input/permission requests use the same panel.

When every agent is offline the screen becomes a clock screensaver with
today's total and the subscription remaining gauge.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from watchers.base import AgentState, fmt_tokens

W, H = 160, 80
BAR_H = 18
RIGHT = W - 4

STATE_CN = {"running": "运行中", "waiting": "待审批", "idle": "空闲",
            "offline": "离线"}
STATE_COLOR = {"running": (0, 230, 0), "waiting": (255, 210, 0),
               "idle": (160, 160, 160), "offline": (90, 90, 90)}
FG = (235, 235, 235)
FG_DIM = (130, 130, 130)
TOK = (130, 205, 255)
BG = (0, 0, 0)
BAR_BG = (14, 14, 14)
TRACK = (30, 30, 30)
USED = (90, 90, 90)
SEP = (40, 40, 40)

# approval panel: a full yellow field reads as "blocked on you" from across
# the desk; every element on it is dark so contrast stays high
APPR_BG = (255, 196, 0)
APPR_FG = (24, 18, 0)
APPR_DIM = (120, 86, 0)
APPR_BAR = (236, 176, 0)
APPR_SEP = (214, 158, 0)


def _pct_color(pct: int) -> tuple[int, int, int]:
    """Fuel-gauge color by REMAINING percent."""
    if pct > 50:
        return (0, 200, 70)
    if pct > 20:
        return (255, 200, 0)
    return (255, 90, 60)


def _gauge(d: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int,
           pct: int) -> None:
    """Battery-style bar: colored remaining pct on the left, gray used on
    the right — the bar drains from the right as the quota is spent."""
    d.rectangle((x, y, x + w - 1, y + h - 1), fill=TRACK, outline=SEP)
    rem_w = round((w - 2) * max(0, min(100, pct)) / 100)
    if rem_w > 0:
        d.rectangle((x + 1, y + 1, x + rem_w, y + h - 2), fill=_pct_color(pct))
    if rem_w < w - 2:
        d.rectangle((x + 1 + rem_w, y + 1, x + w - 2, y + h - 2), fill=USED)

_font_cache: dict[int, ImageFont.FreeTypeFont] = {}
_font_path_cache: str | None | bool = False

# A CJK face is required for the Chinese labels. Windows ships Microsoft
# YaHei; common Linux installs have Noto CJK or WenQuanYi. MSU2_FONT overrides.
_FONT_FILES = {
    "nt": ("C:\\Windows\\Fonts\\msyh.ttc", "C:\\Windows\\Fonts\\msyh.ttf",
           "C:\\Windows\\Fonts\\simhei.ttf"),
    "posix": ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
              "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
              "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
              "/usr/share/fonts/truetype/arphic/uming.ttc",
              "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
              "/System/Library/Fonts/PingFang.ttc",
              str(Path.home() / ".local/share/fonts/NotoSansCJKsc-Regular.otf")),
}


def _font_path() -> str | None:
    """First usable CJK font; fontconfig lookup is the last resort."""
    global _font_path_cache
    if _font_path_cache is not False:
        return _font_path_cache
    candidates = list(_FONT_FILES["nt" if os.name == "nt" else "posix"])
    override = os.environ.get("MSU2_FONT")
    if override:
        candidates.insert(0, override)
    found = next((p for p in candidates if Path(p).is_file()), None)
    if found is None and shutil.which("fc-match"):
        try:
            result = subprocess.run(
                ["fc-match", "-f", "%{file}", "Noto Sans CJK SC:lang=zh-cn"],
                capture_output=True, text=True, timeout=5)
            path = result.stdout.strip()
            if path and Path(path).is_file():
                found = path
        except (OSError, subprocess.SubprocessError):
            found = None
    _font_path_cache = found
    return found


def _font(size: int) -> ImageFont.FreeTypeFont:
    if size not in _font_cache:
        path = _font_path()
        try:
            _font_cache[size] = ImageFont.truetype(path, size) if path \
                else ImageFont.load_default(size)
        except Exception:
            try:
                _font_cache[size] = ImageFont.load_default(size)
            except TypeError:  # Pillow < 10.1
                _font_cache[size] = ImageFont.load_default()
    return _font_cache[size]


def pick_active(states: list[AgentState]) -> AgentState | None:
    """The agent to show: waiting > running > idle; ties by most recent."""
    best: AgentState | None = None
    rank = {"waiting": 3, "running": 2, "idle": 1, "offline": 0}
    for st in states:
        if best is None:
            best = st
            continue
        r1, r2 = rank.get(st.state, 0), rank.get(best.state, 0)
        if r1 > r2 or (r1 == r2 and st.last_age < best.last_age):
            best = st
    return best if best is not None and best.state != "offline" else None


def sub_for(active: AgentState | None,
            sub: tuple[str, int | None]) -> tuple[str, int | None]:
    """Effective bottom-bar subscription tuple: Codex logs in with its own
    OpenAI account, so while Codex is focused the bar shows its subscription
    rate limit; other tools show the AGI4US balance."""
    if active is not None and active.rate_pct is not None:
        return ("GPT", active.rate_pct)
    return sub


def render(states: list[AgentState], sub: tuple[str, int | None] = ("", None),
           *, tick: int = 0, now: str = "",
           override: AgentState | None = None) -> Image.Image:
    """`override` is a hook/manual state (a live permission prompt); it wins
    over every watcher, including the clock screensaver."""
    if override is not None:
        if override.state == "waiting":
            return _approval_screen(override, sub_for(override, sub),
                                    tick=tick, now=now)
        return _focus_screen(override, sub_for(override, sub),
                             tick=tick, now=now)
    active = pick_active(states)
    if active is None:
        return _clock_screen(states, sub, now)
    if active.state == "waiting":
        return _approval_screen(active, sub_for(active, sub), tick=tick, now=now)
    return _focus_screen(active, sub_for(active, sub), tick=tick, now=now)


def _bar(d: ImageDraw.ImageDraw, sub: tuple[str, int | None], now: str, *,
         bg=BAR_BG, fg=FG, dim=FG_DIM) -> None:
    """Bottom strip: subscription amount + remaining gauge + clock."""
    f14 = _font(14)
    d.rectangle((0, H - BAR_H, W, H), fill=bg)
    text, pct = sub
    if pct is not None:
        # 余¥54 [gauge] 54% — the gauge shrinks to fit; the amount yields first
        pct_s = "%d%%" % pct
        am_w = d.textlength(text, font=f14)
        pct_w = d.textlength(pct_s, font=f14)
        clock_w = d.textlength(now, font=f14) if now else 0
        gauge_w = int(RIGHT - clock_w - 4 - (5 + am_w + 3 + pct_w + 3))
        x = 5
        if gauge_w >= 20:
            d.text((x, H - BAR_H + 2), text, font=f14, fill=fg)
            x += int(am_w) + 3
        else:
            gauge_w = int(RIGHT - clock_w - 4 - (5 + pct_w + 3))
        _gauge(d, x, H - BAR_H + 4, gauge_w, 10, pct)
        x += gauge_w + 3
        d.text((x, H - BAR_H + 2), pct_s, font=f14, fill=_pct_color(pct))
    elif text:
        d.text((5, H - BAR_H + 2), text, font=f14, fill=fg)
    if now:
        d.text((RIGHT, H - BAR_H + 2), now, font=f14, fill=dim, anchor="ra")


def _focus_screen(a: AgentState, sub: tuple[str, int | None], *,
                  tick: int, now: str) -> Image.Image:
    f16, f14 = _font(16), _font(14)
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # row 1: tool + blinking dot + state
    dot = STATE_COLOR[a.state]
    if a.state == "running" and tick % 2:
        dot = (0, 110, 0)
    d.ellipse((4, 8, 11, 15), fill=dot)
    d.text((16, 4), a.tool, font=f16, fill=FG)
    d.text((RIGHT, 6), STATE_CN.get(a.state, a.state), font=f14,
           fill=STATE_COLOR[a.state], anchor="ra")
    d.line((0, 22, W, 22), fill=SEP)

    # row 2: detail (large)
    d.text((5, 25), a.detail or "…", font=f16, fill=FG)
    d.line((0, 44, W, 44), fill=SEP)

    # row 3: the running session's cumulative consumption + turns
    # (falls back to today's totals when no session has been tracked yet)
    if a.sess_tokens or a.sess_turns:
        label, tk, tn = "会话", a.sess_tokens, a.sess_turns
    else:
        label, tk, tn = "今日", a.tokens_today, a.turns_today
    parts = [label + " " + fmt_tokens(tk)]
    if tn:
        parts.append(f"{tn}轮")
    d.text((5, 46), " · ".join(parts), font=f14, fill=TOK)

    _bar(d, sub, now)
    return img


def _approval_screen(a: AgentState, sub: tuple[str, int | None], *,
                     tick: int, now: str) -> Image.Image:
    """A permission prompt is open: yellow field, "审批" and the blocked tool.

    Deliberately not the dark focus layout: the whole screen changing colour is
    the signal, and the transcript cannot supply this state (it goes silent
    while the prompt waits)."""
    f26, f16, f14 = _font(26), _font(16), _font(14)
    img = Image.new("RGB", (W, H), APPR_BG)
    d = ImageDraw.Draw(img)

    # "审批" blinks its dot only — the yellow field itself stays steady so it
    # never reads as an error animation
    d.text((5, 1), "待审批", font=f26, fill=APPR_FG)
    if a.detail:
        detail = a.detail.removeprefix("等:").removeprefix("审批 ")
        while detail and d.textlength(detail, font=f14) > 44:
            detail = detail[:-1]
        d.text((W - 18, 8), detail, font=f14, fill=APPR_FG, anchor="ra")
    d.ellipse((W - 12, 4, W - 5, 11), fill=APPR_FG if tick % 2 else APPR_DIM)

    d.line((0, 31, W, 31), fill=APPR_SEP)
    d.text((5, 34), "等待你的确认", font=f16, fill=APPR_FG)
    d.line((0, 53, W, 53), fill=APPR_SEP)

    _bar(d, sub, now, bg=APPR_BAR, fg=APPR_FG, dim=APPR_DIM)
    return img


def _clock_screen(states: list[AgentState], sub: tuple[str, int | None],
                  now: str) -> Image.Image:
    """All agents offline: clock + today's usage + subscription gauge."""
    f30, f14 = _font(30), _font(14)
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    time_s = now if ":" in now else ""
    if time_s:
        d.text((W // 2, 20), time_s, font=f30, fill=FG, anchor="mm")
    text, pct = sub
    total = sum(s.tokens_today for s in states)
    line = "今日 " + fmt_tokens(total)
    if pct is None:
        line += " tok"
    else:
        line += " · 剩余 %d%%" % pct
    d.text((W // 2, 43), line, font=f14, fill=TOK, anchor="mm")
    if pct is not None:
        _gauge(d, 24, 54, W - 48, 7, pct)
    d.rectangle((0, H - BAR_H, W, H), fill=BAR_BG)
    d.text((5, H - BAR_H + 2), "待机", font=f14, fill=FG_DIM)
    if now and ":" in now:
        d.text((RIGHT, H - BAR_H + 2), now, font=f14, fill=FG_DIM, anchor="ra")
    return img

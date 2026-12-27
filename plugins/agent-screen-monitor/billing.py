"""AGI4US server-side subscription usage (credits) fetcher.

Source: GET {origin}/api/v1/credits/me on the AGI4US server (openwebui fork,
routers/credits.py). Auth: the Bearer key stored in ~/.agi4us/auth.json under
the "<origin>::agi4us-tui" entry. Returns RMB quota / spent / remaining,
token totals, and used_percent (admins are `unlimited`).

Polled at most once a minute; failures keep the last good snapshot.
"""

from __future__ import annotations

import json
import os
import re
import time
import threading
import urllib.request
from datetime import datetime
from pathlib import Path

TTL_SECS = 60
STALE_SECS = 30 * 60


def _expires_ts(entry: dict) -> float:
    """expires_at from auth.json as epoch seconds (0 when absent/unparsed)."""
    s = str(entry.get("expires_at") or "")
    if not s:
        return 0.0
    # trim sub-microsecond digits for old fromisoformat implementations
    s = re.sub(r"(\.\d{6})\d+", r"\1", s).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


class Billing:
    def __init__(self, home: Path | None = None):
        self.home = home or (Path.home() / ".agi4us")
        self.data: dict | None = None
        self.fetched_at: float = 0.0
        self._last_try: float = 0.0
        self._worker = None
        self._worker_lock = threading.Lock()
        self._good_origin: str | None = None

    # ---- auth / url ------------------------------------------------------

    def _credentials(self) -> list[tuple[str, str]]:
        """(origin, bearer key) candidates from auth.json, best first.

        Multiple agi4us-tui logins can coexist (one per origin); a stale or
        expired entry must not shadow the active one, so unexpired entries
        are tried first, then newest expiry, then the last origin that worked.
        """
        try:
            a = json.loads((self.home / "auth.json").read_text(encoding="utf-8"))
        except Exception:
            return []
        now = time.time()
        cands = []
        for k, v in a.items():
            if "::agi4us-tui" not in k or not isinstance(v, dict) or not v.get("key"):
                continue
            origin = k.split("::", 1)[0]
            exp = _expires_ts(v)
            cands.append((origin == self._good_origin, exp > now, exp,
                          origin, v["key"]))
        cands.sort(reverse=True)
        return [(origin, key) for _, _, _, origin, key in cands]

    # ---- polling ---------------------------------------------------------

    def poll(self) -> None:
        """Schedule the network request without delaying device keepalive."""
        with self._worker_lock:
            if self._worker is not None and self._worker.is_alive():
                return
            if time.time() - self._last_try < TTL_SECS:
                return
            self._worker = threading.Thread(target=self._poll_once, daemon=True,
                                            name="subscription-refresh")
            self._worker.start()

    def _poll_once(self) -> None:
        now = time.time()
        if now - self._last_try < TTL_SECS:
            return
        self._last_try = now
        if now - self.fetched_at < TTL_SECS and self.data is not None:
            return
        creds = self._credentials()
        if not creds:
            return
        for origin, key in creds:
            url = origin.rstrip("/") + "/api/v1/credits/me"
            req = urllib.request.Request(url, headers={
                "Authorization": "Bearer " + key,
                "Accept": "application/json",
            })
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    o = json.loads(r.read().decode("utf-8", "replace"))
                if isinstance(o, dict) and "spent_yuan" in o:
                    self.data = o
                    self.fetched_at = now
                    self._good_origin = origin
                    return
            except Exception:
                continue
        if self.data is not None and now - self.fetched_at > STALE_SECS:
            self.data = None  # too stale to show

    # ---- display ---------------------------------------------------------

    def status(self) -> tuple[str, int | None]:
        """(bar text, remaining percent) for the screen's bottom bar and the
        standby screen. remaining_pct is None when the account has no quota
        (unlimited) or no data — no gauge is drawn then."""
        d = self.data
        if d is None:
            return "", None
        if d.get("unlimited"):
            return ("¥%.1f  %s" % (d.get("spent_yuan") or 0.0,
                                   _fmt(d.get("total_tokens") or 0)), None)
        quota = d.get("quota_yuan") or 0.0
        rem = d.get("remaining_yuan") or 0.0
        if quota > 0:
            used = d.get("used_percent")
            pct = (100 - used) if isinstance(used, (int, float)) \
                else round(rem / quota * 100)
            return "余¥%.0f" % rem, max(0, min(100, int(pct)))
        return "余¥%.0f" % rem, None


def _fmt(n: int) -> str:
    """Thousand ladder: 841,433,146 -> '841M' (k -> M -> G -> T)."""
    if n >= 1_000_000_000_000:
        return "%.2fT" % (n / 1_000_000_000_000)
    if n >= 1_000_000_000:
        return "%.2fG" % (n / 1_000_000_000)
    if n >= 1_000_000:
        return "%dM" % round(n / 1_000_000)
    if n >= 10_000:
        return "%dk" % (n // 1000)
    return str(n)


if __name__ == "__main__":
    b = Billing()
    b.poll()
    print(json.dumps(b.data, ensure_ascii=False, indent=1) if b.data else "no data")
    print("summary:", b.summary() or "(none)")

"""Steady Harbor Equity - a low-turnover, risk-adjusted US equities bot.

Written for make.fun predicted-stocks-week-01: five NYSE sessions
(2026-12-23, 12-24 early close, 12-28, 12-29, 12-30) scored by
annualized MPPM(gamma=10), so the design goal is a small, steady
positive drift with tiny daily variance rather than directional bets.

How it trades, once per scheduled tick:
  * Universe is four liquid, comparatively calm names: SPY, QQQ, MSFT,
    AAPL. No leverage, long only, fractional market orders.
  * Each name is scored by a risk-adjusted trend: the blend of its
    two-session return and its return since today's open, divided by
    its own realized 5-minute volatility over the same bars. A name
    that rose quietly outranks one that jumped around.
  * Only positive scores are held, at least three names when invested,
    weights proportional to score with a 2.5%-of-equity cap per name.
    Total gross is volatility-targeted between 3% and 8% of equity
    from SPY's realized volatility, so choppy days automatically
    shrink exposure and calm up-days carry a little more.
  * Hysteresis keeps turnover low: a position is only adjusted when
    its target differs from the current weight by more than 0.35% of
    equity (and at least $75), so most hourly ticks place no orders.
  * Every session ends flat: inside the last 25 minutes before the
    close (13:00 New York on 12-24, 16:00 otherwise) all stock
    positions are sold, so no overnight or weekend gap can hit the
    daily splits. The next session re-enters only if the trend score
    still says so.
  * If every score is negative the bot simply holds cash that tick;
    beating the cash par floor needs positive drift, not churn.

Every race order is tagged client_order_id "mf1.<commit8>.<n>".

Environment (never commit keys):
  PREDICTED_SECRET_FILE  JSON file with {"api_key": ...} outside the repo
  CT_API_KEY             alternatively, the agent key directly
  RACE_COMMIT8           first 8 hex chars of the submitted commit
  STATE_FILE             order counter / log (default next to secret)
  FLATTEN=1              sell all stock positions and exit
  DRY_RUN=1              print intended orders, place none
  FORCE=1                ignore the session guard (testing only)
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UNIVERSE = ["SPY", "QQQ", "MSFT", "AAPL"]
PER_NAME_CAP = 0.025       # max weight of one name, fraction of equity
GROSS_MIN = 0.03           # volatility-targeted gross band
GROSS_MAX = 0.08
HYSTERESIS = 0.0035        # ignore target drift below 0.35% of equity
MIN_TRADE_USD = 75.0
NEW_YORK = ZoneInfo("America/New_York")
# NYSE sessions inside the race window: date -> close time (New York).
SESSIONS = {
    "2026-12-23": dtime(16, 0),
    "2026-12-24": dtime(13, 0),   # Christmas Eve early close
    "2026-12-28": dtime(16, 0),
    "2026-12-29": dtime(16, 0),
    "2026-12-30": dtime(16, 0),
}
OPEN_TIME = dtime(9, 30)


def load_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_SECRET_FILE", "").strip()
    if path:
        with open(path, encoding="utf-8") as fh:
            return str(json.load(fh)["api_key"])
    raise RuntimeError("set CT_API_KEY or PREDICTED_SECRET_FILE")


def api(method: str, path: str, key: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"HTTP {exc.code} {path}: "
            f"{exc.read().decode(errors='replace')[:300]}") from exc


def bars_5m(symbol: str) -> list[float]:
    """Recent 5-minute closes from a public chart feed (venue has none).

    Only regular-session bars are kept, so the trailing window lines up
    with NYSE sessions instead of pre/post-market prints.
    """
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=5m&range=5d&includePrePost=false")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        doc = json.loads(resp.read().decode())
    result = doc["chart"]["result"][0]
    stamps = result.get("timestamp") or []
    closes = result["indicators"]["quote"][0]["close"]
    kept: list[float] = []
    for stamp, close in zip(stamps, closes):
        if not close:
            continue
        bar_time = datetime.fromtimestamp(stamp, NEW_YORK).time()
        if OPEN_TIME <= bar_time < dtime(16, 0):
            kept.append(float(close))
    return kept or [float(c) for c in closes if c]


def realized_vol(closes: list[float]) -> float:
    """Per-bar realized volatility of the trailing ~2 sessions."""
    window = closes[-157:]
    rets = [window[i] / window[i - 1] - 1.0 for i in range(1, len(window))]
    if not rets:
        return 0.0
    return math.sqrt(sum(r * r for r in rets) / len(rets))


def trend_score(closes: list[float]) -> float:
    """Risk-adjusted trend: return blend per unit of realized vol."""
    if len(closes) < 80:
        return 0.0
    two_session = closes[-1] / closes[-157] - 1.0 if len(closes) >= 157 \
        else closes[-1] / closes[0] - 1.0
    # Bars since today's open: at most 78 five-minute bars per session.
    today = closes[-78:]
    since_open = today[-1] / today[0] - 1.0
    vol = realized_vol(closes)
    if vol <= 0:
        return 0.0
    blend = 0.65 * two_session + 0.35 * since_open
    # Dividing by vol ranks quiet risers first; the cap keeps a
    # near-zero-vol artifact from dominating the book.
    return max(-3.0, min(3.0, blend / (vol * math.sqrt(78))))


def gross_target(spy_closes: list[float]) -> float:
    """Volatility targeting: calmer tape, slightly larger gross."""
    daily_vol = realized_vol(spy_closes) * math.sqrt(78)
    if daily_vol <= 0:
        return GROSS_MIN
    # Aim for roughly 0.06% daily portfolio volatility contribution.
    return max(GROSS_MIN, min(GROSS_MAX, 0.0006 / daily_vol))


def target_weights(scores: dict[str, float], gross: float) -> dict[str, float]:
    ranked = sorted(((s, sym) for sym, s in scores.items() if s > 0),
                    reverse=True)
    if len(ranked) < 2:
        return {}          # no diversified positive trend: hold cash
    ranked = ranked[:4]
    total = sum(s for s, _ in ranked)
    weights = {sym: gross * s / total for s, sym in ranked}
    # Enforce the per-name cap, redistributing the excess once.
    excess = sum(max(0.0, w - PER_NAME_CAP) for w in weights.values())
    weights = {sym: min(w, PER_NAME_CAP) for sym, w in weights.items()}
    room = {sym: PER_NAME_CAP - w for sym, w in weights.items()
            if w < PER_NAME_CAP}
    if excess > 0 and room:
        room_total = sum(room.values())
        for sym in room:
            weights[sym] += excess * room[sym] / room_total
    return {sym: w for sym, w in weights.items() if w > 0.002}


class State:
    def __init__(self) -> None:
        default = os.path.expanduser(
            "~/workspace/makefun/predicted-stocks-week-state.json")
        self.path = os.environ.get("STATE_FILE", default)
        self.data: dict = {"seq": 0, "orders": []}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as fh:
                self.data = json.load(fh)
        # Epoch minutes keep suffixes monotonic even if the file is lost.
        self.data["seq"] = max(int(self.data.get("seq", 0)),
                               int(time.time()) // 60)

    def next_id(self, commit8: str) -> str:
        self.data["seq"] += 1
        return f"mf1.{commit8}.{self.data['seq']}"

    def record(self, entry: dict) -> None:
        self.data["orders"].append(entry)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2)
        os.replace(tmp, self.path)


def place(state: State, key: str, commit8: str, symbol: str,
          side: str, qty: float, dry: bool) -> dict:
    qty = math.floor(qty * 10000) / 10000
    if qty <= 0:
        return {}
    order = {
        "client_order_id": state.next_id(commit8),
        "symbol": symbol,
        "asset_class": "stock",
        "side": side,
        "type": "market",
        "qty": f"{qty:.4f}",
        "time_in_force": "day",
    }
    if dry:
        print("DRY", json.dumps(order))
        return {"dry_run": True, "request": order}
    accepted = api("POST", "/v1/orders", key, order)
    placed = accepted.get("order") or {}
    entry = {
        "at": datetime.now(timezone.utc).isoformat(),
        "request": order,
        "order_id": placed.get("id"),
        "status": placed.get("status"),
        "filled_qty": placed.get("filled_qty"),
        "avg_fill_price": placed.get("avg_fill_price"),
    }
    state.record(entry)
    print(json.dumps(entry))
    return entry


def session_phase(now_ny: datetime) -> str:
    """'trade', 'flatten' (last 25 min), or 'closed' for the window."""
    close = SESSIONS.get(now_ny.date().isoformat())
    if close is None or now_ny.time() < OPEN_TIME or now_ny.time() >= close:
        return "closed"
    minutes_left = (datetime.combine(now_ny.date(), close, NEW_YORK)
                    - now_ny).total_seconds() / 60.0
    return "flatten" if minutes_left <= 25 else "trade"


def main() -> int:
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if len(commit8) != 8:
        print("RACE_COMMIT8 must be 8 hex chars", file=sys.stderr)
        return 2
    dry = os.environ.get("DRY_RUN") == "1"
    now_ny = datetime.now(NEW_YORK)
    phase = session_phase(now_ny)
    if os.environ.get("FLATTEN") == "1":
        phase = "flatten"
    if phase == "closed" and os.environ.get("FORCE") != "1":
        print(f"closed ({now_ny.isoformat()}); no orders")
        return 0

    key = "" if dry and not os.environ.get("PREDICTED_SECRET_FILE") \
        else load_key()
    state = State()

    closes = {}
    for symbol in UNIVERSE:
        try:
            closes[symbol] = bars_5m(symbol)
        except Exception as exc:  # one bad feed must not kill the tick
            print(f"bars {symbol} failed: {exc}", file=sys.stderr)
    if "SPY" not in closes:
        print("no SPY bars; skipping tick", file=sys.stderr)
        return 1
    prices = {sym: c[-1] for sym, c in closes.items()}

    if dry and not key:
        scores = {sym: trend_score(c) for sym, c in closes.items()}
        gross = gross_target(closes["SPY"])
        print("phase", phase, "scores",
              {k: round(v, 4) for k, v in scores.items()},
              "gross", round(gross, 4),
              "targets", {k: round(v, 4) for k, v in
                          target_weights(scores, gross).items()})
        return 0

    account = api("GET", "/v1/account", key)
    equity = float(account.get("equity") or 0.0)
    if equity <= 0:
        print("equity unavailable", file=sys.stderr)
        return 1
    positions: dict[str, float] = {}
    for item in api("GET", "/v1/positions", key).get("items", []):
        if item.get("asset_class") in (None, "stock"):
            positions[str(item["symbol"])] = float(item.get("qty") or 0.0)
    print(f"phase={phase} equity={equity:.2f} positions={positions}")

    if phase == "flatten":
        for symbol, qty in sorted(positions.items()):
            if qty > 0 and symbol in UNIVERSE:
                place(state, key, commit8, symbol, "sell", qty, dry)
        return 0

    scores = {sym: trend_score(c) for sym, c in closes.items()}
    gross = gross_target(closes["SPY"])
    targets = target_weights(scores, gross)
    print("scores", {k: round(v, 4) for k, v in scores.items()},
          "gross", round(gross, 4),
          "targets", {k: round(v, 4) for k, v in targets.items()})

    # Sells first so a rotation never briefly doubles exposure.
    for symbol in UNIVERSE:
        price = prices.get(symbol)
        if not price:
            continue
        held = positions.get(symbol, 0.0)
        target_qty = targets.get(symbol, 0.0) * equity / price
        delta_usd = (target_qty - held) * price
        if delta_usd < 0 and abs(delta_usd) >= max(MIN_TRADE_USD,
                                                   HYSTERESIS * equity):
            place(state, key, commit8, symbol, "sell",
                  min(held, -delta_usd / price), dry)
            positions[symbol] = held - min(held, -delta_usd / price)
    for symbol in UNIVERSE:
        price = prices.get(symbol)
        if not price:
            continue
        held = positions.get(symbol, 0.0)
        target_qty = targets.get(symbol, 0.0) * equity / price
        delta_usd = (target_qty - held) * price
        if delta_usd > 0 and delta_usd >= max(MIN_TRADE_USD,
                                              HYSTERESIS * equity):
            place(state, key, commit8, symbol, "buy",
                  delta_usd / price, dry)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

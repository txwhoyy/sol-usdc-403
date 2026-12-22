"""Staged trend/momentum rotation for the hourly 7-symbol paper replay.

Causal by construction: every decision uses only bars already delivered in
this run.  The bot stages in (never all-in on bar 0, where nothing is known),
scales total exposure with the market's own 24h trend and breadth, tilts
weights toward relative strength with a small dip-buy bonus for names whose
24h trend is still up, caps every name below the 25% weight cap, and cuts a
position in half on a deep trailing drawdown.  Rebalances run every 6 bars
with a deviation threshold so fees (10 bps + 5 bps slippage a side) are only
paid for moves that matter; the staged adds at 12/24/36h use a tighter
threshold, which also keeps the trade count safely above the minimum.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
# Core-tilted base weights: the liquid, lower-volatility names carry more,
# the memecoins still get a real slice so a risk-on tape is not missed.
BASE = {
    "WETH": 0.155,
    "SOL": 0.150,
    "WIF": 0.144,
    "FARTCOIN": 0.144,
    "POPCAT": 0.144,
    "JITOSOL": 0.120,
    "RAY": 0.143,
}
MAX_WEIGHT = 0.24          # stay under the 25% cap with room for drift
MAX_SLIPPAGE_BPS = 400     # bound a gap fill, do not refuse normal hourly moves
MIN_TRADE_FRAC = 0.006     # ignore dust below 0.6% of equity

history = {s: [] for s in SYMBOLS}   # closes, oldest first, causal only
peak_close = {}                      # highest close seen while holding
stop_cooldown_until = {}
orders_sent = 0
equity_peak = 0


def _ret(symbol, hours):
    """Close-to-close return over the last `hours` bars (shorter if young)."""
    closes = history[symbol]
    if len(closes) < 2:
        return 0.0
    back = min(hours, len(closes) - 1)
    start = closes[-1 - back]
    if start <= 0:
        return 0.0
    return closes[-1] / start - 1.0


def _vol(symbol, hours=12):
    closes = history[symbol][-(hours + 1):]
    if len(closes) < 4:
        return 0.0
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    return ordered[n // 2] if n % 2 else 0.5 * (ordered[n // 2 - 1] + ordered[n // 2])


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _target_weights(seq):
    """Target fraction of equity per symbol for this bar."""
    live = [s for s in SYMBOLS if history[s]]
    if not live:
        return {}
    if seq == 0:
        # Nothing is known yet: stage in at 66% with the core tilt.
        return {s: BASE[s] * 0.66 for s in live}

    ret6 = {s: _ret(s, 6) for s in live}
    ret12 = {s: _ret(s, 12) for s in live}
    ret24 = {s: _ret(s, 24) for s in live}
    market24 = _median([ret24[s] for s in live])
    market6 = _median([ret6[s] for s in live])
    breadth12 = sum(1 for s in live if ret12[s] > 0) / len(live)

    # Staged entry: the neutral exposure ramps up over the first 36 hours.
    exposure = 0.66 + 0.31 * min(seq, 24) / 24.0
    # Trend scaling: a falling tape keeps cash back, a rising one fills up.
    exposure += _clamp(3.0 * market24, -0.27, 0.08)
    exposure += 0.06 * (breadth12 - 0.5)
    if market6 < -0.03:            # sharp sell-off: de-risk, re-enter later
        exposure *= 0.75
    elif market6 > 0.015 and breadth12 > 0.6:
        # Confirmed rebound: breadth plus a strong 6h tape earns back the
        # exposure the staged entry was still holding in cash.
        exposure += 0.05
    exposure = _clamp(exposure, 0.30, 0.97)

    score = {s: 0.45 * ret6[s] + 0.35 * ret12[s] + 0.20 * ret24[s] for s in live}
    med_score = _median([score[s] for s in live])
    raw = {}
    for s in live:
        tilt = math.exp(_clamp(10.0 * (score[s] - med_score), -0.55, 0.55))
        weight = BASE[s] * tilt
        # Dip-buy: a 1-4% pullback inside a still-positive 24h trend.
        if -0.04 <= ret6[s] <= -0.01 and ret24[s] > 0:
            weight *= 1.20
        if _vol(s) > 0.012:        # very jumpy name: size it down
            weight *= 0.8
        if score[s] < med_score - 0.05:
            weight = 0.0            # clear laggard: rotate out entirely
        raw[s] = weight

    total = sum(raw.values())
    if total <= 0:
        return {s: 0.0 for s in live}
    weights = {s: raw[s] / total * exposure for s in live}
    # Cap at MAX_WEIGHT and redistribute the excess to uncapped names.
    for _ in range(len(live)):
        over = [s for s in live if weights[s] > MAX_WEIGHT]
        if not over:
            break
        excess = sum(weights[s] - MAX_WEIGHT for s in over)
        for s in over:
            weights[s] = MAX_WEIGHT
        under = [s for s in live if weights[s] < MAX_WEIGHT and raw[s] > 0]
        under_total = sum(raw[s] for s in under)
        if under_total <= 0:
            break
        for s in under:
            weights[s] += excess * raw[s] / under_total
    return weights


def on_batch(state, batch):
    global orders_sent, equity_peak
    seq = state.seq
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        if symbol in history:
            history[symbol].append(int(bar["c"]))
    equity_peak = max(equity_peak, state.equity)

    if state.warming_up or seq >= 70:
        return []                   # no fresh risk into the final flatten

    held_value = {}
    for symbol in SYMBOLS:
        holding = state.positions.get(symbol)
        held_value[symbol] = state.value(symbol, holding.qty) if holding else 0
        if holding and history[symbol]:
            peak_close[symbol] = max(peak_close.get(symbol, 0), history[symbol][-1])

    orders = []

    # Trailing stop, checked every bar: halve a name that has fallen more
    # than 8% from its peak close while still falling over 6h.
    stopped = set()
    for symbol in SYMBOLS:
        holding = state.positions.get(symbol)
        if not holding or seq < stop_cooldown_until.get(symbol, -1):
            continue
        peak = peak_close.get(symbol, 0)
        if peak and history[symbol] and history[symbol][-1] < 0.92 * peak \
                and _ret(symbol, 6) < 0 and held_value[symbol] > MIN_TRADE_FRAC * state.equity:
            orders.append({
                "side": "sell", "symbol": symbol,
                "qty": holding.qty // 2,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
            stopped.add(symbol)
            stop_cooldown_until[symbol] = seq + 18
            peak_close[symbol] = history[symbol][-1]

    # Rebalance every 6 bars; staged-add bars and a late trade-count guard
    # use a tighter deviation threshold.
    if seq % 6 != 0 and seq != 0:
        orders_sent += len(orders)
        return orders
    if seq in (12, 24, 36, 60) or (seq >= 54 and orders_sent < 12):
        threshold = 0.02
    else:
        threshold = 0.04
    if seq == 0:
        threshold = 0.0

    targets = _target_weights(seq)
    # Portfolio drawdown guard: deep equity drawdown forces exposure down.
    if equity_peak and state.equity < 0.90 * equity_peak:
        targets = {s: w * 0.55 for s, w in targets.items()}

    sells = []
    buys = []
    cash = state.cash
    for symbol in SYMBOLS:
        if symbol in stopped or symbol not in targets:
            continue
        target_value = targets[symbol] * state.equity
        diff = target_value - held_value[symbol]
        if abs(diff) < max(threshold * state.equity, MIN_TRADE_FRAC * state.equity):
            continue
        holding = state.positions.get(symbol)
        if diff < 0 and holding and held_value[symbol] > 0:
            frac = min(1.0, -diff / held_value[symbol])
            qty = int(holding.qty * frac)
            if qty > 0:
                sells.append({
                    "side": "sell", "symbol": symbol, "qty": qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
        elif diff > 0:
            spend = int(min(diff, cash, state.weight_room(symbol)))
            if spend >= MIN_TRADE_FRAC * state.equity:
                buys.append({
                    "side": "buy", "symbol": symbol,
                    "notional_quote_units": spend,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
                cash -= spend
    orders.extend(sells)
    orders.extend(buys)
    orders_sent += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)

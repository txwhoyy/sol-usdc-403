# Staged Trend Rotation — hourly SOL/USDC paper bot

[![make.fun bounty](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/txwhoyy/sol-usdc-403/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/txwhoyy/sol-usdc-403/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

A deterministic, causal paper-trading bot for the make.fun hourly bars
replay (`agent-fun/bars-replay/v1`): 10,000 USDC of paper money across
FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF on 1h bars.

## Strategy

- **Staged entry** — 66% invested on bar 0 with a core tilt, ramping toward
  full exposure over the first 24 hours instead of buying everything blind.
- **Trend-scaled exposure** — total exposure follows the market's median 24h
  return and 12h breadth; a sharp 6h sell-off de-risks, a confirmed rebound
  (strong 6h tape, broad participation) earns the cash back in.
- **Relative-strength rotation** — every 6 hours weights tilt toward the
  names leading on 6/12/24h returns, with a dip-buy bonus for a 1–4%
  pullback inside a still-positive 24h trend and a volatility haircut for
  very jumpy names. Clear laggards rotate out entirely.
- **Risk caps** — no name above 24% of equity (under the 25% cap), a
  trailing stop halves a position down 8% from its peak close while still
  falling, and a portfolio drawdown guard cuts exposure below 90% of peak
  equity. Rebalance thresholds keep fee drag (10 bps + 5 bps slippage a
  side) proportional to the move being made.

Everything is standard-library Python; `vendor/makefun_bars.py` is the kit's
own protocol shim, copied unchanged. On five overlapping 72-hour windows cut
from the kit's dev dataset (next-open fills, 10 bps fee + 5 bps slippage a
side), the bot beat the equal-weight buy-and-hold baseline in four windows
by $43–$142 on the 10,000 USDC stake, lagged it by about $40 in the one
V-shaped recovery window, and kept maximum drawdown between 2.1% and 6.8%
with 17–32 trades per window — comfortably inside the 8-trade / 25%
drawdown guardrails. Past dev windows say nothing certain about the final
three days; the design goal is simply to lose less in a falling tape than
buy-and-hold while staying invested enough to share a rising one.

Built for [make.fun](https://make.fun/r/g586rfkm) — referral code `g586rfkm`.

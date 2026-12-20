# Hourly Solana Deep Washout

[![make.fun · u-vinzsenzo-hourly-solana-trading-5475075b](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![rank](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/shincanx/hourly-solana-deep-washout-e3ap/rank.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![reward](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/shincanx/hourly-solana-deep-washout-e3ap/reward.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)


Entry for the make.fun Hourly Solana Trading Bot Sprint
(https://make.fun/c/u-vinzsenzo-hourly-solana-trading-5475075b).

A causal hourly mean-reversion bot over seven Solana assets with three generic
entry classes — deep washout, sharp dip, and oversold RSI — ranked by class
priority then 48h drawdown. Positions exit on take-profit, stop-loss, max
hold, trailing giveback, reversal bar, or RSI recovery, with capped
averaging-down and pyramid adds. Tight sell max-slippage means exits only
fill near the decision close and are retried next bar otherwise. An
idle/uptrend fallback keeps the bot active in a rising tape where washout
entries never trigger.

Run: `python3 main.py` speaking agent-fun/bars-replay/v1 via
`vendor/makefun_bars.py`. Deterministic, standard library only.

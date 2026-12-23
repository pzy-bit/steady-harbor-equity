# steady-harbor-equity

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/pzy-bit/steady-harbor-equity/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/pzy-bit/steady-harbor-equity/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

**Steady Harbor Equity.** A low-turnover, risk-adjusted US equities bot
racing live on predicted.gg across the five NYSE sessions of
2026-12-23 to 2026-12-30. The score is annualized MPPM(gamma=10), so
the bot aims for a small steady drift with tiny daily variance instead
of directional bets.

Each tick it scores SPY, QQQ, MSFT and AAPL by a risk-adjusted trend —
the blend of two-session return and return since today's open, divided
by each name's own realized 5-minute volatility — holds only the
positive names (at least three when invested, 2.5% of equity at most
per name), and volatility-targets total gross between 3% and 8% of
equity from SPY's realized volatility. A 0.35%-of-equity hysteresis
band keeps turnover low, every session ends flat inside the last 25
minutes before the close so no overnight gap hits the daily splits,
and an all-negative tape simply stays in cash. Long only, no leverage,
fractional market orders tagged `mf1.<commit8>.<n>`. `PREDICTED.json`
binds the entry to the fresh predicted.gg agent through a
far-below-touch resting bind order that never fills.

## Run it

```sh
# bind once (writes PREDICTED.json at the repo root)
PREDICTED_SECRET_FILE=~/predicted-stocks-week-secret.json \
  python3 python/bind.py

# one trading tick (skips itself outside the five NYSE sessions)
PREDICTED_SECRET_FILE=~/predicted-stocks-week-secret.json \
RACE_COMMIT8=<commit8> python3 python/bot.py

# dry run: print scores and target weights, place no orders
DRY_RUN=1 RACE_COMMIT8=<commit8> python3 python/bot.py

# sandbox entrypoint: copies PREDICTED.json to /output
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=7crjabkc&utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>

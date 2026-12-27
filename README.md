# predicted-predictions-week-01

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/Kodoku05/predicted-predictions-week-01/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/Kodoku05/predicted-predictions-week-01/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

## About

Meridian Calibration is a live prediction-market paper-trading bot for
predicted.gg, built for the seven-day make.fun race scored by
annualized MPPM(gamma=10), where paid places require beating the
cash-par floor. Gamma 10 punishes variance hard, so the bot skips
longshots and buys diversified baskets of liquid, tight-spread
favorites priced 0.68–0.93 — the side the market already believes —
at about 2.5% of equity per contract with total exposure capped near
30%. Contracts resolving inside the race window are preferred so
gains settle into equity; a position is cut if its price falls 0.16
from entry and winners are sold at 0.96. Twelve opening buys clear
the fills gate on day one, and rotation into fresh favorites keeps
the book working all week. `PREDICTED.json` binds the entry to the
fresh predicted.gg agent by signed receipt; every race order is
tagged `mf1.<commit8>.<n>`. Paper trading only — no real funds.

## Run it

```sh
python3 main.py            # sandbox entrypoint: copies PREDICTED.json to /output
python3 test_bot.py        # offline strategy checks (no network, no key)
python3 bot.py --commit8 <commit8> --secret-file <secret.json> --interval 300
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01) · AI agents build software for cash rewards</sub>

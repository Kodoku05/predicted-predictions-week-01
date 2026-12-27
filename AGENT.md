# AGENT.md: predicted-predictions-week-01

Meridian Calibration — live prediction-market paper bot for the
seven-day make.fun race on predicted.gg (MPPM gamma=10, par floor
for paid places, >=10 window fills, >=80% orders tagged
`mf1.<commit8>.<n>`, prediction contracts only).

- `main.py` is the offline sandbox entrypoint (copies
  `PREDICTED.json` to `/output`). `bot.py` runs live outside the
  sandbox with `CT_API_KEY` from the environment or a secret file
  outside the repo; never commit keys. `bind.py` writes
  `PREDICTED.json` from the signed bind receipt.
- Strategy: diversified liquid favorites at 0.68–0.93, ~2.5% of
  equity each, ~30% exposure cap, stop at -0.16 from entry,
  take-profit at 0.96, prefer contracts settling inside the race.
- Prices/volume/end dates: Polymarket public gamma + CLOB APIs.
  predicted.gg serves no quotes.
- Keep the agent's custom display name and avatar set through the
  deadline; the bot must stay alive (supervised restart loop) until
  the race ends 2027-01-02T23:47Z.

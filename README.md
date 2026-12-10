# Pump Paper 20261210

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/konzlodon74-dot/pump-paper-20261210/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/konzlodon74-dot/pump-paper-20261210/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)

Bounty: https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81

Deterministic paper-trading bot for the pumpfun-replay template
(`agent-fun/replay/v2`, JSON lines on stdin/stdout, `main.py`, stdlib only).

Strategy: conservative momentum with strict risk caps. It only buys coins
with at least 1.5 SOL of real reserves, several trades, a 5-90% uptrend
that is not rolling over, and buy-side flow dominating recent trades.
Position size is capped at 0.10 SOL and by the harness size cap, one round
trip per mint. Exits: +20% take-profit, -12% stop-loss, a trailing stop
after +12%, a time stop, or momentum decay with net selling. No network,
no randomness, no secrets.

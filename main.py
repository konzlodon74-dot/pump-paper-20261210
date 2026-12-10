#!/usr/bin/env python3
"""Conservative momentum paper-trading bot for agent-fun/replay/v2.

Self-contained: reads hello/batch/done JSON lines on stdin, writes one
reply line per batch on stdout. Deterministic, no network, no randomness.

Idea: only buy coins that already have real liquidity and a proven
uptrend with buy-side flow, in small capped size, one round trip per
mint, and leave quickly on take-profit, stop-loss, trailing give-back
or a time stop. Fees are roughly 1.25% per side, so entries need a
real move, not noise, and exits must not linger.
"""
import json
import sys
from collections import deque

SOL = 1_000_000_000
STAKE = 100_000_000            # 0.10 SOL target per position
MIN_BUY = 15_000_000           # above the 0.01 SOL round-trip bar
MIN_REAL_QUOTE = 1_500_000_000  # 1.5 SOL real reserves before entry
TAKE_PROFIT = 1.20
STOP_LOSS = 0.88
TRAIL_ARM = 1.12               # trailing stop arms at +12%
TRAIL_GIVEBACK = 0.93          # exit if price falls 7% from peak
TIME_STOP_SLOTS = 3000         # ~20 minutes at ~0.4s/slot
BUY_SLIPPAGE_BPS = 1200
SELL_SLIPPAGE_BPS = 1500


class Coin:
    __slots__ = ("mint", "price", "real_quote", "trades", "complete",
                 "first_slot", "last_slot", "prices", "flow", "last_buy")

    def __init__(self, mint, slot):
        self.mint = mint
        self.price = 0.0
        self.real_quote = 0
        self.trades = 0
        self.complete = False
        self.first_slot = slot
        self.last_slot = slot
        self.prices = deque(maxlen=40)   # one sample per batch it trades in
        self.flow = deque(maxlen=24)     # signed lamports of recent trades
        self.last_buy = False


class Bot:
    def __init__(self, hello):
        self.caps = hello["caps"]
        self.cash = int(hello["capital"]["lamports"])
        self.coins = {}
        self.positions = {}       # mint -> (token_amount, cost_lamports)
        self.pending = {}         # client_id -> mint
        self.pending_mints = set()
        self.bought = set()       # one round trip per mint, ever
        self.entry = {}           # mint -> dict(price, slot, peak)
        self.seq = 0
        self.counter = 0

    def coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = self.coins[mint] = Coin(mint, slot)
        return c

    @staticmethod
    def reserves(c, ev):
        vt = int(ev.get("virtual_token_reserves") or 0)
        vq = int(ev.get("virtual_quote_reserves") or 0)
        if vt > 0 and vq > 0:
            c.price = vq / vt
        c.real_quote = int(ev.get("real_quote_reserves") or 0)

    def apply(self, batch):
        self.seq = batch["seq"]
        slot = batch["slot"]
        for f in batch.get("fills", []):
            mint = self.pending.pop(f["client_id"], None)
            if mint:
                self.pending_mints.discard(mint)
        acct = batch["account"]
        self.cash = int(acct["cash_lamports"])
        self.positions = {
            p["mint"]: (int(p["token_amount"]), int(p["cost_lamports"]))
            for p in acct["positions"] if int(p["token_amount"]) > 0
        }
        for m in batch.get("marks", []):
            c = self.coin(m["mint"], m["slot"])
            if m["slot"] >= c.last_slot:
                self.reserves(c, m)
                c.last_slot = m["slot"]
        traded = set()
        for ev in batch.get("events", []):
            kind = ev["event"]
            c = self.coin(ev["mint"], ev["slot"])
            if kind == "CompleteEvent":
                c.complete = True
            elif kind == "CreateEvent":
                self.reserves(c, ev)
                c.real_quote = 0
            elif kind == "TradeEvent":
                self.reserves(c, ev)
                c.trades += 1
                c.last_slot = ev["slot"]
                c.last_buy = bool(ev.get("is_buy"))
                amt = int(ev.get("quote_amount") or ev.get("sol_amount") or 0)
                c.flow.append(amt if c.last_buy else -amt)
                traded.add(c.mint)
        for mint in traded:
            c = self.coins[mint]
            if c.price > 0:
                c.prices.append(c.price)

    def order(self, side, mint, amount):
        self.counter += 1
        cid = "o%d" % self.counter
        key = "quote_lamports" if side == "buy" else "token_amount"
        bps = BUY_SLIPPAGE_BPS if side == "buy" else SELL_SLIPPAGE_BPS
        self.pending[cid] = mint
        self.pending_mints.add(mint)
        return {"side": side, "client_id": cid, "mint": mint,
                key: str(amount), "max_slippage_bps": bps}

    def exits(self, slot, budget):
        orders = []
        for mint in sorted(self.positions):
            if len(orders) >= budget or mint in self.pending_mints:
                continue
            c = self.coins.get(mint)
            tokens, cost = self.positions[mint]
            if c is None or c.price <= 0 or cost <= 0:
                continue
            value = tokens * c.price
            ratio = value / cost
            e = self.entry.setdefault(
                mint, {"price": c.price, "slot": slot, "peak": ratio})
            e["peak"] = max(e["peak"], ratio)
            held = slot - e["slot"]
            leave = (
                ratio >= TAKE_PROFIT
                or ratio <= STOP_LOSS
                or (e["peak"] >= TRAIL_ARM and ratio <= e["peak"] * TRAIL_GIVEBACK)
                or held >= TIME_STOP_SLOTS
                or (held >= 700 and ratio < 0.97 and sum(c.flow) < 0)
            )
            if leave and not c.complete:
                orders.append(self.order("sell", mint, tokens))
        return orders

    def score(self, c, slot):
        """Entry score, or None if the coin fails any hard filter."""
        if (c.complete or c.mint in self.bought or c.mint in self.positions
                or c.mint in self.pending_mints or c.price <= 0):
            return None
        if c.trades < 6 or c.real_quote < MIN_REAL_QUOTE or not c.last_buy:
            return None
        if slot - c.last_slot > 60:            # stale: flow has moved on
            return None
        if len(c.prices) < 3:
            return None
        lookback = c.prices[0]
        momentum = c.price / lookback - 1.0
        # The guardrail needs 20 distinct round trips: if the pace is slow
        # late in the run, accept a smaller (still positive) trend.
        slow = self.seq > 4000 and len(self.bought) < 15
        min_momentum = 0.03 if slow else 0.05
        # Need a real uptrend, but refuse to chase a vertical blow-off.
        if momentum < min_momentum or momentum > 0.90:
            return None
        recent = c.price / c.prices[-3] - 1.0
        if recent < -0.02:                     # already rolling over
            return None
        buys = sum(x for x in c.flow if x > 0)
        sells = -sum(x for x in c.flow if x < 0)
        flow_ratio = 1.2 if slow else 1.4
        if buys <= 0 or buys < flow_ratio * sells:  # buy flow must dominate
            return None
        cap = c.real_quote * self.caps["max_order_bps_of_real_reserve"] // 10000
        if min(STAKE, cap) < MIN_BUY:
            return None
        return momentum + min(buys, 3 * SOL) / (10 * SOL)

    def entries(self, slot, budget, open_slots):
        ranked = []
        for c in self.coins.values():
            s = self.score(c, slot)
            if s is not None:
                ranked.append((-s, c.mint))
        ranked.sort()
        orders = []
        spent = 0
        for _, mint in ranked:
            if len(orders) >= min(budget, open_slots):
                break
            c = self.coins[mint]
            cap = c.real_quote * self.caps["max_order_bps_of_real_reserve"] // 10000
            amount = min(STAKE, cap * 95 // 100)
            if amount < MIN_BUY or spent + amount > self.cash // 2:
                continue
            orders.append(self.order("buy", mint, amount))
            self.bought.add(mint)
            self.entry[mint] = {"price": c.price, "slot": slot, "peak": 1.0}
            spent += amount
        return orders

    def decide(self, batch):
        slot = batch["slot"]
        budget = int(self.caps["max_orders_per_batch"])
        orders = self.exits(slot, budget)
        committed = len(set(self.positions) | {
            m for m in self.pending_mints if m not in self.positions})
        open_slots = int(self.caps["max_open_positions"]) - committed
        if open_slots > 0 and len(orders) < budget:
            orders += self.entries(slot, budget - len(orders), open_slots)
        return orders


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            bot.apply(msg)
            reply = {"type": "reply", "seq": msg["seq"],
                     "orders": bot.decide(msg)}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()

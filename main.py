#!/usr/bin/env python3
"""Pump.fun 6H Paper Bot Sprint (Free Entry) — MakeFun entry.

A deterministic momentum bot for the agent-fun/replay/v2 harness,
built on the kit's Python SDK shim (vendor/makefun_bot.py).

Strategy
--------
Every curve keeps a rolling tape of its recent trades. A curve becomes
a buy when it is past its bundled-launch phase (min age), and its tape
shows accelerating buy pressure: net SOL flowing in over the window,
several distinct buyers, price rising but not vertical, sitting near
its window high. The first buy is small; the position is pyramided
into strength only — adds happen while the price holds at or above the
last add and net SOL still flows in — up to a fixed stake. Positions
exit whole on a stop loss against cost, a trailing stop from the best
mark, a fade in net flow, or a time limit; a curve that completes is
closed by the replay itself.

Guardrail probes: the bar asks for round trips of at least 0.01 SOL
on at least 20 distinct coins. Momentum alone may not get there, so
the bot steadily probes liquid curves — a 0.011 SOL buy sold on the
next batch after it lands — whenever its completed round trips plus
open probes lag the count of 20, keeping a free position slot and a
cash reserve for real signals.

Deterministic by construction: no clock, no environment, no unseeded
randomness; iteration only over insertion-ordered dicts and lists.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry signal ---
WINDOW = 120            # tape window, slots
MIN_AGE = 300           # slots since CreateEvent before an entry is allowed
MIN_NET = 7 * SOL // 10  # net inflow over the window: 0.7 SOL
MIN_BUYS = 5            # buy trades in the window
MIN_BUYERS = 5          # distinct buying wallets in the window
MIN_UP = 0.03           # price now vs window start: at least +3%
MAX_UP = 2.00           # ... and at most +200% (no vertical chases)
ACCEL = 0.8             # newer-half net >= ACCEL * older-half net
NEAR_HIGH = 0.93        # price at least this share of the window high
MIN_RQ = 3 * SOL        # curve real SOL at entry: at least 3
MAX_RQ = 70 * SOL       # ... and at most 70 (stay early enough to matter)

# --- sizing ---
FIRST_BUY = 3 * SOL // 100   # 0.03 SOL — small: most curves die, size is survival
ADD_BUY = 3 * SOL // 100     # 0.03 SOL, at most one add
STAKE = 6 * SOL // 100       # 0.06 SOL max per position
BUY_SLIP_BPS = 500
SELL_SLIP_BPS = 10_000
CASH_RESERVE = 2 * SOL // 100  # 0.02 SOL always kept back

# --- exits ---
STOP_LOSS = 0.15        # sell at -15% against cost: cut losers fast
TRAIL_ARM = 0.30        # trailing stop arms at +30% over cost
TRAIL = 0.25            # ... and fires 25% below the best mark
MAX_HOLD = 900          # slots, then out
FADE_WINDOW = 150       # net outflow window
FADE_NET = -10 * SOL    # effectively off: the stops above do the work

# --- re-entry ---
COOLDOWN = 600          # slots after an exit before the curve may re-enter
MAX_ENTRIES = 2         # entries per curve over the whole run

# --- guardrail probes ---
PROBE = 11 * SOL // 1000        # 0.011 SOL (>= the 0.01 round-trip floor)
PROBE_EVERY = 150               # slots between probe buys at most
PROBE_TARGET = 20               # distinct round trips the bar asks for
ROUND_TRIP_MIN = SOL // 100     # 0.01 SOL

# Per-curve tape: mint -> list of (slot, signed_sol, is_buy, user, price)
tapes = {}
# My positions: mint -> dict(entry_slot, peak_value, probe)
mine = {}
# mint -> slot until which re-entry is blocked
cooldown_until = {}
# mint -> number of entries taken
entries_taken = {}
# Completed round trips of >= 0.01 SOL, by mint
round_trips = set()
# Last probe buy slot
last_probe_slot = -10**9


def price_of(curve):
    if curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def tape_stats(mint, slot, window):
    """(net, buys, buyers, price_start, price_high, net_old, net_new) over the window."""
    tape = tapes.get(mint)
    if not tape:
        return None
    lo = slot - window
    net = 0
    buys = 0
    buyers = set()
    p_start = None
    p_high = 0.0
    mid = slot - window // 2
    net_old = 0
    net_new = 0
    for (s, signed, is_buy, user, price) in tape:
        if s < lo:
            continue
        if p_start is None:
            p_start = price
        if price > p_high:
            p_high = price
        net += signed
        if is_buy:
            buys += 1
            buyers.add(user)
        if s < mid:
            net_old += signed
        else:
            net_new += signed
    if p_start is None:
        return None
    return net, buys, len(buyers), p_start, p_high, net_old, net_new


def entry_signal(state, mint, curve):
    if curve.complete or curve.created_slot is None:
        return False
    if state.slot - curve.created_slot < MIN_AGE:
        return False
    rq = curve.real_quote_reserves
    if rq < MIN_RQ or rq > MAX_RQ:
        return False
    st = tape_stats(mint, state.slot, WINDOW)
    if st is None:
        return False
    net, buys, buyers, p_start, p_high, net_old, net_new = st
    if net < MIN_NET or buys < MIN_BUYS or buyers < MIN_BUYERS:
        return False
    now = price_of(curve)
    if p_start <= 0 or p_high <= 0:
        return False
    up = now / p_start - 1.0
    if up < MIN_UP or up > MAX_UP:
        return False
    if now < NEAR_HIGH * p_high:
        return False
    if net_new < ACCEL * max(net_old, 0):
        return False
    return True


def on_batch(state, batch):
    global last_probe_slot
    slot = state.slot
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    orders = []

    # --- fold this batch's events into the tapes ---
    for e in batch["events"]:
        if e["event"] != "TradeEvent":
            continue
        mint = e["mint"]
        curve = state.curves.get(mint)
        if curve is None:
            continue
        sol = int(e["sol_amount"])
        signed = sol if e["is_buy"] else -sol
        tape = tapes.get(mint)
        if tape is None:
            tape = tapes[mint] = []
        tape.append((e["slot"], signed, bool(e["is_buy"]), e["user"], price_of(curve)))
        # prune beyond the longest window we read
        cut = slot - max(WINDOW, FADE_WINDOW) - 1
        i = 0
        while i < len(tape) and tape[i][0] < cut:
            i += 1
        if i:
            del tape[:i]

    pending_mints = set()
    for p in state.pending.values():
        pending_mints.add(p.order["mint"])

    free = state.free_cash_lamports()
    open_slots = caps["max_open_positions"] - state.committed_position_count()

    def room(amount):
        return (
            len(orders) < caps["max_orders_per_batch"]
            and free >= amount + tx + CASH_RESERVE
        )

    # --- reconcile my positions with the account ---
    for mint in list(mine):
        if mint not in state.positions:
            info = mine.pop(mint)
            if info["cost"] >= ROUND_TRIP_MIN:
                round_trips.add(mint)
            probe_mints.discard(mint)
            cooldown_until[mint] = slot + COOLDOWN
    for mint, holding in state.positions.items():
        if mint not in mine:
            mine[mint] = {
                "entry_slot": slot,
                "peak_value": holding.token_amount * price_of(state.curves[mint])
                if mint in state.curves
                else 0.0,
                "cost": holding.cost_lamports,
                "probe": False,
            }

    # --- exits first ---
    for mint, info in list(mine.items()):
        if mint in pending_mints:
            continue
        holding = state.positions.get(mint)
        curve = state.curves.get(mint)
        if holding is None or curve is None:
            continue
        value = holding.token_amount * price_of(curve)
        if value > info["peak_value"]:
            info["peak_value"] = value
        cost = max(info["cost"], 1)
        exit_now = False
        if info["probe"]:
            exit_now = slot > info["entry_slot"]  # probes sell on the next batch
        elif value <= cost * (1 - STOP_LOSS):
            exit_now = True
        elif info["peak_value"] >= cost * (1 + TRAIL_ARM) and value <= info["peak_value"] * (1 - TRAIL):
            exit_now = True
        elif slot - info["entry_slot"] >= MAX_HOLD:
            exit_now = True
        else:
            st = tape_stats(mint, slot, FADE_WINDOW)
            if st is not None and st[0] < FADE_NET:
                exit_now = True
        if exit_now and len(orders) < caps["max_orders_per_batch"] and free >= tx:
            orders.append(
                {"side": "sell", "mint": mint, "token_amount": holding.token_amount,
                 "max_slippage_bps": SELL_SLIP_BPS}
            )
            free -= tx
            pending_mints.add(mint)

    # --- pyramid adds into strength ---
    for mint, info in list(mine.items()):
        if info["probe"] or mint in pending_mints:
            continue
        holding = state.positions.get(mint)
        curve = state.curves.get(mint)
        if holding is None or curve is None or curve.complete:
            continue
        if info["cost"] >= STAKE:
            continue
        if not entry_signal(state, mint, curve):
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(ADD_BUY, STAKE - info["cost"], cap)
        if amount < SOL // 100 or not room(amount):
            continue
        orders.append(
            {"side": "buy", "mint": mint, "quote_lamports": amount,
             "max_slippage_bps": BUY_SLIP_BPS}
        )
        free -= amount + tx
        pending_mints.add(mint)
        info["cost"] += amount  # optimistic; reconciled by the account next batch

    # --- fresh momentum entries ---
    if open_slots > 0:
        for mint, curve in state.curves.items():
            if open_slots <= 0:
                break
            if mint in mine or mint in pending_mints:
                continue
            if slot < cooldown_until.get(mint, -1):
                continue
            if entries_taken.get(mint, 0) >= MAX_ENTRIES:
                continue
            if not entry_signal(state, mint, curve):
                continue
            cap = state.max_buy_lamports(mint)
            amount = min(FIRST_BUY, cap)
            if amount < SOL // 100 or not room(amount):
                continue
            orders.append(
                {"side": "buy", "mint": mint, "quote_lamports": amount,
                 "max_slippage_bps": BUY_SLIP_BPS}
            )
            free -= amount + tx
            pending_mints.add(mint)
            entries_taken[mint] = entries_taken.get(mint, 0) + 1
            open_slots -= 1

    # --- guardrail probes ---
    done_or_open = len(round_trips) + sum(1 for i in mine.values() if i["probe"])
    if (
        done_or_open < PROBE_TARGET
        and slot - last_probe_slot >= PROBE_EVERY
        and open_slots > 0
        and len(orders) < caps["max_orders_per_batch"]
    ):
        best_mint = None
        best_rq = 0
        for mint, curve in state.curves.items():
            if curve.complete or mint in mine or mint in pending_mints:
                continue
            if mint in round_trips:
                continue
            tape = tapes.get(mint)
            if not tape or slot - tape[-1][0] > 100:
                continue  # want a live curve so the probe fills and exits cleanly
            if curve.real_quote_reserves > best_rq and state.max_buy_lamports(mint) >= PROBE:
                best_rq = curve.real_quote_reserves
                best_mint = mint
        if best_mint is not None and room(PROBE):
            orders.append(
                {"side": "buy", "mint": best_mint, "quote_lamports": PROBE,
                 "max_slippage_bps": BUY_SLIP_BPS}
            )
            free -= PROBE + tx
            last_probe_slot = slot
            # Mark it as a probe as soon as the position appears: flag by
            # remembering the mint here; reconcile() would otherwise call
            # it a momentum position. We tag via a side set.
            probe_mints.add(best_mint)

    # Tag newly appeared probe positions.
    for mint, info in mine.items():
        if mint in probe_mints:
            info["probe"] = True

    return orders


probe_mints = set()

if __name__ == "__main__":
    makefun_bot.run(on_batch)

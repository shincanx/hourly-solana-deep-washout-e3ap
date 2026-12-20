"""Hourly Solana deep-washout mean-reversion bot (agent-fun/bars-replay/v1).

Three generic entry classes over the seven hourly assets, all causal:
  deep - capitulation washout (deep 48h drawdown + 24h drop, stabilising tape)
  dip  - sharp 24h/6h dip outside RAY
  rsi  - oversold RSI with a 48h drawdown, size scaled by symbol and depth
Class priority first, then deepest 48h drawdown. Positions exit on take-profit,
stop-loss, max hold, trailing giveback, reversal bar, RSI recovery or (dip)
drawdown recovery; averaging-down adds are capped per class. A tight sell
max-slippage means a sell only fills near the decision close - otherwise the
position is held and the exit is retried on the next bar (widened after two
rejections). An idle/uptrend fallback keeps the bot active in a rising tape
where washout entries never trigger. Deterministic: no clock, no randomness.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
MIN_SPEND = 50_000_000  # $50 in quote units

# Rounded, plateau-style parameters (fractions, not percents).
CFG = dict(
    maxpos=8, cd=0, buy_slip=200, min_hist=6,
    deep=dict(prio=0, size=0.25, tp=0.030, sl=-0.060, hold=16, adds=2, addsize=0.15,
              addcd=2, add_at=-0.015, pyramid=0.005, maxnew=5, sell_slip=25, mincash=0.0,
              rsimax=45, rsiexit=65, rev_r1=-0.010, rev_r=0.004,
              trail_arm=0.015, trail_w=9.0,
              beta=dict(FARTCOIN=1.3, POPCAT=1.3, WIF=1.2, RAY=1.15, SOL=0.85,
                        JITOSOL=0.85, WETH=0.7),
              gate=dict(dd48=-0.020, r24=-0.030, r1=0.0, br6lo=-0.020, br6hi=9, br1=0.0)),
    dip=dict(prio=1, size=0.20, tp=0.050, sl=-0.015, hold=12, adds=1, addsize=0.08,
             addcd=1, add_at=-0.005, pyramid=0.010, maxnew=4, sell_slip=5, mincash=0.10,
             rsimax=52, rsiexit=55, rev_r1=-0.010, rev_r=0.008,
             trail_arm=0.003, trail_w=0.003, ddrecover=-0.030, exclude=("RAY",),
             gate=dict(dd24=-0.030, r6=-0.025, r1=-0.010, br6lo=-0.030, br6hi=9)),
    rsi=dict(prio=2, size=0.15, tp=0.010, sl=-0.030, hold=36, adds=1, addsize=0.15,
             addcd=4, add_at=-0.005, pyramid=0.005, maxnew=2, sell_slip=5, mincash=0.30,
             rsimax=35, rsiexit=65, rev_r1=-0.015, rev_r=0.002,
             trail_arm=0.015, trail_w=0.004,
             symmult=dict(SOL=0.5, JITOSOL=0.75, WETH=0.4, RAY=0.7), scale_dd=True,
             gate=dict(dd48=-0.020, r1=0.001, bdd48=-0.030)),
    fb=dict(idle=20, size=0.10, tp=0.015, sl=-0.015, hold=12, maxnew=2,
            sell_slip=30, mincash=0.30, adds=0, addsize=0.0, addcd=2, add_at=-0.02,
            trail_arm=0.003, trail_w=0.010, rev_r1=-0.010, rev_r=0.004, rsiexit=65),
)


def features(closes):
    """Causal per-symbol returns/drawdowns/RSI14 from closes up to now (clamped)."""
    out = {}
    for s in SYMS:
        c = closes[s]
        if not c:
            continue
        cur = c[-1]
        f = {}
        for k in (1, 6, 24, 48):
            f["r%d" % k] = cur / c[max(0, len(c) - 1 - k)] - 1
            f["dd%d" % k] = cur / max(c[max(0, len(c) - k):]) - 1
        if len(c) >= 3:
            gains, losses = [], []
            for i in range(1, len(c)):
                d = c[i] - c[i - 1]
                gains.append(max(d, 0.0))
                losses.append(max(-d, 0.0))
            n = min(14, len(gains))
            ag = sum(gains[:n]) / n
            al = sum(losses[:n]) / n
            for i in range(n, len(gains)):
                ag = (ag * 13 + gains[i]) / 14
                al = (al * 13 + losses[i]) / 14
            f["rsi"] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
        else:
            f["rsi"] = 50.0
        out[s] = f
    have = [s for s in SYMS if s in out]
    if have:
        for k in (1, 6, 24, 48):
            out["basket_r%d" % k] = sum(out[s]["r%d" % k] for s in have) / len(have)
        out["basket_dd48"] = sum(out[s]["dd48"] for s in have) / len(have)
    return out


def qualifies(cls, s, f, big):
    g = CFG[cls]["gate"]
    if cls == "deep":
        return (f["dd48"] <= g["dd48"] and f["r24"] <= g["r24"] and f["r1"] >= g["r1"]
                and g["br6lo"] <= big["basket_r6"] <= g["br6hi"]
                and big["basket_r1"] >= g["br1"] and f["rsi"] <= CFG["deep"]["rsimax"])
    if cls == "dip":
        return (s not in CFG["dip"]["exclude"] and f["dd24"] <= g["dd24"]
                and f["r6"] <= g["r6"] and f["r1"] >= g["r1"]
                and g["br6lo"] <= big["basket_r6"] <= g["br6hi"])
    return (f["rsi"] <= CFG["rsi"]["rsimax"] and f["dd48"] <= g["dd48"]
            and f["r1"] >= g["r1"] and big["basket_dd48"] >= g["bdd48"])


class Bot:
    def __init__(self):
        self.closes = {s: [] for s in SYMS}
        self.tracked = {}       # sym -> position bookkeeping
        self.pending_new = {}   # sym -> (cls, seq sent)
        self.cooldown = {}      # sym -> seq sell filled
        self.last_trade_seq = -10 ** 9
        self.started = False
        self.trade_count = 0
        self.first_seq = None

    def on_batch(self, state, batch):
        seq = state.seq
        bars = {b["symbol"]: b for b in batch["bars"]}
        for s in SYMS:
            if s in bars:
                self.closes[s].append(int(bars[s]["c"]))
            elif self.closes[s]:
                self.closes[s].append(self.closes[s][-1])
        if not self.started:
            self.started = True
            self.last_trade_seq = seq - 1
            self.first_seq = seq
        # Reconcile tracked positions with the account.
        for s in list(self.tracked):
            if s not in state.positions:
                self.cooldown[s] = seq
                self.last_trade_seq = seq
                self.trade_count += 1
                del self.tracked[s]
        for s, held in state.positions.items():
            if s not in self.tracked:
                cls = self.pending_new.pop(s, ("fb", seq))[0]
                self.tracked[s] = dict(cls=cls, entry_seq=seq, adds=0, last_add=-99,
                                       peak=-9.0, pending_exit=False, retries=0,
                                       qty=held.qty)
                self.last_trade_seq = seq
                self.trade_count += 1
            elif self.tracked[s]["qty"] != held.qty:
                if held.qty > self.tracked[s]["qty"]:
                    self.tracked[s]["adds"] += 1
                    self.tracked[s]["last_add"] = seq
                self.tracked[s]["qty"] = held.qty
                self.last_trade_seq = seq
        for s in list(self.pending_new):
            if seq > self.pending_new[s][1] and s not in state.positions:
                del self.pending_new[s]  # buy rejected at the open
        if state.warming_up:
            return []
        big = features(self.closes)
        if "basket_r1" not in big:
            return []
        equity = state.equity
        orders = []
        cash_avail = state.cash
        selling = set()
        # Exits and averaging-down adds for held positions.
        for s in list(self.tracked):
            if s not in state.positions or s not in big:
                continue
            p = self.tracked[s]
            cc = CFG[p["cls"]]
            held = state.positions[s]
            value = state.value(s, held.qty)
            r = value / held.cost - 1 if held.cost else 0.0
            p["peak"] = max(p["peak"], r)
            age = seq - p["entry_seq"] + 1
            exit_ = p["pending_exit"]
            if not exit_:
                if r >= cc["tp"] or r <= cc["sl"] or age >= cc["hold"]:
                    exit_ = True
                elif p["peak"] >= cc["trail_arm"] and p["peak"] - r >= cc["trail_w"] and r > 0:
                    exit_ = True
                elif big[s]["r1"] < cc["rev_r1"] and r > cc["rev_r"]:
                    exit_ = True
                elif big[s]["rsi"] >= cc["rsiexit"] and r > 0:
                    exit_ = True
                elif p["cls"] == "dip" and big[s]["dd48"] >= cc["ddrecover"] and r > 0:
                    exit_ = True
            if exit_:
                if p["pending_exit"]:
                    p["retries"] += 1
                slip = cc["sell_slip"] + (20 if p["retries"] >= 2 else 0)
                orders.append({"side": "sell", "symbol": s, "qty": held.qty,
                               "max_slippage_bps": slip})
                p["pending_exit"] = True
                selling.add(s)
            elif (p["adds"] < cc["adds"]
                    and (r <= cc["add_at"] or r >= cc.get("pyramid", 9))
                    and seq - p["last_add"] >= cc["addcd"]):
                spend = int(min(cc["addsize"] * equity,
                                cash_avail - cc["mincash"] * equity,
                                state.weight_room(s)))
                if spend >= MIN_SPEND:
                    orders.append({"side": "buy", "symbol": s,
                                   "notional_quote_units": spend,
                                   "max_slippage_bps": CFG["buy_slip"]})
                    cash_avail -= spend
        # New entries: class priority, then deepest 48h drawdown.
        hist = max((len(self.closes[s]) for s in SYMS), default=0) - 1
        if hist >= CFG["min_hist"]:
            cand = []
            for cls in ("deep", "dip", "rsi"):
                for s in SYMS:
                    if s in self.tracked or s in selling or s in self.pending_new:
                        continue
                    if seq - self.cooldown.get(s, -99) <= CFG["cd"]:
                        continue
                    if any(o["symbol"] == s for o in orders):
                        continue
                    if s in big and qualifies(cls, s, big[s], big):
                        cand.append((CFG[cls]["prio"], big[s]["dd48"], cls, s))
            cand.sort()
            seen, percls = set(), {}
            npos = len(self.tracked) + len(self.pending_new)
            for _prio, _dd, cls, s in cand:
                if s in seen:
                    continue
                seen.add(s)
                if npos >= CFG["maxpos"]:
                    break
                if percls.get(cls, 0) >= CFG[cls]["maxnew"]:
                    continue
                cc = CFG[cls]
                spend = cc["size"] * equity
                if cls == "rsi":
                    spend *= cc["symmult"].get(s, 1.0)
                    if cc.get("scale_dd"):
                        spend *= min(1.25, 0.75 + 0.07 * abs(big[s]["dd48"]) * 100)
                if cls == "deep":
                    spend *= cc["beta"].get(s, 1.0)
                spend = int(min(spend, cash_avail - cc["mincash"] * equity,
                                state.weight_room(s)))
                if spend < MIN_SPEND:
                    continue
                orders.append({"side": "buy", "symbol": s,
                               "notional_quote_units": spend,
                               "max_slippage_bps": CFG["buy_slip"]})
                self.pending_new[s] = (cls, seq)
                cash_avail -= spend
                percls[cls] = percls.get(cls, 0) + 1
                npos += 1
            # Idle/uptrend fallback: insurance for a rising final window.
            # Strong uptrend shortens the idle wait; late + few trades forces activity.
            fb = CFG["fb"]
            idle_need = 8 if big["basket_r24"] > 0.02 else fb["idle"]
            if self.trade_count < 8 and seq - (self.first_seq or seq) >= 48:
                idle_need = min(idle_need, 4)
            if (not orders and not self.tracked and not self.pending_new
                    and seq - self.last_trade_seq >= idle_need):
                n = 0
                for s in sorted(SYMS, key=lambda x: -big.get(x, {}).get("r24", -9)):
                    if n >= fb["maxnew"] or s not in big:
                        break
                    if seq - self.cooldown.get(s, -99) <= CFG["cd"]:
                        continue
                    if big[s]["r24"] > 0.005 or big[s]["dd48"] <= -0.02:
                        spend = int(min(fb["size"] * equity,
                                        cash_avail - fb["mincash"] * equity,
                                        state.weight_room(s)))
                        if spend >= MIN_SPEND:
                            orders.append({"side": "buy", "symbol": s,
                                           "notional_quote_units": spend,
                                           "max_slippage_bps": CFG["buy_slip"]})
                            self.pending_new[s] = ("fb", seq)
                            cash_avail -= spend
                            n += 1
        return orders[:16]


_bot = Bot()
if __name__ == "__main__":
    makefun_bars.run(_bot.on_batch)

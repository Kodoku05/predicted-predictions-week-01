#!/usr/bin/env python3
"""Meridian Calibration: live prediction-market paper bot for predicted.gg.

Built for the seven-day make.fun race scored by annualized
MPPM(gamma=10) over UTC daily splits, with paid places only above the
cash-par floor (MPPM > 0). Gamma 10 punishes variance roughly five
times as hard as it rewards mean return, so this bot does not chase
longshots: it buys diversified baskets of liquid, tight-spread
favorites (the side the market already prices at 0.68-0.93), where the
favorite-longshot bias and a small spread leave a modest positive
drift, sizes each contract at about 2.5% of equity with total
exposure capped near 30%, and cuts a position whose price falls
0.16 or more from entry (thesis broken) while letting winners run to
0.96. Contracts resolving inside the race window are preferred so
gains settle into equity; later ones still count at their mark.
Twelve opening buys clear the >=10 window-fills gate on day one, and
rotation into fresh favorites as positions exit keeps fills coming
without concentrating risk. Every race order is tagged
mf1.<commit8>.<n> with a counter persisted before sending, and only
asset_class="prediction" orders are ever placed.

Paper money only: predicted.gg paper API, no real funds ever move.
predicted.gg serves no quotes, so prices, volume and end dates come
from Polymarket's public gamma endpoint (no key). The agent
API key comes from env CT_API_KEY or a secret file outside the repo
and is never printed.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
GAMMA = "https://gamma-api.polymarket.com"
RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)
# Strategy constants (see module docstring for the reasoning).
MAX_POSITIONS = 12
POSITION_FRAC = 0.025        # equity fraction per contract
EXPOSURE_CAP = 0.30          # total prediction exposure cap
PRICE_MIN, PRICE_MAX = 0.68, 0.93
WIDE_MIN, WIDE_MAX = 0.60, 0.95   # fallback band until fills gate clears
MAX_SPREAD = 0.03
WIDE_SPREAD = 0.05
MIN_VOLUME_24H = 10000.0
MIN_HOURS_TO_END = 12.0      # avoid imminent/disputed resolutions
MAX_DAYS_PAST_RACE = 10.0    # marks still count, but prefer settlers
TAKE_PROFIT = 0.96
STOP_DROP = 0.16
STOP_FLOOR = 0.50
NO_NEW_BUYS_HOURS = 12.0     # before race end: hold marks, add nothing
COOLDOWN_HOURS = 48.0        # no re-entry after a stop-out


def log(message):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def http_json(url, key=None, payload=None, timeout=45):
    headers = {"Accept": "application/json",
               "User-Agent": "meridian-calibration/1.0"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = json.dumps(payload).encode() if payload is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url, data=data, headers=headers,
        method="POST" if payload is not None else "GET")
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise RuntimeError(f"HTTP {exc.code} {url}: {detail}") from None
        except Exception as exc:  # venue/feed drops connections; retry
            last = exc
            log(f"http retry {attempt + 1}/4 {url}: {exc}")
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"http failed {url}: {last}")


def contract_symbol(slug, side, token):
    """predicted.gg symbol for one side of a Polymarket market.

    predicted.gg builds the symbol from the market slug (uppercased,
    non-alphanumerics folded to underscores, hash-suffixed when too
    long) plus _YES.POLYMARKET / _NO.POLYMARKET; its API sends no
    Polymarket token id, so contracts are matched by this name.
    """
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()
        name = name[:room - 9].rstrip("_") + "_" + digest[:8].upper()
    return name + suffix


def parse_list(value):
    if isinstance(value, list):
        return value
    try:
        return json.loads(value or "[]")
    except (TypeError, ValueError):
        return []


def parse_time(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def candidate_score(price, spread, volume, hours_to_end, race_hours_left):
    """Rank favorites: mid-band price, tight spread, deep volume, and
    an end date that settles inside the race all score higher."""
    band_center = 0.84
    score = 1.0 - abs(price - band_center) * 2.2
    score -= spread * 6.0
    score += min(volume, 2_000_000.0) / 2_000_000.0 * 0.35
    if hours_to_end <= race_hours_left:
        score += 0.30            # settles into equity during the race
    elif hours_to_end <= race_hours_left + 72:
        score += 0.12
    # Expected drift proxy: favorites are systematically underpriced
    # by a cent or two; the gain if right is (1-price)/price.
    score += (1.0 - price) / price * 0.55
    return score


def exit_reason(entry_price, price):
    if price >= TAKE_PROFIT:
        return "take-profit"
    if price <= entry_price - STOP_DROP or price <= STOP_FLOOR:
        return "stop"
    return None


def load_key(secret_file):
    key = os.environ.get("CT_API_KEY", "")
    if key:
        return key
    if secret_file and os.path.exists(secret_file):
        stack = [json.load(open(secret_file))]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for name in ("api_key", "key", "token", "CT_API_KEY"):
                    if isinstance(cur.get(name), str) and cur[name]:
                        return cur[name]
                stack.extend(cur.values())
    return ""


class Bot:
    def __init__(self, args):
        self.args = args
        self.key = "" if args.dry_run else load_key(args.secret_file)
        if not args.dry_run and not self.key:
            raise SystemExit("no API key (env CT_API_KEY or --secret-file)")
        self.state = {"seq": 0, "fills": 0, "entries": {}, "cooldown": {},
                      "tokens": {}}
        if os.path.exists(args.state):
            self.state.update(json.load(open(args.state)))

    def save(self):
        tmp = self.args.state + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=2)
        os.replace(tmp, self.args.state)

    # -- predicted.gg -------------------------------------------------
    def account(self):
        if self.args.dry_run:
            return {"equity": 100000.0, "cash": 100000.0}
        return http_json(API + "/v1/account", self.key)

    def positions(self):
        if self.args.dry_run:
            return []
        doc = http_json(API + "/v1/positions", self.key)
        rows = doc.get("items") or []
        return [p for p in rows
                if p.get("asset_class") == "prediction"
                and float(p.get("qty") or 0) > 0]

    def verify_instrument(self, symbol):
        """True when predicted.gg lists this contract open and
        tradable. Checked per candidate: the bulk instruments list
        response repeatedly arrives truncated from this venue."""
        if self.args.dry_run:
            return True
        try:
            inst = http_json(API + "/v1/instruments/"
                             + urllib.request.quote(symbol), self.key)
        except Exception as exc:
            log(f"verify {symbol} failed: {exc}")
            return False
        return bool(inst.get("tradable")
                    and not inst.get("close_only")
                    and inst.get("asset_class") == "prediction"
                    and inst.get("resolution_status") in (None, "open"))

    def order(self, symbol, side, notional=None, qty=None):
        self.state["seq"] += 1
        tag = f"mf1.{self.args.commit8}.{self.state['seq']}"
        payload = {"client_order_id": tag, "symbol": symbol,
                   "asset_class": "prediction", "side": side,
                   "type": "market", "time_in_force": "gtc"}
        if notional is not None:
            payload["notional"] = f"{notional:.2f}"
        else:
            payload["qty"] = qty
        self.save()  # persist counter before sending: no tag reuse
        if self.args.dry_run:
            log(f"DRY {side} {symbol} {payload}")
            self.state["fills"] += 1
            self.save()
            return {"status": "dry"}
        accepted = http_json(API + "/v1/orders", self.key, payload)
        order = accepted.get("order", accepted)
        if float(order.get("filled_qty") or 0) > 0:
            self.state["fills"] += 1
        log(f"{tag} {side} {symbol} status={order.get('status')} "
            f"filled={order.get('filled_qty')} fills={self.state['fills']}")
        self.save()
        return order

    # -- Polymarket public data ---------------------------------------
    def market_index(self, wanted=None):
        """Map predicted.gg symbols to Polymarket price/spread/volume/
        end by scanning gamma markets, most traded first. With no
        wanted set, every scanned contract is indexed."""
        found = {}
        for offset in range(0, 1200, 100):
            if wanted is not None and len(found) >= len(wanted):
                break
            url = (f"{GAMMA}/markets?active=true&closed=false"
                   f"&order=volume24hr&ascending=false&limit=100"
                   f"&offset={offset}")
            markets = http_json(url)
            if not markets:
                break
            for m in markets:
                tokens = parse_list(m.get("clobTokenIds"))
                if not m.get("slug") or len(tokens) != 2:
                    continue
                prices = parse_list(m.get("outcomePrices"))
                bid, ask = m.get("bestBid"), m.get("bestAsk")
                spread = (float(ask) - float(bid)) if (
                    bid is not None and ask is not None) else None
                for i, (side, token) in enumerate(
                        zip(("YES", "NO"), tokens)):
                    symbol = contract_symbol(m["slug"], side, token)
                    if (wanted is None or symbol in wanted) \
                            and symbol not in found:
                        price = None
                        if i < len(prices):
                            try:
                                price = float(prices[i])
                            except (TypeError, ValueError):
                                price = None
                        found[symbol] = {
                            "token": token, "price": price,
                            "spread": spread,
                            "volume": float(m.get("volume24hr") or 0),
                            "ends_at": parse_time(m.get("endDate")),
                            "question": m.get("question", "")[:90],
                        }
            if len(markets) < 100:
                break
        return found

    @staticmethod
    def _read_books(docs, out):
        for doc in docs if isinstance(docs, list) else []:
            bids = [float(l["price"]) for l in doc.get("bids") or []]
            asks = [float(l["price"]) for l in doc.get("asks") or []]
            if bids and asks:
                bid, ask = max(bids), min(asks)
                out[doc["asset_id"]] = {"bid": bid, "ask": ask,
                                        "mid": (bid + ask) / 2}
        return out

    # -- strategy ------------------------------------------------------
    def tick(self, now):
        if now >= RACE_END:
            log(f"race over fills={self.state['fills']}")
            return False
        account = self.account()
        equity = float(account.get("equity") or 0)
        cash = float(account.get("cash") or 0)
        if equity <= 0:
            raise RuntimeError("equity unavailable")
        held = {p["symbol"]: p for p in self.positions()}
        race_hours_left = (RACE_END - now).total_seconds() / 3600.0

        # One gamma scan serves held prices and fresh candidates.
        index = self.market_index()
        # Exits before entries.
        if held:
            for symbol, pos in list(held.items()):
                info = index.get(symbol)
                price = info.get("price") if info else None
                if price is None and pos.get("mark_price") is not None:
                    price = float(pos["mark_price"])
                entry = self.state["entries"].get(symbol, {})
                entry_price = float(entry.get("price")
                                    or pos.get("avg_cost") or 0)
                if price is None or entry_price <= 0:
                    continue
                reason = exit_reason(entry_price, price)
                log(f"hold {symbol} qty={pos.get('qty')} entry="
                    f"{entry_price:.3f} price={price:.3f} "
                    f"fills={self.state['fills']}")
                if reason:
                    try:
                        self.order(symbol, "sell", qty=str(pos["qty"]))
                    except Exception as exc:
                        log(f"sell {symbol} refused: {exc}")
                        continue
                    self.state["entries"].pop(symbol, None)
                    if reason == "stop":
                        until = now.timestamp() + COOLDOWN_HOURS * 3600
                        self.state["cooldown"][symbol] = until
                    self.save()
                    held.pop(symbol, None)

        slots = MAX_POSITIONS - len(held)
        exposure = sum(float(p.get("market_value") or 0)
                       for p in held.values()) / equity
        if slots <= 0 or exposure >= EXPOSURE_CAP:
            log(f"full: positions={len(held)} exposure={exposure:.1%} "
                f"equity={equity:.2f} fills={self.state['fills']}")
            return True
        if race_hours_left <= NO_NEW_BUYS_HOURS:
            log(f"late race ({race_hours_left:.1f}h left): no new buys, "
                f"positions={len(held)} fills={self.state['fills']}")
            return True

        wide = self.state["fills"] < 10
        price_min = WIDE_MIN if wide else PRICE_MIN
        price_max = WIDE_MAX if wide else PRICE_MAX
        max_spread = WIDE_SPREAD if wide else MAX_SPREAD
        cooling = {s for s, until in self.state["cooldown"].items()
                   if until > now.timestamp()}
        # Pre-filter on volume/end; gamma already carries each side's
        # price and the market spread, so no order-book calls are made
        # (the CLOB books endpoint times out on bulk token lists).
        prefiltered = {}
        for symbol, info in index.items():
            if symbol in held or symbol in cooling:
                continue
            if info["volume"] < MIN_VOLUME_24H or not info["ends_at"]:
                continue
            hours = (info["ends_at"] - now).total_seconds() / 3600.0
            if MIN_HOURS_TO_END <= hours <= \
                    race_hours_left + MAX_DAYS_PAST_RACE * 24:
                prefiltered[symbol] = info
        if len(prefiltered) > 300:
            top = sorted(prefiltered.items(),
                         key=lambda kv: kv[1]["volume"], reverse=True)[:300]
            prefiltered = dict(top)
        index = prefiltered
        candidates = []
        for symbol, info in index.items():
            if info.get("price") is None or info.get("spread") is None:
                continue
            ends = info["ends_at"]
            if not ends:
                continue
            hours_to_end = (ends - now).total_seconds() / 3600.0
            if hours_to_end < MIN_HOURS_TO_END:
                continue
            if hours_to_end > race_hours_left + MAX_DAYS_PAST_RACE * 24:
                continue
            price, spread = info["price"], info["spread"]
            if not (price_min <= price <= price_max) or spread > max_spread:
                continue
            # One side per market: the other side is the same bet flipped.
            market_key = symbol.rsplit("_", 1)[0]
            candidates.append({
                "symbol": symbol, "market": market_key, "price": price,
                "ask": price + spread / 2, "spread": spread,
                "volume": info["volume"], "hours_to_end": hours_to_end,
                "score": candidate_score(price, spread, info["volume"],
                                         hours_to_end, race_hours_left),
                "question": info["question"],
            })
        candidates.sort(key=lambda c: c["score"], reverse=True)
        log(f"scan equity={equity:.2f} cash={cash:.2f} held={len(held)} "
            f"exposure={exposure:.1%} candidates={len(candidates)} "
            f"wide={wide} fills={self.state['fills']}")

        held_markets = {s.rsplit("_", 1)[0] for s in held}
        for cand in candidates:
            if slots <= 0 or exposure >= EXPOSURE_CAP:
                break
            if cand["market"] in held_markets:
                continue
            if not self.verify_instrument(cand["symbol"]):
                log(f"skip {cand['symbol']}: not open/tradable on "
                    f"predicted.gg")
                continue
            notional = min(equity * POSITION_FRAC,
                           equity * (EXPOSURE_CAP - exposure),
                           cash * 0.98)
            if notional < 10.0:
                log(f"skip {cand['symbol']}: notional ${notional:.2f} < $10")
                continue
            log(f"buy candidate {cand['symbol']} mid={cand['price']:.3f} "
                f"ask={cand['ask']:.3f} spread={cand['spread']:.3f} "
                f"vol24h={cand['volume']:.0f} ends_in="
                f"{cand['hours_to_end']:.0f}h score={cand['score']:.3f} "
                f"notional=${notional:.2f} q={cand['question']!r}")
            try:
                order = self.order(cand["symbol"], "buy", notional=notional)
            except Exception as exc:
                log(f"buy {cand['symbol']} refused: {exc}")
                continue
            if float(order.get("filled_qty") or 0) > 0 or self.args.dry_run:
                self.state["entries"][cand["symbol"]] = {
                    "price": cand["price"], "at": now.isoformat()}
                self.save()
                held_markets.add(cand["market"])
                slots -= 1
                exposure += notional / equity
                cash -= notional
        return True


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit8", required=True)
    ap.add_argument("--secret-file", default="")
    ap.add_argument("--state", default=".bot-state.json")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    assert len(args.commit8) == 8 and all(
        c in "0123456789abcdef" for c in args.commit8), "commit8 must be hex8"
    bot = Bot(args)
    log(f"start dry_run={args.dry_run} commit8={args.commit8} "
        f"fills={bot.state['fills']} seq={bot.state['seq']} "
        f"race_end={RACE_END.isoformat()}")
    while True:
        try:
            keep_going = bot.tick(datetime.now(timezone.utc))
        except Exception as exc:  # keep the race bot alive through blips
            log(f"tick error: {exc}")
            keep_going = True
        if args.once or not keep_going:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())

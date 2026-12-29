"""One account's day in a perpetual market, after trading fees: its PnL, drawdown, round trips and how it traded.

    python orderlog/wallet_day.py [FILE] [--wallets WALLETS_FILE] [--account 0x...]
                                  [--hip3-multiplier 0.2] [--no-referral] [--csv fills.csv]

The order log gives every fill of the account and its position at 00:00; the
day's wallet file (WALLETS_HLC_<day>.jsonl.lz4) gives its own fee rates and
whether it was referred. The files hold no fee: each fill's fee is worked out
by Hyperliquid's rule, its notional times the account's taker or maker rate,
4% less for a referred account, times the market's multiplier on a HIP-3
market. That is the rule, not the exchange's own figure for the fill, and two
parts of it are not in the files:

  * whether a referred account's discount is used up (it then pays the full
    rate): compare with --no-referral;
  * a HIP-3 market's multiplier: 0.2 is taken (growth mode, as xyz:CL was on
    24 November 2026) unless --hip3-multiplier gives another, 2 for a market
    out of growth mode with a deployer fee scale of 1.

The docs show how the rule compared with the fees Hyperliquid reported:
https://docs.alphaquick.io/data/hyperliquid-order-log#trading-fees

The PnL after fees is marked at each of the account's fills and at the last
trade of the file: the drawdown and the day by hour are measured there, not at
every price between two fills. The 00:00 position is marked at the book's mid
at 00:00, so the day's PnL can differ a little from orderlog/positions.py,
which marks the end at the mid as well. Funding and builder fees are not in
the files and are left out. Order-Log Replay (alphaquick.io/orderlog) shows
the same figures in its Wallet statistics window.

The wallet file is the exchange's snapshot of all accounts before 00:00 UTC
(its time is printed). The balance printed from it is the account's cash per
perpetual dex after the cost of its open positions, not its account value.

Without FILE it uses the free sample of xyz:CL (a HIP-3 oil contract, in
growth mode: fee multiplier 0.2), 24 November 2026 (470 MB, downloaded once),
and the free wallet file of that day (7.4 MB), cut to the accounts of the
day's samples. Without --account it follows the account with the most fills.
"""

import argparse
import csv
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import fees, orderlog as ol, samples, wallets

S = aq.SCALE
#: The columns of --csv, one row per fill.
FIELDS = ["time", "side", "size", "price", "as", "position_before", "position_after", "closed_pnl", "fee", "day_pnl_after_fees"]


def usd(value) -> str:
    return "-" if value is None else f"{value:+,.2f}"


def qty(value: float) -> str:
    """A size with the digits it has: 1,250,000 or 0.0312."""
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def held(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def busiest_account(path: Path):
    """The address with the most fills (book trades, not system prints), or None in a file without any."""
    fills, accounts = Counter(), {}
    for record in ol.read_orderlog(path):
        if isinstance(record, ol.User):
            accounts[record.user_id] = record.address
        elif isinstance(record, ol.Trade) and not record.is_system_print:
            fills[record.maker_user_id] += 1
            fills[record.taker_user_id] += 1
    if not fills:
        return None
    user_id, _ = fills.most_common(1)[0]
    return accounts.get(user_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="One account's day in a perpetual market, after trading fees.")
    parser.add_argument("file", nargs="?", help="a perpetual order-log file, PERPS/ or HIP3/ (default: a free sample)")
    parser.add_argument("--wallets", help="the day's WALLETS_HLC_<day>.jsonl.lz4 (default: the free one of 24 Nov 2026)")
    parser.add_argument("--account", help="the address to follow (default: the account with the most fills)")
    parser.add_argument("--hip3-multiplier", type=float,
                        help="a HIP-3 market's fee multiplier: 0.2 in growth mode, 2 out of it with a deployer fee scale "
                             "of 1 (default 0.2 for a HIP-3 file: taken, the files do not carry it)")
    parser.add_argument("--no-referral", action="store_true", help="count the full rate for a referred account")
    parser.add_argument("--csv", help="write every fill, with its fee and the PnL after it, to this file")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-xyz-cl", quiet=False)
    wallet_path = Path(args.wallets) if args.wallets else samples.fetch("orderlog-wallets", quiet=False)

    replay = ol.Replay(path)
    replay.run(until=0)  # META, the book and the positions at 00:00
    if replay.meta is None:
        raise SystemExit(f"{path.name} is not an order-log file")
    if not replay.tracks_positions:
        raise SystemExit(f"{path.name} is a spot or HIP-4 market: positions and their PnL are kept for perpetual files (PERPS/, HIP3/)")
    coin, day = replay.meta.coin, str(replay.meta.day)
    hip3 = ":" in coin
    if args.hip3_multiplier is not None and not hip3:
        raise SystemExit(f"--hip3-multiplier is for a HIP-3 market (xyz:CL); {coin} is on the main dex, which has no multiplier")
    header = wallets.meta(wallet_path)
    if str(header["date"]) != day:
        raise SystemExit(f"{wallet_path.name} is of {header['date']}, the order log of {day}: use the wallet file of the same day")
    address = args.account or busiest_account(path)
    if address is None:
        print(f"{path.name} has no fills: there is no busiest account. Name one with --account.")
        return
    address = address.lower()

    # The account's line of the wallet file: its rates and referrer.
    wallet = next((w for w in wallets.read(wallet_path) if w["a"].lower() == address), None)
    multiplier = args.hip3_multiplier if args.hip3_multiplier is not None else (fees.HIP3_GROWTH_MULTIPLIER if hip3 else None)
    model = fees.FeeModel.of(wallet, hip3_multiplier=multiplier, referral=not args.no_referral)
    source = "its own rates (wallet file)" if model.source == "wallet" else (
        "base rates (no rates of its own in the wallet file)" if wallet else "base rates (not in the wallet file)")

    start_mid = replay.book.mid()
    # Without POSITION records (a file published before 29 November 2026, or a
    # market that opened that day) no account's 00:00 position is known.
    has_positions = any(p.start_size for p in replay.positions.values())
    user_id = next((u for u, a in replay.accounts.items() if a == address), None)
    # The 00:00 position as values: the replay goes on changing the account's
    # position object, so nothing is read from it after the replay.
    start = replay.position(user_id) if user_id is not None else None
    start_size = start.size if start else 0
    start_entry = start.entry_price if start and start.size and start.entry_known else None
    midnight = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc)

    def pnl(p, mark):
        """A position's PnL since 00:00 in USDC at a mark price: realized + unrealized now - unrealized
        at 00:00 (at the 00:00 mid). None when it is not known."""
        if p is None:  # no 00:00 position and no fill
            return 0.0 if has_positions else None
        if mark is None or (start_mid is None and p.start_size):
            return None  # no trade to mark the end at, or no book at 00:00 to mark the start at
        value = p.day_pnl(mark, start_mid or 0)  # None when the entry was not known at some time of the day
        return None if value is None else value / S

    fills = []  # one dict per fill
    size, realized, fee_total = start_size, 0.0, 0.0
    last_price = None
    for record in replay:
        if not isinstance(record, ol.Trade):
            continue
        if not record.is_system_print:
            last_price = record.price
        if user_id is None:
            user_id = next((u for u, a in replay.accounts.items() if a == address), None)
        if user_id not in (record.maker_user_id, record.taker_user_id):
            continue
        p = replay.position(user_id)
        maker = record.maker_user_id == user_id
        # The position before the fill as the exchange logged it on the trade.
        size = record.maker_position if maker else record.taker_position
        notional = record.price / S * record.size / S
        fee = 0.0 if record.is_system_print else model.fee(notional, maker)
        fee_total += fee
        fill_realized = p.realized / S - realized
        realized = p.realized / S
        day_pnl = pnl(p, record.price)
        fills.append({
            "time": replay.datetime, "side": "buy" if p.size > size else "sell", "size": record.size / S,
            "price": record.price / S, "as": "system" if record.is_system_print else "maker" if maker else "taker",
            "position_before": size / S, "position_after": p.size / S, "closed_pnl": fill_realized,
            "fee": fee, "day_pnl_after_fees": None if day_pnl is None else day_pnl - fee_total,
        })
        size = p.size
    end = replay.datetime
    if user_id is None:
        raise SystemExit(f"{address} is not in {path.name}: it held no position at 00:00 and traded nothing")
    # An account in the file with no position and no fill (it only placed orders) ends flat.
    p = replay.position(user_id)
    end_size = p.size if p else 0

    print(f"{address} on {coin}, {midnight:%Y-%m-%d}")
    if wallet:
        tags = [t for t, on in (("sub-account", wallet.get("master")), ("vault", wallet.get("vault")),
                                ("referred", wallet.get("referrer"))) if on]
        taken = str(header.get("snapshot_time", ""))[:16].replace("T", " ")
        print(f"  wallet file{f' (snapshot of {taken} UTC)' if taken else ''}: {', '.join(tags) or 'a plain account'}; "
              f"cash per perpetual dex after the cost of open positions {wallet.get('perp', {})}")
    how = [source]
    if model.referral:
        how.append("4% less as a referred account (--no-referral: the full rate)")
    if hip3:
        how.append(f"times the market's multiplier {model.multiplier:g}"
                   + (" (growth mode taken; --hip3-multiplier gives another)" if args.hip3_multiplier is None else ""))
    print(f"  fees by the rule, {model.rate(False) * 1e4:.4g} bps taker / {model.rate(True) * 1e4:.4g} bps maker: "
          + ", ".join(how))
    if start_size and start_entry is not None:
        print(f"  at 00:00: {start_size / S:+,} at {start_entry / S:g}")
    elif start_size:
        print(f"  at 00:00: {start_size / S:+,} (entry price not in this file)")
    elif has_positions:
        print("  at 00:00: flat")
    else:
        print("  at 00:00: not known (this file has no POSITION records)")

    # The day in money: marked at the last trade of the file.
    mark = last_price
    day_gross = pnl(p, mark)
    maker_fills = sum(f["as"] == "maker" for f in fills)
    volume = sum(f["size"] for f in fills)
    notional = sum(f["size"] * f["price"] for f in fills)
    print(f"\n  fills {len(fills):,} ({maker_fills:,} maker, {maker_fills / max(len(fills), 1):.0%}), "
          f"volume {qty(volume)} ({notional:,.0f} USDC)")
    print(f"  realized (closed PnL) {usd(realized)}, fees {usd(-fee_total)}")
    print(f"  day PnL before fees {usd(day_gross)}, after fees {usd(None if day_gross is None else day_gross - fee_total)}"
          f" (the end position {end_size / S:+,} marked at the last trade, {mark / S if mark else '-'})")
    if day_gross is None:
        if mark is None and has_positions:
            why = "the file has no trade to mark the position at"
        elif start_mid is None and start_size:
            why = "the book had no mid at 00:00 to mark the 00:00 position at"
        else:
            why = "the account's 00:00 position or its entry price is not in this file"
        print(f"  (no day PnL: {why})")

    if end < midnight + timedelta(hours=23, minutes=59):
        print(f"  the file's last record is at {end:%H:%M:%S} UTC: every figure is up to then (in a whole-day file "
              "nothing happened in the market after it; a preview covers only the day up to there)")

    # Drawdown of the PnL after fees, measured at the account's own fills and at
    # the last trade: a move of the price between two fills is not seen.
    path_pnl = [(midnight, 0.0)] + [(f["time"], f["day_pnl_after_fees"]) for f in fills if f["day_pnl_after_fees"] is not None]
    if day_gross is not None:
        path_pnl.append((end, day_gross - fee_total))
    peak, peak_at, worst = float("-inf"), midnight, (0.0, None, None)
    for when, value in path_pnl:
        if value > peak:
            peak, peak_at = value, when
        if peak - value > worst[0]:
            worst = (peak - value, peak_at, when)
    if worst[1] is not None:
        print(f"  max drawdown at the account's fills {usd(-worst[0])}, from {worst[1]:%H:%M:%S} to {worst[2]:%H:%M:%S} UTC")

    # Round trips: from flat to flat; a flip closes one and opens the next. A
    # position carried in from 00:00 is a trip whose opening is not in the file:
    # it is followed (so its reversal starts a new trip) but counted in nothing.
    trips, current = [], None
    if start_size:
        current = {"open": midnight, "pnl": 0.0, "fees": 0.0, "fills": 0, "carried": True}
    for f in fills:
        before, after = f["position_before"], f["position_after"]
        if not before and after:
            current = {"open": f["time"], "pnl": 0.0, "fees": f["fee"], "fills": 1, "carried": False}
            continue
        if current is None or not before:
            continue
        flips = bool(after) and (before > 0) != (after > 0)
        closes = not after or flips
        # The fee of a flip is shared by size between the trip it closes and the one it opens.
        share = abs(before) / abs(after - before) if flips else 1.0
        current["fills"] += 1
        current["pnl"] += f["closed_pnl"]
        current["fees"] += f["fee"] * share
        if closes:
            current["close"] = f["time"]
            trips.append(current)
            current = {"open": f["time"], "pnl": 0.0, "fees": f["fee"] * (1 - share), "fills": 1, "carried": False} if flips else None
    trips = [t for t in trips if not t["carried"]]
    if trips:
        nets = [t["pnl"] - t["fees"] for t in trips]
        holds = [(t["close"] - t["open"]).total_seconds() for t in trips]
        wins, losses = [n for n in nets if n > 0], [n for n in nets if n < 0]
        hours = max((end - midnight).total_seconds(), 1) / 3600
        print(f"\n  round trips {len(trips):,} ({len(trips) / hours:.2f} an hour), won {len(wins) / len(trips):.0%}"
              f"; average win {usd(statistics.fmean(wins)) if wins else '-'}, loss {usd(statistics.fmean(losses)) if losses else '-'}"
              + (f", profit factor {sum(wins) / -sum(losses):.2f}" if losses else ""))
        print(f"  held {held(statistics.fmean(holds))} on average, median {held(statistics.median(holds))}, "
              f"longest {held(max(holds))}; best {usd(max(nets))}, worst {usd(min(nets))}")
    else:
        print("\n  no round trip from flat to flat today")

    # The day by hour: PnL after fees (change over the hour, at the account's
    # fills and the last trade) and fills.
    print("\n  hour   PnL after fees (at fills)   fills")
    by_hour, before = {}, 0.0
    for when, value in path_pnl[1:]:
        by_hour[when.hour] = value
    for hour in range(24):
        value = by_hour.get(hour, before)
        count = sum(f["time"].hour == hour for f in fills)
        if count or value != before:
            print(f"  {hour:02}:00  {usd(value - before):>25}  {count:>6,}")
        before = value

    if args.csv:
        with open(args.csv, "w", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(fills)
        print(f"\n  {len(fills):,} fills written to {args.csv}")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None

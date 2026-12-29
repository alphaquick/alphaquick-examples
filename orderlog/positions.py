"""Positions in a perpetual market: the largest at a moment, and one account's position and PnL through the day.

    python orderlog/positions.py [FILE] [--at 12:00] [--top 10] [--account 0x...] [--every 1h]

A perpetual market's file (PERPS/, HIP3/) holds every account's position at
00:00 UTC (its POSITION records), and every trade carries both accounts'
position before it. The replay rolls each position through the fills with the
exchange's entry rule, so the position, entry price and realized PnL of every
account are known at every moment; unrealized PnL is at the book's mid (the
files hold no mark price), all before fees and funding.

The positions at --at are those of the file's last block at or before it, and
that block's time is printed with them. A file holds the blocks in which
something happened in its market, so in a quiet market that time can be well
before --at. The account's day PnL is likewise "through" the file's last
block: in a whole-day file nothing happened after it; a preview (such as
Order-Log Replay's 15-minute xyz:CL sample) or a file cut short covers only
the day up to there, and the script says when the file has no block after
--at. The leverage and margin mode shown are those of the account's POSITION
record, as they were at 00:00.

A copy of a file downloaded before 29 November 2026 can have no POSITION
records: a position is then known only from the account's first fill on,
without its entry price, so the list holds only the accounts that have traded
and their PnL is not known.

Without --account it follows the largest position at --at. Without FILE it
uses the free sample of xyz:CL (a HIP-3 oil contract), 24 November 2026, with
the 00:00 positions of 2,166 accounts (470 MB, downloaded once).
"""

import argparse
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import orderlog as ol, samples


def money(value) -> str:
    return "-" if value is None else f"{value / aq.SCALE:,.2f}"


def price(value) -> str:
    return "-" if value is None else f"{value / aq.SCALE:g}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Positions of a perpetual market at a moment, and one account's through the day.")
    parser.add_argument("file", nargs="?", help="a perpetual order-log file, PERPS/ or HIP3/ (default: a free sample)")
    parser.add_argument("--at", default="12:00", help="a UTC time of day, HH:MM[:SS] (default 12:00)")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--account", help="the address to follow through the day (default: the largest position at --at)")
    parser.add_argument("--every", default="1h", help="how often to show the account: 30min, 1h, 2h ... (default 1h)")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-xyz-cl", quiet=False)

    replay = aq.Replay(path)
    replay.run(until=0)  # META, the book and the positions at 00:00
    if replay.meta is None:
        raise SystemExit(f"{path.name} is not an order-log file")
    if not replay.tracks_positions:
        raise SystemExit(f"{path.name} is a spot or HIP-4 market: its trades' start positions are token balances, "
                         "not positions. Positions are in perpetual files (PERPS/, HIP3/)")
    start_mid = replay.book.mid()
    seeded = sum(1 for p in replay.positions.values() if p.start_size)
    day = datetime.strptime(str(replay.meta.day), "%Y%m%d").date()
    midnight = datetime.combine(day, time(), timezone.utc)
    try:
        moment = datetime.combine(day, time.fromisoformat(args.at), timezone.utc)
    except ValueError:
        raise SystemExit(f"--at {args.at}: not a UTC time of day such as 12:00 or 12:00:30") from None
    print(f"{replay.meta.coin}, {day}: {seeded:,} positions at 00:00 UTC, mid {price(start_mid)}"
          + ("" if seeded else " (no POSITION records: a file published before 29 November 2026?)"))

    # The largest positions at the moment.
    replay.run(until=aq.datetime_to_ticks(moment))
    observed = replay.block.datetime if replay.block is not None else midnight
    mid = replay.book.mid()
    held = sorted((p for p in replay.positions.values() if p.size), key=lambda p: (-abs(p.size), p.user_id))
    longs = sum(p.size for p in held if p.size > 0)
    shorts = -sum(p.size for p in held if p.size < 0)
    # Every long has its short when all positions are known; without POSITION
    # records only the accounts that have traded are.
    balance = (f"{longs / aq.SCALE:,.2f} long against as much short" if longs == shorts else
               f"{longs / aq.SCALE:,.2f} long and {shorts / aq.SCALE:,.2f} short among the accounts whose position is known")
    print(f"\nat {moment:%H:%M:%S} UTC, as of the file's last block before then ({observed:%H:%M:%S.%f}"[:-3] + "): "
          f"{len(held):,} open positions, {balance}; mid {price(mid)}; fills checked against their start positions: "
          f"{'all agree' if replay.position_mismatches == 0 else f'{replay.position_mismatches:,} differ'}")
    print(f"{'side':<6} {'size':>12} {'entry':>10} {'unrealized':>14} {'realized today':>15} {'leverage':>8}  account"
          "   (leverage: as at 00:00)")
    for p in held[: args.top]:
        margin = {ol.MARGIN_CROSS: "cross", ol.MARGIN_ISOLATED: "isol."}.get(p.margin, "")
        leverage = f"{p.leverage}x {margin}" if p.leverage else margin
        print(f"{'long' if p.size > 0 else 'short':<6} {abs(p.size) / aq.SCALE:>12,.2f} {price(p.entry_price):>10} "
              f"{money(None if mid is None else p.unrealized(mid)):>14} {money(p.realized):>15} {leverage:>8}  "
              f"{replay.address(p.user_id)}")

    # One account through the day, from its POSITION record on.
    if args.account:
        wanted = args.account.lower()
        user_id = next((u for u, a in replay.accounts.items() if a == wanted), None)
        if user_id is None:
            raise SystemExit(f"{args.account} has no record in this file up to {moment:%H:%M}")
    elif held:
        user_id = held[0].user_id
    else:
        return
    address = replay.address(user_id)
    every = parse_every(args.every)
    replay = aq.Replay(path)
    replay.run(until=0)
    start = replay.position(user_id)
    print(f"\n{address} through the day (every {args.every}, and at its first five fills):")
    if not seeded:
        print("  position at 00:00 not known (no POSITION records)")
    elif start is None or not start.start_size:
        print("  no position at 00:00")
    else:
        print(f"  00:00:00  {'long' if start.size > 0 else 'short'} {abs(start.size) / aq.SCALE:,.2f} "
              f"at {price(start.entry_price)} (its POSITION record), unrealized {money(start.unrealized(start_mid) if start_mid else None)}")
    shown_fills = 0
    next_report = midnight + every
    for record in replay:
        kind = type(record)
        if kind is ol.Block:
            while record.datetime >= next_report and next_report <= midnight + timedelta(days=1):
                report(replay, user_id, next_report)
                next_report += every
        elif kind is ol.Trade and user_id in (record.maker_user_id, record.taker_user_id) and shown_fills < 5:
            shown_fills += 1
            p = replay.position(user_id)
            role = "maker" if record.maker_user_id == user_id else "taker"
            bought = (record.taker_side == ol.BID) == (role == "taker")
            print(f"  {replay.datetime:%H:%M:%S}  {role} {'bought' if bought else 'sold'} {record.size / aq.SCALE:,.2f} "
                  f"at {price(record.price)} -> {p.size / aq.SCALE:+,.2f} at {price(p.entry_price)}, "
                  f"realized {money(p.realized)}")
    end = replay.block.datetime if replay.block is not None else midnight
    report(replay, user_id, end, last=True)
    p = replay.position(user_id)
    if p is not None and start_mid is not None and replay.book.mid() is not None:
        day_pnl = p.day_pnl(replay.book.mid(), start_mid)
        print(f"  PnL through {end:%H:%M:%S} UTC (realized + unrealized then - unrealized at 00:00, before fees "
              f"and funding): {money(day_pnl)} over {p.fills:,} fills")
    if end < moment:
        print(f"\nThe file's last block is at {end:%H:%M:%S.%f}"[:-3] + f" UTC, before {moment:%H:%M:%S}: the positions "
              "above are as of then. In a whole-day file nothing happened in this market after it; a preview or a "
              "file cut short covers only the day up to there.")


def report(replay: ol.Replay, user_id: int, moment, last: bool = False) -> None:
    p = replay.position(user_id)
    mid = replay.book.mid()
    when = f"{moment:%H:%M:%S}" + (" (the file's last block)" if last else "")
    if p is None:
        print(f"  {when}  no position")
        return
    side = "long" if p.size > 0 else "short" if p.size < 0 else "flat"
    print(f"  {when}  {side} {abs(p.size) / aq.SCALE:,.2f} at {price(p.entry_price)}, mid {price(mid)}, "
          f"unrealized {money(None if mid is None else p.unrealized(mid))}, realized {money(p.realized)}, "
          f"{p.fills:,} fills")


def parse_every(text: str) -> timedelta:
    units = {"min": 60, "h": 3600}
    for unit, seconds in units.items():
        if text.endswith(unit) and text[: -len(unit)].isdigit() and int(text[: -len(unit)]) > 0:
            return timedelta(seconds=int(text[: -len(unit)]) * seconds)
    raise SystemExit(f"--every: {text} is not like 30min or 2h")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None

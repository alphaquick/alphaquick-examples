"""One account through a day: its order events, its fills, and its position after each fill.

    python orderlog/follow_account.py [FILE] [--account 0x...] [--fills 15]

In a perpetual market's file (PERPS/, HIP3/) the account starts from its
POSITION record, its position at 00:00 UTC, and the replay rolls the position,
its entry price and the realized PnL through every fill with the exchange's
rule. In a spot file a trade's start position is the account's token balance
before the fill, so the script shows that and, beside it, the balance plus or
minus the fill's size. The balance after a fill is not in the file: after a
buy it is a little lower than that sum, because a spot buy pays its fee in the
token bought, and transfers change it between fills.

Without --account it follows the account with the most fills (found by a
first, quicker pass over the file). Without FILE it uses the free
sample of xyz:CL, 24 November 2026 (470 MB, downloaded once); try the PURR/USDC
spot sample with `python orderlog/follow_account.py "$(alphaquick samples fetch orderlog-purr)"`.
"""

import argparse
from collections import Counter
from pathlib import Path

import alphaquick as aq
from alphaquick import orderlog as ol, samples


def num(value) -> str:
    return "-" if value is None else f"{value / aq.SCALE:,.8f}".rstrip("0").rstrip(".")


def main() -> None:
    parser = argparse.ArgumentParser(description="One account through a day.")
    parser.add_argument("file", nargs="?", help="an order-log .bin.lz4 file (default: a free sample)")
    parser.add_argument("--account", help="the address to follow (default: the account with the most fills)")
    parser.add_argument("--fills", type=int, default=15, help="fills to list (default 15)")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-xyz-cl", quiet=False)

    replay = aq.Replay(path)
    replay.run(until=0)  # META, the day-start book and, in a perpetual file, the positions at 00:00
    if replay.meta is None:
        raise SystemExit(f"{path.name} is not an order-log file")
    if replay.meta.is_outcome:
        # Start positions there are in the token of each order's own book, while
        # sides are in the first side's terms: see orderlog/hip4_book.py.
        raise SystemExit(f"{path.name} is a HIP-4 outcome market; see orderlog/hip4_book.py")
    perp = replay.tracks_positions
    if args.account:
        account = args.account.lower()
    else:
        fills = Counter()
        addresses = {}  # account id -> address, from the USER records
        for record in aq.read_orderlog(path):  # a first pass: who traded most
            if type(record) is ol.Trade:
                fills[record.maker_user_id] += 1
                fills[record.taker_user_id] += 1
            elif type(record) is ol.User:
                addresses[record.user_id] = record.address
        if not fills:
            raise SystemExit(f"{path.name} holds no trades")
        account = addresses[fills.most_common(1)[0][0]]

    print(f"{replay.meta.coin}, {replay.meta.day}: account {account}")
    user_id = next((u for u, a in replay.accounts.items() if a == account), None)
    if perp:
        start = replay.position(user_id) if user_id is not None else None
        if start is not None and start.start_size:
            print(f"at 00:00 (POSITION record): {'long' if start.size > 0 else 'short'} {num(abs(start.size))} "
                  f"at {num(start.entry_price)}, leverage {start.leverage or '-'}"
                  f"{', isolated' if start.margin == ol.MARGIN_ISOLATED else ', cross' if start.margin == ol.MARGIN_CROSS else ''}")
        elif not any(p.start_size for p in replay.positions.values()):
            # No account has a 00:00 position: a file published before 29 November
            # 2026 (or a market that opened that day). A position is then known
            # from the account's first fill on, without its entry price.
            print("at 00:00: not known (this file has no POSITION records)")
        else:
            print("at 00:00: no position")

    statuses = Counter()
    shown = fills_seen = 0
    bought = sold = 0
    print(f"\n{'time':<15} {'role':<5} {'side':<4} {'price':>10} {'size':>12} "
          + (f"{'position':>12} {'entry':>10} {'realized':>12}" if perp else f"{'balance before':>15} {'before +/- size':>16}"))
    for record in replay:  # carries on from 00:00
        kind = type(record)
        if kind is ol.User and record.address == account:
            user_id = record.user_id
        elif kind is ol.Order and record.user_id == user_id:
            statuses[record.status_name] += 1
        elif kind is ol.Trade and user_id in (record.maker_user_id, record.taker_user_id):
            fills_seen += 1
            maker = record.maker_user_id == user_id
            buys = (record.taker_side == ol.BID) != maker
            if buys:
                bought += record.size
            else:
                sold += record.size
            if shown >= args.fills:
                continue
            shown += 1
            head = (f"{replay.datetime:%H:%M:%S.%f}"[:15] + f" {'maker' if maker else 'taker':<5} {'buy' if buys else 'sell':<4} "
                    f"{num(record.price):>10} {num(record.size):>12} ")
            if perp:
                p = replay.position(user_id)  # already rolled through this fill
                print(head + f"{num(p.size):>12} {num(p.entry_price):>10} {num(p.realized):>12}")
            else:
                # The token balance before the fill, as the exchange logged it; the
                # sum beside it is not the balance after (a buy's fee comes off it).
                before = record.maker_position if maker else record.taker_position
                after = before + (record.size if buys else -record.size)
                print(head + f"{num(before):>15} {num(after):>16}")

    if user_id is None:
        raise SystemExit(f"\n{account} is not in {path.name}: it has no order, no trade and no 00:00 position there")
    print(f"\norder events: {sum(statuses.values()):,}  "
          + ", ".join(f"{name} {n:,}" for name, n in statuses.most_common(5)))
    print(f"fills: {fills_seen:,}, bought {num(bought)}, sold {num(sold)}")
    if perp and user_id is not None and replay.position(user_id) is not None:
        p = replay.position(user_id)
        mid = replay.book.mid()
        print(f"at the end: {num(p.size)} at {num(p.entry_price)}, realized today {num(p.realized)}, "
              f"unrealized at the mid {num(mid)}: {num(None if mid is None else p.unrealized(mid))} (before fees and funding)")
        if replay.position_mismatches:
            print(f"warning: {replay.position_mismatches:,} fills started from another position than the rolled one")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None

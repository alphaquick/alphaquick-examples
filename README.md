# AlphaQuick examples

Ready-to-run scripts for [AlphaQuick](https://alphaquick.io) market data: the
recorded L2 depth & trades and Hyperliquid order log files, and the live feed.
Each script is short, commented and stands on its own.

The files are historical market data, one instrument for one UTC day each:
order book depth and trades, tick by tick, from Binance, Bybit, OKX, Deribit,
Hyperliquid, Lighter, Aster, Upbit, Bithumb and the dYdX archive (L2), and
the full Hyperliquid order log (L3), in which every order carries the account
that placed it.

| Folder | What it works on | Dataset pages |
|---|---|---|
| [`l2/`](#l2-depth--trades) | Any L2 file: an exchange's depth updates and trades, or its top of the book (BBO). The listed options of Deribit, Binance, Bybit and OKX, and Hyperliquid L2 History (converted from the recordings Hyperliquid publishes itself), are in the same format | [Binance](https://alphaquick.io/datasets/binance), [Bybit](https://alphaquick.io/datasets/bybit), [OKX](https://alphaquick.io/datasets/okx), [Deribit](https://alphaquick.io/datasets/deribit), [Hyperliquid](https://alphaquick.io/datasets/hyperliquid), [Lighter](https://alphaquick.io/datasets/lighter), [Aster](https://alphaquick.io/datasets/aster), [Upbit](https://alphaquick.io/datasets/upbit), [Bithumb](https://alphaquick.io/datasets/bithumb), [dYdX](https://alphaquick.io/datasets/dydx) |
| [`orderlog/`](#hyperliquid-order-log) | Hyperliquid order-log files: every order and trade with its account, in perpetuals, HIP-3, spot and HIP-4 markets, and the day's wallet file | [Hyperliquid order log](https://alphaquick.io/datasets/hyperliquid-order-log) |
| [`live/`](#live-feed) | The live Hyperliquid book from the AlphaQuick relay | [Hyperliquid Edge Feed](https://alphaquick.io/edge) |

Every dataset, with the first and newest day of each feed:
[alphaquick.io/datasets](https://alphaquick.io/datasets). Free with no
account: the [free samples](https://docs.alphaquick.io/data/overview#free-samples),
which the scripts download by themselves, and one file of the newest whole
day of every feed, drawn anew each day
([how it works](https://docs.alphaquick.io/data/overview#the-newest-day-free-every-day);
the day's files are under `free_files_newest_day` in
[coverage.json](https://alphaquick.io/datasets/coverage.json)). File formats,
guides and the Data API: [docs.alphaquick.io](https://docs.alphaquick.io).

Run with no arguments, a script downloads a free sample once and works on
it, so you can try everything before you subscribe. Give it a file of your own
to work on that instead.

```bash
git clone https://github.com/alphaquick/alphaquick-examples
cd alphaquick-examples
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # the alphaquick package, with pandas

python orderlog/book_at.py --at 12:00     # the order book of PURR/USDC at 12:00 UTC, with its queues
python orderlog/hip4_book.py              # a HIP-4 prediction market: its two books, the chance, its trades
```

Python 3.10 or later. The scripts use the
[alphaquick](https://github.com/alphaquick/alphaquick-python) package.

## L2 depth & trades

| Script | What it shows |
|---|---|
| [`l2/bars.py`](l2/bars.py) | One-second bars (or any length): best bid and ask, spread, volume by aggressor, VWAP and cumulative volume delta, saved as Parquet. A bar that ends inside a gap in the feed (from the break until the fresh book after it) has no bid, ask or spread, and a bar with no update keeps the previous quote only while the book is known; trades in a gap still count. A side left with no level (its last level removed) has no price until it has one again, and the bar no spread. Works on a file with quotes only (best bid and offer) or trades only. Bars of any length are counted from 1970-01-01 00:00 UTC, quotes and trades on the same grid, and the script stops if a trade is in no bar. A bar is named by its start and carries the quote in force at its end. [`tests/check_bars.py`](tests/check_bars.py) checks the output against the file, [`tests/check_bars_fixtures.py`](tests/check_bars_fixtures.py) on small made-up files |
| [`l2/book_at.py`](l2/book_at.py) | The book at a moment of the day, with cumulative size and the spread in basis points; warns when the moment is inside a gap. It prints the time of the last book update before the moment, and says so when the file has no update after the moment: the book did not change again that day, or the file is a preview. A file of trades alone has no book, and the script says that |
| [`l2/continuity.py`](l2/continuity.py) | Where the recording started, broke and was rebuilt, from the file's `.continuity.jsonl`, and how long each gap left the book unknown. It says when a file is from the earlier recorder (up to 25 November 2026), which did not mark lost data |

The scripts name a file's instrument and venue from its file name, and say
when the venue code is a best-bid-and-offer feed (`BINANCE_BBO_USDM`,
`HYPERLIQUID_BBO`, …: one level per side and no trades). Default sample: Hyperliquid BTC, 27 November 2026,
the whole day (11 MB), with its continuity file. The other free L2 samples of
that day: `l2-btc-hyperliquid-bbo`, `l2-btc-okx`, `l2-solusdt-binance`,
`l2-solusdt-binance-bbo` (`alphaquick samples fetch NAME`, which also
fetches each one's continuity file from alphaquick 0.3.1 on). For a file you
downloaded yourself, put its `.continuity.jsonl` next to it, or the scripts
cannot tell where the feed had gaps (`l2/bars.py` and `l2/book_at.py` say so).
Not every file has one: AlphaQuick's own recordings before 31 July 2026 have
none, and neither has a file of trades alone (the HIP-3 and spot files of
Hyperliquid L2 History, for example).

## Hyperliquid order log

| Script | What it shows |
|---|---|
| [`orderlog/book_at.py`](orderlog/book_at.py) | The order-level book at a moment: each level's order count, who is at the front of the best queues (in a HIP-4 market both books share them, sells placed ahead of buys), which accounts rest the most orders. It prints the file's last block before the moment, and says so when the file has no block after the moment: nothing happened in the market after it, or the file is a preview. Queue order is exact except among orders at one price placed within 400 ms of each other, where Hyperliquid's priority fees can put a later post-only order first |
| [`orderlog/queue_position.py`](orderlog/queue_position.py) | One order's place in its queue, step by step, until it is filled or canceled. In a HIP-4 market both sides' books ("Yes", "No") share the queue at a price, the orders placed as sells ahead of those placed as buys: it lists the queue at the best bid as placed and follows the order in it. The same 400 ms note applies |
| [`orderlog/follow_account.py`](orderlog/follow_account.py) | One account through the day, from its position at 00:00: its order events, its fills as maker and taker, its position, entry price and realized PnL after each fill (in a spot file, its token balance before each fill, which is what the file holds) |
| [`orderlog/wallet_day.py`](orderlog/wallet_day.py) | One account's day in a perpetual market after trading fees. The files hold no fee: it is worked out by Hyperliquid's rule from the account's own rates in the day's wallet file, with the referral discount and a HIP-3 market's multiplier taken as the script says. It shows the fees, PnL before and after them, drawdown (at the account's fills), round trips (win rate, holding time, profit factor; a position held at 00:00 counts in none), maker share and the day by hour; `--csv` writes every fill with its fee |
| [`orderlog/positions.py`](orderlog/positions.py) | A perpetual market's largest positions at a moment, with entry, unrealized and realized PnL, and one account's position through the day. It prints the time of the file's last block before the moment, and labels the PnL "through" the file's last block; it says so when the file has no block after the moment. The leverage shown is the one at 00:00 |
| [`orderlog/maker_taker.py`](orderlog/maker_taker.py) | The notional each account traded as maker and as taker, and its share of all the sides of the day's trades, a trade counting once for its maker and once for its taker (in a HIP-4 market, each order at its own book's price). It marks Hyperliquid's own accounts, such as Hyperliquidity on spot books |
| [`orderlog/order_lifetimes.py`](orderlog/order_lifetimes.py) | How long orders rest before they are filled or removed in any other way (a cancel, the old order of a modify, a removal by the exchange). Orders that crossed the book when they arrived and never rested are counted apart |
| [`orderlog/hip4_book.py`](orderlog/hip4_book.py) | A HIP-4 prediction market: what it is (title, question, sides, deployer, settlement), both books as one ladder with each book's orders, the chance it gives, the queue at the best prices (both books, sells placed ahead of buys) as placed, the day's trades by kind with system prints apart, and the chance at the end of each hour |
| [`orderlog/hip4_outcome.py`](orderlog/hip4_outcome.py) | A HIP-4 prediction market hour by hour: the mid, read as the market's probability of "Yes", with the bid and the ask beside it (at the end of the block of the hour's last trade), and the mints and merges. An hour without a trade has no row. [`tests/check_hip4_fixture.py`](tests/check_hip4_fixture.py) checks it on a small made-up market |

Default samples, all of 24 November 2026: PURR/USDC spot (15 MB) for
`book_at`, `queue_position`, `maker_taker` and `order_lifetimes`; xyz:CL, a
HIP-3 perpetual with the 00:00 positions of 2,166 accounts (470 MB, so the
first run of `positions` or `follow_account` downloads for a while; each then
takes about a minute), for `positions` and `follow_account`; the HIP-4 market "2026/2027 UEFA Champions
League winner — Arsenal", both books (1 MB), for `hip4_book` and
`hip4_outcome`; xyz:CL with the day's wallet file, cut to the accounts of the
samples (7.4 MB), for `wallet_day`.

Some output, from `python orderlog/hip4_book.py`:

```
2026/2027 UEFA Champions League winner — Arsenal
  outcome 1481 (HIP4:1481), day 20261124
  question 199: 2026/2027 UEFA Champions League winner
  sides: Yes / No; a Yes and a No token together are worth 1
  template sportsTournamentParticipant (participant=Arsenal)
  deployer 0x0c46eb73fae2816f219fcf11f50d6d3c59b5819e on out
  not settled when the file was written

both books at 12:00:00 UTC (block 1,233,014,363 at 11:58:04), in Yes prices; on the No book a bid is a sell of No at 1 - price, an ask a buy:
    No px Yes ord No ord       size   Yes bid | Yes ask   size       Yes ord No ord No px
  0.86888       3      2      2,380   0.13112 | 0.13113   2,408      5       5      0.86887
  0.86889       1      0        747   0.13111 | 0.1313    329        0       1      0.8687
    0.869       1      0      2,088     0.131 | 0.1314    10         1       0      0.8686
  …

chance of Yes: 13.11% (mid 0.13112, spread 0.00001); of No: 86.89%
  Yes book: best buy 0.13112, best sell 0.13113
  No book: best buy 0.86887, best sell 0.86888

queue at the Yes bid 0.13112 (5 orders), front first, as placed:
   1.        800  sell No at 0.86888   0x67d0e4d1957de64dbec2a815871bc36579615790  oid 615086964039
   2.         86  sell No at 0.86888   0xddafd8c053d8b52e407428a85617b7fa67d08f9a  oid 615091361499
   3.        425  buy Yes at 0.13112   0xdddc276efab2c53f7e715d8c6dd547e207cda6a3  oid 615087277556

queue at the Yes ask 0.13113 (10 orders), front first, as placed:
   1.        171  sell Yes at 0.13113   0x689ee227e9a73fc97cdc6b41a020eb494fb82978  oid 615066434786
   2.         86  sell Yes at 0.13113   0x813398db870917367f57a5005e41df886d926194  oid 615086823843
   3.        113  sell Yes at 0.13113   0x3bf39e4677efb07a775437b5e4bd6acf12906858  oid 615086853650

trades of the day: 1,748, tokens and notional in collateral
kind          trades     tokens   Yes side    No side  what
first_book       127     20,016   2,660.45       0.00  Yes changed hands
second_book      209     13,731       0.00  11,926.47  No changed hands
mint             669     62,784   8,253.49  54,530.51  a buy on each book created pairs
merge            733     62,372   8,202.37  54,169.63  a sell on each book redeemed pairs
  -- not book trades; the exchange's candles leave these out --
system            10        730     182.50     182.50  system prints: settlements, outcome actions

the chance of Yes at the end of each hour (UTC, by the block clock):
   at   chance   Yes bid   Yes ask
  …
16:00   13.11%   0.13111   0.13113
17:00   13.82%   0.13816   0.13817
  …
21:00   14.84%   0.14826   0.14844
  …
24:00   14.83%   0.14827   0.14842
```

and from `python orderlog/positions.py --top 3`:

```
xyz:CL, 2026-11-24: 2,166 positions at 00:00 UTC, mid 80.4915

at 12:00:00 UTC, as of the file's last block before then (11:59:59.962): 2,247 open positions, 815,693.50 long against as much short; mid 80.3885; fills checked against their start positions: all agree
side           size      entry     unrealized  realized today leverage  account   (leverage: as at 00:00)
short    120,000.01    92.8074   1,490,269.29            0.00           0xebe126adabe1a8f08d3ce53b45e7cc994ca14070
short     88,177.14    80.7194      29,177.70       68,394.02 5x cross  0x46921f6961bdb411b756c9712f6bdb58fbd9164f
short     87,999.99    88.4143     706,273.27            0.00           0xc5682e404f3d68ea4b461f0a22dfe8d7155de86a

0xebe126adabe1a8f08d3ce53b45e7cc994ca14070 through the day (every 1h, and at its first five fills):
  00:00:00  short 120,000.01 at 92.8074 (its POSITION record), unrealized 1,477,909.29
  01:00:00  short 120,000.01 at 92.8074, mid 80.472, unrealized 1,480,249.29, realized 0.00, 0 fills
  02:00:00  short 120,000.01 at 92.8074, mid 80.0645, unrealized 1,529,149.29, realized 0.00, 0 fills
  …
  12:00:00  short 120,000.01 at 92.8074, mid 80.3885, unrealized 1,490,269.29, realized 0.00, 0 fills
  23:59:59 (the file's last block)  short 120,000.01 at 92.8074, mid 81.643, unrealized 1,339,729.28, realized 0.00, 0 fills
  PnL through 23:59:59 UTC (realized + unrealized then - unrealized at 00:00, before fees and funding): -138,180.01 over 0 fills
```

## Live feed

[`live/feed.py`](live/feed.py) and [`live/feed.mjs`](live/feed.mjs) stream one
book from the AlphaQuick relay and keep it up to date. They connect with your
API key, rebuild the book from the snapshot and the deltas, stop trusting it
when the relay says it is stale, and reconnect with backoff (after 30 seconds
or more when the relay says it cannot serve the stream, `stream_failed`). They
also keep retrying a `401` for a few minutes, because one follows each renewal
of your subscription.

```bash
pip install -r live/requirements.txt
AQ_API_KEY=aqk_live_v1_… python live/feed.py

cd live && npm install
AQ_API_KEY=aqk_live_v1_… node feed.mjs
```

The live feed needs a
[Hyperliquid Edge Feed](https://alphaquick.io/edge) subscription (seven days
free for first-time subscribers) and an
[API key](https://docs.alphaquick.io/guides/api-keys).
The key must be of the type **Hyperliquid Edge Feed** (in
[AlphaQuick OS](https://alphaquick.io/os): Start → Settings → API Keys); a
Data API key does not open the feed.
Change the instrument and channel in the `URL` line, or set `AQ_FEED_URL`.
The clients keep a book, so the channel is a depth one (`tob50`, `tob100`,
`tob200`, `book`); they print nothing on the `trades` channel.
The key is sent to that address with the connection, so both clients check it
first: `wss://` (encrypted), or `ws://` only to this computer (`localhost`,
`127.0.0.1`, `::1`) for a stand-in relay; anything else stops them before they
connect.
A redirect does not carry the key to another address: the Node client follows
none, and `websockets` leaves the key out from version 16.1, which
`live/requirements.txt` asks for; `live/feed.py` stops before connecting with
an earlier one (run `pip install -r live/requirements.txt` again). A connection that goes silent without a close (a
network failure) is dropped and opened again: `websockets` notices with its
own pings, and the Node client when it has heard nothing, not even the relay's
15-second ping, for 45 seconds.
[`tests/check_live.sh`](tests/check_live.sh) runs both clients against a stand-in
relay ([`tests/mock_relay.mjs`](tests/mock_relay.mjs)), with no key needed.
They key each price level by its exact decimal value, not by its text: the
relay can spell one price in more than one way (`100.0`, `100`), and a delta
that removes `100` must remove the level a snapshot added as `100.0`.

## Your own files

Pick instruments and dates in the [catalogue](https://alphaquick.io/data) and
download them with the script it gives you (see
[Downloading files](https://docs.alphaquick.io/data/downloading)). Then pass a
file to any script:

```bash
python orderlog/maker_taker.py data/20261124/PERPS/BTC_HLC_20261124.bin.lz4
python orderlog/positions.py data/20261124/PERPS/BTC_HLC_20261124.bin.lz4 --at 18:00
python l2/bars.py data/20261127/SOLUSDT_BINANCE_USDM_20261127.bin.lz4 --every 5s
```

Order-log files come in a folder per kind of market in each day: `PERPS/`
(`BTC_HLC_…`), `HIP3/` (`xyz_CL_HLC_…` for `xyz:CL`), `SPOT/` (`HYPE_USDC_HLC_…`,
Hyperliquid's `@107`) and `HIP4/` (`<title>_id<outcome id>_HLC_…`), next to
the day's wallet file `WALLETS_HLC_<day>.jsonl.lz4` (every account with a
balance in the exchange's last snapshot before 00:00 UTC, whose time is in
the file's first line; `alphaquick.wallets` reads it). The order-log scripts read
what a file is from its META record, not from its name. The 00:00 positions
are in the perpetual files (`PERPS/`, `HIP3/`); a copy downloaded before
29 November 2026 can lack them, and the scripts then say that a position or
its PnL is not known.

## More

- [The alphaquick package](https://github.com/alphaquick/alphaquick-python):
  readers, books, pandas, and the `alphaquick` command line.
- [alphaquick-rust](https://github.com/alphaquick/alphaquick-rust): the same in Rust.
- [Documentation](https://docs.alphaquick.io/data/libraries) and the file
  formats: [L2](https://docs.alphaquick.io/data/l2-depth-trades),
  [order log](https://docs.alphaquick.io/data/hyperliquid-order-log).
- See a file without code: [Depth Replay](https://alphaquick.io/replay) and
  [Order-Log Replay](https://alphaquick.io/orderlog) run in your browser.

MIT licence.

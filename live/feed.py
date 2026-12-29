"""feed.py: stream one book from the AlphaQuick relay and keep it up to date.
pip install -r live/requirements.txt, then: AQ_API_KEY=aqk_live_v1_… python live/feed.py"""
import asyncio
import ipaddress
import json
import os
import random
import re
import time
from decimal import Decimal
from importlib.metadata import version
from urllib.parse import urlsplit

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

# The key goes in a header, and websockets before 16.1 repeated every header to
# the address a redirect named. Stop before connecting with such a version.
if tuple(map(int, re.match(r"(\d+)\.(\d+)", version("websockets")).groups())) < (16, 1):
    exit("feed: websockets 16.1 or later is needed (pip install -r live/requirements.txt): earlier versions "
         "send the API key on to the address a redirect names")


def feed_url(url: str) -> str:
    """The address, checked before anything is sent: the key goes to it in a header.

    wss:// (encrypted) is required; ws:// only to this computer (localhost,
    127.x.x.x, ::1), for a stand-in relay such as tests/mock_relay.mjs.
    """
    try:
        parts = urlsplit(url)
        scheme, host = parts.scheme, parts.hostname or ""
    except ValueError:  # not an address
        scheme, host = "", ""
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if (scheme == "wss" and host) or (scheme == "ws" and loopback):
        return url
    exit(f"AQ_FEED_URL ({scheme or '?'}://{host or '?'}): use wss://, since the API key is sent with the "
         "connection; ws:// is allowed only to this computer (localhost, 127.0.0.1, ::1)")


# Pick the instrument and channel here; AQ_FEED_URL overrides the whole address,
# and the key is sent only to that address. This client keeps a book, so the
# channel is a depth one (tob50, tob100, tob200, book); it prints nothing on
# the trades channel.
URL = feed_url(os.environ.get("AQ_FEED_URL", "wss://feed.alphaquick.io/ws?symbol=BTC&channel=tob100"))
KEY = os.environ.get("AQ_API_KEY") or exit("Set AQ_API_KEY to an API key of the type Hyperliquid Edge Feed (AlphaQuick OS at alphaquick.io/os: Start -> Settings -> API Keys). A Data API key does not open the feed.")
HEADERS = {"Authorization": f"Bearer {KEY}"}
GIVE_UP_AFTER = 300  # seconds: a 401 or 403 lasting this long is final
STREAM_FAILED_WAIT = 30  # seconds to wait, at the least, after the relay says it cannot serve the stream


def text(price: Decimal) -> str:
    """A price as plain digits: 100, 100.5, 0.0001."""
    return format(price.normalize(), "f")


async def main():
    failures, refused_since = 0, None
    while True:
        # price -> volume. A level is keyed by its exact decimal value, not by its text:
        # "100.0" and "100" are the same price (Decimal("100.0") == Decimal("100")).
        bids, asks, fresh = {}, {}, False
        wait = 0  # the least time before the next attempt
        try:
            # max_size=None: a full-book snapshot can be larger than the 1 MiB default.
            # websockets pings the relay every 20 s and drops a connection that
            # stops answering, so a connection lost without a close is noticed.
            # On a redirect to another host it leaves the key out (from 16.1).
            async with connect(URL, additional_headers=HEADERS, max_size=None) as ws:
                async for raw in ws:
                    msg = json.loads(raw)
                    kind = msg.get("type")
                    if kind in ("snapshot", "delta"):
                        if kind == "snapshot":
                            bids.clear(); asks.clear()
                            fresh, failures, refused_since = True, 0, None
                        for row in msg["rows"]:
                            side = bids if row["dir"] == 0 else asks
                            price = Decimal(row["price"])
                            if Decimal(row["volume"]) == 0:
                                side.pop(price, None)
                            else:
                                side[price] = Decimal(row["volume"])
                        if fresh and bids and asks:
                            print(f"best bid {text(max(bids))}  best ask {text(min(asks))}")
                    elif kind == "gap" or (kind == "relay_status" and msg.get("event") == "source_disconnected"):
                        fresh = False   # stale until the next snapshot: do not act on it
                    elif kind == "relay_status" and msg.get("event") == "stream_failed":
                        # The relay cannot serve this instrument now and closes the connection.
                        fresh, wait = False, STREAM_FAILED_WAIT
                        print(f"feed: the relay cannot serve this stream now; asking again in {wait} s or more")
                    # ignore every other type
        except InvalidStatus as error:      # the handshake was refused
            status = error.response.status_code
            print(f"feed: refused with HTTP {status}")
            if status in (401, 403):
                refused_since = refused_since or time.monotonic()
                if time.monotonic() - refused_since > GIVE_UP_AFTER:
                    raise SystemExit("feed: refused for 5 minutes; check the key (its type must be Hyperliquid Edge "
                                     "Feed) and the subscription")
        except (OSError, asyncio.TimeoutError, WebSocketException, ValueError) as error:
            # Network errors, a broken handshake, a closed connection, a bad frame: reconnect.
            print(f"feed: connection lost ({error or type(error).__name__})")
        # Exponential backoff with full jitter: up to 1 s, 2 s, 4 s … 30 s.
        await asyncio.sleep(max(wait, random.uniform(0, min(30, 2 ** failures))))
        failures += 1


asyncio.run(main())

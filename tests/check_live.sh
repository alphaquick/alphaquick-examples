#!/usr/bin/env bash
# Run both live clients against the mock relay and check what they printed.
set -euo pipefail
cd "$(dirname "$0")/.."
# GNU timeout is not on macOS: fall back to perl's alarm.
if ! command -v timeout >/dev/null; then timeout() { perl -e 'alarm shift; exec @ARGV' "$@"; }; fi
PYTHON=${PYTHON:-python}
log=$(mktemp)  # what a stand-in relay reports
trap 'rm -f "$log"' EXIT

# AQ_FEED_URL is checked before anything is sent: the key goes only over wss://,
# or over ws:// to this computer. Without a key, a client that accepts the
# address stops at the key check; with a key, one that refuses the address
# stops at the address check, before any connection (its only line is the refusal).
# Each of these runs ends by itself at once; the timeout is only a guard, long
# enough for a slow start on a busy machine.
for client in "node live/feed.mjs" "$PYTHON -u live/feed.py"; do
  for url in default wss://feed.example.com/ws ws://localhost:18777/ws ws://127.0.0.1:18777/ws 'ws://[::1]:18777/ws'; do
    if [ "$url" = default ]; then
      out=$(timeout 30 env -u AQ_FEED_URL -u AQ_API_KEY $client 2>&1) && status=0 || status=$?
    else
      out=$(timeout 30 env -u AQ_API_KEY AQ_FEED_URL="$url" $client 2>&1) && status=0 || status=$?
    fi
    if [ "$status" != 1 ] || ! printf '%s\n' "$out" | grep -q 'Set AQ_API_KEY'; then
      echo "FAIL: $client did not accept the address $url (exit $status):"; printf '%s\n' "$out"; exit 1
    fi
  done
  for url in ws://example.com/ws ws://127.0.0.1.example.com/ws ws://localhost@example.com/ws \
             ws://10.0.0.1:18777/ws http://127.0.0.1:18777/ws feed.alphaquick.io/ws; do
    out=$(timeout 30 env AQ_API_KEY=aqk_test AQ_FEED_URL="$url" $client 2>&1) && status=0 || status=$?
    lines=$(printf '%s\n' "$out" | grep -c . || true)
    if [ "$status" != 1 ] || [ "$lines" != 1 ] || ! printf '%s\n' "$out" | grep -q 'use wss://'; then
      echo "FAIL: $client did not refuse the address $url before connecting (exit $status):"; printf '%s\n' "$out"; exit 1
    fi
  done
  echo "ok: $client sends the key only over wss://, or over ws:// to this computer"
done

# A redirect to another address must not carry the key there: the Node client
# does not follow redirects, and websockets (from 16.1) leaves the key out;
# live/feed.py refuses to start with an earlier websockets.
for client in "node live/feed.mjs" "$PYTHON -u live/feed.py"; do
  node tests/mock_redirect.mjs > "$log" & mock=$!
  sleep 0.5
  (timeout 4 env AQ_API_KEY=aqk_test AQ_FEED_URL=ws://localhost:18778/ws $client || true) > /dev/null 2>&1
  kill $mock 2>/dev/null || true; wait $mock 2>/dev/null || true
  if ! grep -q 'redirect answered' "$log"; then
    echo "FAIL: $client did not reach the stand-in, so the redirect was not tested:"; cat "$log"; exit 1
  fi
  if grep -q 'KEY SENT' "$log"; then
    echo "FAIL: $client sent the key to the address a redirect named"; exit 1
  fi
  echo "ok: $client does not carry the key to a redirect's address"
done

export AQ_API_KEY=aqk_test AQ_FEED_URL='ws://127.0.0.1:18777/ws?symbol=BTC&channel=tob100'
# The same price spelled differently ("100.0", "100") is one level: see tests/mock_relay.mjs.
expected=$'best bid 100  best ask 101\nbest bid 99  best ask 100.5\nbest bid 99  best ask 100.5\nbest bid 98.5  best ask 100.5\nbest bid 98  best ask 103\nbest bid 97.5  best ask 103'
for client in "node live/feed.mjs" "$PYTHON -u live/feed.py"; do
  node tests/mock_relay.mjs & mock=$!
  sleep 0.5
  out=$( (timeout 5 $client || true) 2>&1 )
  kill $mock 2>/dev/null || true; wait $mock 2>/dev/null || true
  got=$(printf '%s\n' "$out" | grep '^best bid' | head -12 || true)
  want=$(printf '%s\n%s' "$expected" "$expected")
  if [ "$got" != "$want" ]; then
    echo "FAIL: $client printed:"; printf '%s\n' "$out"; exit 1
  fi
  printf '%s\n' "$out" | grep -q 'refused\|401' || { echo "FAIL: $client did not report the refused handshake"; exit 1; }
  echo "ok: $client"
done

# A connection that goes silent without a close (a network failure): the Node
# client hears no ping, drops it and reconnects. The stand-in relay leaves its
# third connection open and silent. (websockets does this for the Python client
# with its own pings, every 20 s.)
node tests/mock_relay.mjs & mock=$!
sleep 0.5
out=$( (timeout 5 env AQ_FEED_SILENCE_MS=1000 node live/feed.mjs || true) 2>&1 )
kill $mock 2>/dev/null || true; wait $mock 2>/dev/null || true
lines=$(printf '%s\n' "$out" | grep -c '^best bid' || true)
if ! printf '%s\n' "$out" | grep -q 'nothing from the relay for 1 s; reconnecting' || [ "$lines" -lt 18 ]; then
  echo "FAIL: node live/feed.mjs did not drop a silent connection and reconnect ($lines lines):"; printf '%s\n' "$out"; exit 1
fi
echo "ok: node live/feed.mjs drops a connection that goes silent, and reconnects"

# stream_failed: the relay cannot serve the stream and closes. The clients say
# they will ask again in 30 s or more, and do not ask again in the 5 s each is
# watched here (the stand-in reports any earlier handshake). The whole 30 s is
# not waited out.
for client in "node live/feed.mjs" "$PYTHON -u live/feed.py"; do
  MODE=stream_failed node tests/mock_relay.mjs > "$log" & mock=$!
  sleep 0.5
  out=$( (timeout 5 $client || true) 2>&1 )
  kill $mock 2>/dev/null || true; wait $mock 2>/dev/null || true
  if grep -q 'ASKED AGAIN TOO SOON' "$log" || ! printf '%s\n' "$out" | grep -q 'cannot serve this stream now; asking again in 30 s'; then
    echo "FAIL: $client did not wait after stream_failed:"; printf '%s\n' "$out"; cat "$log"; exit 1
  fi
  echo "ok: $client says it waits 30 s after stream_failed, and did not ask again in the 5 s watched"
done

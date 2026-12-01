#!/usr/bin/env bash
# Run both live clients against the mock relay and check what they printed.
set -euo pipefail
cd "$(dirname "$0")/.."
# GNU timeout is not on macOS: fall back to perl's alarm.
if ! command -v timeout >/dev/null; then timeout() { perl -e 'alarm shift; exec @ARGV' "$@"; }; fi
PYTHON=${PYTHON:-python}

# AQ_FEED_URL is checked before anything is sent: the key goes only over wss://,
# or over ws:// to this computer. Without a key, a client that accepts the
# address stops at the key check; with a key, one that refuses the address
# stops at the address check, before any connection (its only line is the refusal).
for client in "node live/feed.mjs" "$PYTHON -u live/feed.py"; do
  for url in default wss://feed.example.com/ws ws://localhost:18777/ws ws://127.0.0.1:18777/ws 'ws://[::1]:18777/ws'; do
    if [ "$url" = default ]; then
      out=$(timeout 5 env -u AQ_FEED_URL -u AQ_API_KEY $client 2>&1) && status=0 || status=$?
    else
      out=$(timeout 5 env -u AQ_API_KEY AQ_FEED_URL="$url" $client 2>&1) && status=0 || status=$?
    fi
    if [ "$status" != 1 ] || ! printf '%s\n' "$out" | grep -q 'Set AQ_API_KEY'; then
      echo "FAIL: $client did not accept the address $url (exit $status):"; printf '%s\n' "$out"; exit 1
    fi
  done
  for url in ws://example.com/ws ws://127.0.0.1.example.com/ws ws://localhost@example.com/ws \
             ws://10.0.0.1:18777/ws http://127.0.0.1:18777/ws feed.alphaquick.io/ws; do
    out=$(timeout 5 env AQ_API_KEY=aqk_test AQ_FEED_URL="$url" $client 2>&1) && status=0 || status=$?
    lines=$(printf '%s\n' "$out" | grep -c . || true)
    if [ "$status" != 1 ] || [ "$lines" != 1 ] || ! printf '%s\n' "$out" | grep -q 'use wss://'; then
      echo "FAIL: $client did not refuse the address $url before connecting (exit $status):"; printf '%s\n' "$out"; exit 1
    fi
  done
  echo "ok: $client sends the key only over wss://, or over ws:// to this computer"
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

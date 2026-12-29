// feed.mjs: stream one book from the AlphaQuick relay and keep it up to date.
// npm install, then: AQ_API_KEY=aqk_live_v1_… node feed.mjs (Node.js 18 or later)
import { isIPv4 } from 'node:net';
import WebSocket from 'ws';

// The address, checked before anything is sent: the key goes to it in a header.
// wss:// (encrypted) is required; ws:// only to this computer (localhost,
// 127.x.x.x, ::1), for a stand-in relay such as tests/mock_relay.mjs.
function feedUrl(text) {
  let url = null;
  try { url = new globalThis.URL(text); } catch { /* not an address */ }
  const host = url?.hostname.replace(/^\[|\]$/g, '') ?? '';
  const loopback = host === 'localhost' || host === '::1' || (isIPv4(host) && host.startsWith('127.'));
  if ((url?.protocol === 'wss:' && host) || (url?.protocol === 'ws:' && loopback)) return text;
  console.error(`AQ_FEED_URL (${url ? `${url.protocol}//${host}` : 'not an address'}): use wss://, since the API key is `
    + 'sent with the connection; ws:// is allowed only to this computer (localhost, 127.0.0.1, ::1)');
  process.exit(1);
}

// Pick the instrument and channel here; AQ_FEED_URL overrides the whole address,
// and the key is sent only to that address. This client keeps a book, so the
// channel is a depth one (tob50, tob100, tob200, book); it prints nothing on
// the trades channel.
const URL = feedUrl(process.env.AQ_FEED_URL ?? 'wss://feed.alphaquick.io/ws?symbol=BTC&channel=tob100');

if (!process.env.AQ_API_KEY) {
  console.error('Set AQ_API_KEY to an API key of the type Hyperliquid Edge Feed (AlphaQuick OS at alphaquick.io/os: '
    + 'Start -> Settings -> API Keys). A Data API key does not open the feed.');
  process.exit(1);
}
const GIVE_UP_AFTER_MS = 5 * 60_000; // a 401 or 403 lasting this long is final
const STREAM_FAILED_WAIT_MS = 30_000; // the least wait after the relay says it cannot serve the stream
// The relay sends a ping every 15 seconds. Nothing at all for 45 seconds means
// the connection died without a close (a network failure): drop it and
// reconnect. Without this the client would wait on a dead connection for ever.
// (AQ_FEED_SILENCE_MS sets another time, in milliseconds; the tests use it.)
const SILENCE_MS = Number(process.env.AQ_FEED_SILENCE_MS ?? 45_000);
let failures = 0;
let refusedSince = null;

// A level is keyed by its exact decimal value, not by its text: "100.0", "100"
// and "100.00" are one price. canonical() writes it one way (no leading or
// trailing zeros), so the keys compare exactly; Number() is used only to order
// the keys when picking the best price.
function canonical(price) {
  let [whole, frac = ''] = String(price).trim().split('.');
  frac = frac.replace(/0+$/, '');
  whole = whole.replace(/^(-?)0+(?=\d)/, '$1');
  const text = frac ? `${whole}.${frac}` : whole;
  return text === '-0' ? '0' : text;
}

function connect() {
  const ws = new WebSocket(URL, {
    headers: { Authorization: `Bearer ${process.env.AQ_API_KEY}` },
    handshakeTimeout: 10_000, // a handshake that hangs is a failed attempt
  });
  const bids = new Map(); // canonical price -> volume (text)
  const asks = new Map();
  let fresh = false; // true from a snapshot until the book can no longer be trusted
  let wait = 0; // the least time before the next attempt
  let watchdog = null;
  const heard = () => { // a frame or a ping arrived: the connection is alive
    clearTimeout(watchdog);
    watchdog = setTimeout(() => {
      console.error(`feed: nothing from the relay for ${SILENCE_MS / 1000} s; reconnecting`);
      ws.terminate(); // runs the 'close' handler below
    }, SILENCE_MS);
  };
  ws.on('open', heard);
  ws.on('ping', heard);

  ws.on('message', (data) => {
    heard();
    const msg = JSON.parse(data);
    if (msg.type === 'snapshot' || msg.type === 'delta') {
      if (msg.type === 'snapshot') {
        bids.clear(); asks.clear();
        fresh = true; failures = 0; refusedSince = null;
      }
      for (const { dir, price, volume } of msg.rows) {
        const side = dir === 0 ? bids : asks;
        const key = canonical(price);
        if (Number(volume) === 0) side.delete(key); else side.set(key, volume);
      }
      if (fresh && bids.size && asks.size) {
        const best = (keys, pick) => keys.reduce((a, b) => (pick(Number(b), Number(a)) ? b : a));
        const bestBid = best([...bids.keys()], (b, a) => b > a);
        const bestAsk = best([...asks.keys()], (b, a) => b < a);
        console.log(`best bid ${bestBid}  best ask ${bestAsk}`);
      }
    } else if (msg.type === 'gap' || (msg.type === 'relay_status' && msg.event === 'source_disconnected')) {
      fresh = false; // stale until the next snapshot: do not act on it
    } else if (msg.type === 'relay_status' && msg.event === 'stream_failed') {
      // The relay cannot serve this instrument now and closes the connection.
      fresh = false; wait = STREAM_FAILED_WAIT_MS;
      console.error(`feed: the relay cannot serve this stream now; asking again in ${wait / 1000} s or more`);
    }
    // ignore every other type
  });

  // Without an 'error' listener, Node exits when a handshake is refused.
  ws.on('error', (err) => {
    const status = Number(/Unexpected server response: (\d+)/.exec(err.message)?.[1]);
    if (status === 401 || status === 403) refusedSince ??= Date.now();
    console.error(`feed: ${err.message}`);
  });

  ws.on('close', () => {
    clearTimeout(watchdog);
    if (refusedSince && Date.now() - refusedSince > GIVE_UP_AFTER_MS) {
      console.error('feed: refused for 5 minutes; check the key (its type must be Hyperliquid Edge Feed) and the subscription');
      return;
    }
    // Exponential backoff with full jitter: up to 1 s, 2 s, 4 s … 30 s.
    const delay = Math.max(wait, Math.random() * Math.min(30_000, 1000 * 2 ** failures++));
    setTimeout(connect, delay);
  });
}

connect();

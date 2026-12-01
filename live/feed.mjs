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
// and the key is sent only to that address.
const URL = feedUrl(process.env.AQ_FEED_URL ?? 'wss://feed.alphaquick.io/ws?symbol=BTC&channel=tob100');

if (!process.env.AQ_API_KEY) {
  console.error('Set AQ_API_KEY to your API key (Settings -> API Keys on alphaquick.io).');
  process.exit(1);
}
const GIVE_UP_AFTER_MS = 5 * 60_000; // a 401 or 403 lasting this long is final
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
  const ws = new WebSocket(URL, { headers: { Authorization: `Bearer ${process.env.AQ_API_KEY}` } });
  const bids = new Map(); // canonical price -> volume (text)
  const asks = new Map();
  let fresh = false; // true from a snapshot until the book can no longer be trusted

  ws.on('message', (data) => {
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
    if (refusedSince && Date.now() - refusedSince > GIVE_UP_AFTER_MS) {
      console.error('feed: refused for 5 minutes; check the key and the subscription');
      return;
    }
    // Exponential backoff with full jitter: up to 1 s, 2 s, 4 s … 30 s.
    const delay = Math.random() * Math.min(30_000, 1000 * 2 ** failures++);
    setTimeout(connect, delay);
  });
}

connect();

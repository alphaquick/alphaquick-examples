// A stand-in for the relay, to test the live clients without a key: it refuses
// the first handshake with 401 (as right after a renewal), then streams a
// snapshot, deltas, a frame type the clients must ignore, a source_disconnected
// status and a fresh snapshot, and drops the second connection without a close.
// A price can be spelled in more than one way ("100.0", "100", "100.00"): the
// deltas insert, replace and delete levels under another spelling than the one
// they were added with, before and after the fresh snapshot.
import http from 'node:http';
import { createRequire } from 'node:module';

const require = createRequire(new URL('../live/', import.meta.url));
const { WebSocketServer } = require('ws');

const server = http.createServer();
const wss = new WebSocketServer({ noServer: true });
let handshakes = 0;
// MODE=stream_failed: the first connection gets a book, then the relay says it
// cannot serve the stream and closes. A client must wait 30 s or more before it
// asks again: any further handshake is reported.
const streamFailed = process.env.MODE === 'stream_failed';
server.on('upgrade', (req, socket, head) => {
  handshakes += 1;
  if (streamFailed && handshakes > 1) console.log('ASKED AGAIN TOO SOON');
  if (req.headers.authorization !== 'Bearer aqk_test' || (handshakes === 1 && !streamFailed)) {
    socket.end('HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n');
    return;
  }
  wss.handleUpgrade(req, socket, head, (ws) => {
    const send = (frame) => ws.send(JSON.stringify(frame));
    if (streamFailed) {
      send({ type: 'snapshot', symbol: 'BTC', rows: [{ dir: 0, price: '100', volume: '1' }, { dir: 1, price: '101', volume: '1' }], ts: Date.now() });
      send({ type: 'relay_status', symbol: 'BTC', event: 'stream_failed', detail: {}, ts: Date.now() });
      setTimeout(() => ws.terminate(), 100);
      return;
    }
    send({ type: 'snapshot', symbol: 'BTC', rows: [{ dir: 0, price: '100.0', volume: '1' }, { dir: 0, price: '99', volume: '2' }, { dir: 1, price: '101.00', volume: '3' }], ts: Date.now() });
    // 100 bid 100.0 deleted as "100", an ask added: 99 / 100.5
    send({ type: 'delta', symbol: 'BTC', rows: [{ dir: 0, price: '100', volume: '0' }, { dir: 1, price: '100.50', volume: '5' }], ts: Date.now() });
    // the 99 bid replaced as "99.0", a lower one added: still 99 / 100.5
    send({ type: 'delta', symbol: 'BTC', rows: [{ dir: 0, price: '99.0', volume: '4' }, { dir: 0, price: '98.5', volume: '1' }], ts: Date.now() });
    // the 99 bid deleted as "99.000": 98.5 / 100.5
    send({ type: 'delta', symbol: 'BTC', rows: [{ dir: 0, price: '99.000', volume: '0' }], ts: Date.now() });
    send({ type: 'something_new', x: 1 });
    send({ type: 'relay_status', symbol: 'BTC', event: 'source_disconnected', detail: { source: 'B' }, ts: Date.now() });
    send({ type: 'delta', symbol: 'BTC', rows: [{ dir: 1, price: '100.6', volume: '1' }], ts: Date.now() }); // stale: not reported
    setTimeout(() => {
      // after the gap: a fresh book, then a delete under another spelling: 98 / 103, then 97.5 / 103
      send({ type: 'snapshot', symbol: 'BTC', rows: [{ dir: 0, price: '98.0', volume: '1' }, { dir: 1, price: '103', volume: '1' }], ts: Date.now() });
      send({ type: 'delta', symbol: 'BTC', rows: [{ dir: 0, price: '98', volume: '0' }, { dir: 0, price: '97.50', volume: '2' }], ts: Date.now() });
    }, 200);
    if (handshakes === 2) setTimeout(() => ws.terminate(), 500);
  });
});
server.listen(Number(process.env.PORT ?? 18777));
setTimeout(() => process.exit(0), Number(process.env.LIFETIME_MS ?? 6000));

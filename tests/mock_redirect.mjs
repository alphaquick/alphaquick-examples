// A stand-in that answers every handshake with a redirect to another address,
// and a second listener at that address which reports whether the API key
// came with the redirected request. A client must not carry the key there.
import http from 'node:http';

const [from, to] = [Number(process.env.PORT ?? 18778), Number(process.env.TARGET_PORT ?? 18779)];
http.createServer().on('upgrade', (req, socket) => {
  console.log('redirect answered'); // the client reached the stand-in: the check below has tested something
  socket.end(`HTTP/1.1 302 Found\r\nLocation: ws://127.0.0.1:${to}/ws\r\nContent-Length: 0\r\n\r\n`);
}).listen(from);
http.createServer().on('upgrade', (req, socket) => {
  console.log(req.headers.authorization ? 'KEY SENT TO THE REDIRECT TARGET' : 'redirected request without the key');
  socket.end('HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n');
}).listen(to);
setTimeout(() => process.exit(0), Number(process.env.LIFETIME_MS ?? 6000));

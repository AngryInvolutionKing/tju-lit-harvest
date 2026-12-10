// Tiny local sink so a browser page can POST fetched PDF bytes straight to disk.
// Cross-origin simple POST (text/plain body, no custom headers) => no preflight.
// usage: node pdf-sink.mjs [port] [dir]
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const port = Number(process.argv[2] || 8899);
const dir = process.argv[3] || 'out';
fs.mkdirSync(dir, { recursive: true });

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
  'Access-Control-Allow-Headers': '*',
};

http.createServer((req, res) => {
  if (req.method === 'OPTIONS') { res.writeHead(204, CORS); res.end(); return; }
  if (req.method === 'GET' && req.url.startsWith('/ping')) {
    res.writeHead(200, { ...CORS, 'Content-Type': 'text/plain' }); res.end('pong'); return;
  }
  if (req.method !== 'POST') { res.writeHead(405, CORS); res.end('POST only'); return; }

  const u = new URL(req.url, `http://127.0.0.1:${port}`);
  const name = path.basename(u.searchParams.get('name') || 'page.pdf');
  const out = path.join(dir, name);
  const chunks = [];
  let total = 0;
  req.on('data', (c) => { chunks.push(c); total += c.length; });
  req.on('end', () => {
    const buf = Buffer.concat(chunks);
    let head = '';
    for (let i = 0; i < Math.min(5, buf.length); i++) head += String.fromCharCode(buf[i]);
    const ok = head === '%PDF-';
    if (ok) fs.writeFileSync(out, buf); else fs.writeFileSync(out + '.bad', buf);
    console.log(JSON.stringify({ name, bytes: total, head, ok }));
    res.writeHead(ok ? 200 : 422, { ...CORS, 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok, bytes: total, head, path: ok ? out : out + '.bad' }));
  });
  req.on('error', () => { try { res.writeHead(500, CORS); res.end('err'); } catch {} });
}).listen(port, '127.0.0.1', () => console.log('pdf-sink listening on 127.0.0.1:' + port + ' dir=' + dir));


// Fetch a publisher PDF from its page in a pre-existing Edge/Chrome session.
// Stop at challenges and save bytes only through the local sink.
// usage: node cdp-fetch-pdf.mjs --port 9326 --url <pdfUrl> --referer <landingUrl> --out <file>

const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, '')] = process.argv[i + 1];
const port = Number(args.port || 9326);
const url = args.url;
const referer = args.referer || new URL(url).origin + '/';
const out = args.out;
if (!url || !out) { console.error('need --url and --out'); process.exit(2); }

const BASE = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function targetFor(port) {
  const list = await (await fetch(`${BASE}/json/list`)).json();
  let page = list.find((t) => t.type === 'page' && !t.url.startsWith('devtools://'));
  if (!page) {
    const r = await fetch(`${BASE}/json/new?about:blank`, { method: 'PUT' });
    page = await r.json();
  }
  return page;
}

function cdp(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  let documentResponse;
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.method === 'Network.responseReceived' && m.params.type === 'Document') {
      documentResponse = m.params.response;
    }
    if (m.id && pending.has(m.id)) {
      const p = pending.get(m.id);
      pending.delete(m.id);
      m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const myId = ++id;
    pending.set(myId, { resolve, reject });
    ws.send(JSON.stringify({ id: myId, method, params }));
    setTimeout(() => { if (pending.has(myId)) { pending.delete(myId); reject(new Error('timeout ' + method)); } }, 120000);
  });
  const open = new Promise((res, rej) => { ws.onopen = res; ws.onerror = (e) => rej(new Error('ws error')); });
  const evaluate = async (expression) => {
    const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error('JS: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result?.value;
  };
  return { open, send, evaluate, documentResponse: () => documentResponse, close: () => ws.close() };
}

const page = await targetFor(port);
const c = cdp(page.webSocketDebuggerUrl);
await c.open;
await c.send('Page.enable');
await c.send('Runtime.enable');

await c.send('Network.enable');
const navigation = await c.send('Page.navigate', { url: referer });
let warmState = 'timeout';
let challengeTicks = 0;
for (let i = 0; i < 160 && !navigation.errorText; i++) {
  const nav = c.documentResponse();
  const state = await c.evaluate(`({
    origin: location.origin, ready: document.readyState,
    challenge: /just a moment|security verification|captcha|access denied|attention required|checking your browser/i
      .test(document.title + ' ' + location.pathname + ' ' + (document.body?.innerText || '').slice(0, 1200))
  })`).catch(() => null);
  // A document response of 403 is often a transient Cloudflare interstitial:
  // the page reloads itself and lands on the real article. Keep waiting while
  // the challenge marker stays set; only give up after ~45 s.
  if (state?.challenge) challengeTicks++; else challengeTicks = 0;
  if (challengeTicks > 130) {
    warmState = 'captcha';
    break;
  }
  if (nav && [202, 404].includes(nav.status) && !state?.challenge) {
    warmState = 'landing-http';
    break;
  }
  if (nav && !state?.challenge && state?.ready !== 'loading' && state?.origin === new URL(url).origin) {
    warmState = 'clear';
    break;
  }
  await sleep(350);
}
if (warmState !== 'clear') {
  const nav = c.documentResponse();
  console.log(JSON.stringify({ ok: false, url, warmState, probe: { status: nav?.status || 0, ct: nav?.mimeType || '' } }));
  c.close();
  process.exit(1);
}
const probe = await c.evaluate(`(async () => {
  try {
    const r = await fetch(${JSON.stringify(url)}, { credentials: 'same-origin', redirect: 'follow', signal: AbortSignal.timeout(25000) });
    const ct = r.headers.get('content-type') || '';
    if (!r.ok || !/pdf/i.test(ct)) return { status: r.status, ct, ok: false };
    const buf = new Uint8Array(await r.arrayBuffer());
    window.__pdfBuf = buf;
    let head = ''; for (let i = 0; i < Math.min(5, buf.length); i++) head += String.fromCharCode(buf[i]);
    return { status: r.status, ct, ok: true, len: buf.length, head };
  } catch (e) { return { status: 0, ct: '', ok: false, err: String(e) }; }
})()`);
if (!probe || !probe.ok) {
  console.log(JSON.stringify({ ok: false, url, warmState, probe }));
  c.close();
  process.exit(1);
}

console.log(JSON.stringify({ ok: true, url, warmState, len: probe.len, head: probe.head, ct: probe.ct }));

// 3a) fast path: POST the raw bytes to the local sink (no base64, no round trips)
const sink = args.sink || 'http://127.0.0.1:8899';
const sinkName = out.split(/[\\/]/).pop();
let posted = null;
try {
  posted = await c.evaluate(`(async () => {
    try {
      const r = await fetch(${JSON.stringify(sink)} + '/save?name=' + encodeURIComponent(${JSON.stringify(sinkName)}), { method: 'POST', body: window.__pdfBuf });
      return await r.json();
    } catch (e) { return { ok: false, err: String(e) }; }
  })()`);
} catch (e) { posted = { ok: false, err: String(e) }; }
if (posted && posted.ok) {
  console.log(JSON.stringify({ ok: true, via: 'sink', out: posted.path, bytes: posted.bytes }));
  c.close();
  process.exit(0);
}
console.log(JSON.stringify({ ok: false, warmState: 'sink-failed', probe, posted }));
c.close();
process.exit(1);

// Pass 3: warm the landing page (passes WAF / sets referer+cookies), collect real
// PDF links from the DOM, then fetch bytes in-page and POST to the local sink.
// usage: node channel-probe3.mjs --port 9326 --in <channels.json> --outdir <dir> --only a,b,c
import fs from 'node:fs';
import path from 'node:path';

const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, '')] = process.argv[i + 1];
const PORT = Number(args.port || 9326);
const IN = args.in;
const OUTDIR = args.outdir;
const SINK = args.sink || 'http://127.0.0.1:8899';
const ONLY = (args.only || '').split(',').map((s) => s.trim()).filter(Boolean);
const BASE = `http://127.0.0.1:${PORT}`;
const CHALLENGE = /just a moment|security verification|access denied|attention required|checking your browser|verify you are human|人机验证|client challenge/i;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const channels = JSON.parse(fs.readFileSync(IN, 'utf8')).filter((c) => ONLY.includes(c.name));

async function targetFor() {
  const list = await (await fetch(`${BASE}/json/list`)).json();
  let page = list.find((t) => t.type === 'page' && !t.url.startsWith('devtools://'));
  if (!page) page = await (await fetch(`${BASE}/json/new?about:blank`, { method: 'PUT' })).json();
  return page;
}

function cdp(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  let lastDoc = null;
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.method === 'Network.responseReceived' && m.params.type === 'Document') lastDoc = m.params.response;
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result); }
  };
  const send = (method, params = {}, timeout = 120000) => new Promise((resolve, reject) => {
    const myId = ++id;
    pending.set(myId, { resolve, reject });
    ws.send(JSON.stringify({ id: myId, method, params }));
    setTimeout(() => { if (pending.has(myId)) { pending.delete(myId); reject(new Error('timeout ' + method)); } }, timeout);
  });
  const open = new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error('ws error')); });
  const evaluate = async (expression, timeout = 90000) => {
    const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, timeout);
    if (r.exceptionDetails) throw new Error('JS: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result?.value;
  };
  return { open, send, evaluate, doc: () => lastDoc, close: () => ws.close() };
}

const page = await targetFor();
const c = cdp(page.webSocketDebuggerUrl);
await c.open;
await c.send('Page.enable');
await c.send('Runtime.enable');
await c.send('Network.enable');

const out = [];
for (const ch of channels) {
  const started = Date.now();
  const row = { site: ch.name, doi: ch.doi };
  try {
    await c.send('Page.navigate', { url: ch.url });
    let state = null;
    for (let i = 0; i < 110; i++) {
      await sleep(400);
      state = await c.evaluate(`({ href: location.href, title: document.title || '', ready: document.readyState, txt: (document.body?.innerText||'').slice(0,400) })`).catch(() => null);
      if (!state) continue;
      if (!/^https:\/\/doi\.org\//.test(state.href) && state.ready !== 'loading' && !CHALLENGE.test(state.title + ' ' + state.txt)) { state.ok = true; break; }
      if (CHALLENGE.test(state.title) && i > 70) { state.ok = false; break; }
    }
    row.landing = state?.href;
    row.title = (state?.title || '').slice(0, 100);
    row.httpStatus = c.doc()?.status || 0;
    if (!state?.ok) { row.status = CHALLENGE.test(state?.title || '') ? 'captcha' : 'landing-blocked'; out.push(row); console.log(JSON.stringify(row)); continue; }

    const links = await c.evaluate(`(() => {
      const pdfMeta = [...document.querySelectorAll('meta[name="citation_pdf_url"],meta[name="eprints.document_url"],link[type="application/pdf"]')].map(m => m.content || m.href).filter(Boolean);
      const anchors = [...document.querySelectorAll('a[href]')].map(a => a.href).filter(h => /(\\/pdf\\/|\\.pdf(\\?|$)|pdfdirect|articlepdf|pdfft)/i.test(h));
      const all = [...pdfMeta, ...anchors].filter((v, i, a) => a.indexOf(v) === i);
      return all.slice(0, 6);
    })()`);
    row.candidates = links;
    if (!links || !links.length) { row.status = 'no-pdf-entry'; out.push(row); console.log(JSON.stringify(row)); continue; }

    let ok = null;
    for (const url of links.slice(0, 4)) {
      const got = await c.evaluate(`(async () => {
        try {
          const r = await fetch(${JSON.stringify(url)}, { credentials: 'include', redirect: 'follow', signal: AbortSignal.timeout(40000) });
          const ct = r.headers.get('content-type') || '';
          const buf = new Uint8Array(await r.arrayBuffer());
          let head = ''; for (let i = 0; i < Math.min(5, buf.length); i++) head += String.fromCharCode(buf[i]);
          if (head === '%PDF-') { window.__pdfBuf = buf; return { ok: true, status: r.status, ct, bytes: buf.length }; }
          return { ok: false, status: r.status, ct, bytes: buf.length, head };
        } catch (e) { return { ok: false, status: 0, err: String(e) }; }
      })()`, 90000).catch((e) => ({ ok: false, err: String(e) }));
      if (got?.ok) { ok = { url, got }; break; }
      row.lastTry = { url, ...got };
    }
    if (ok) {
      const name = ch.name.replace(/[^a-z0-9]+/gi, '_') + '.pdf';
      const posted = await c.evaluate(`(async () => { try { const r = await fetch(${JSON.stringify(SINK)} + '/save?name=' + encodeURIComponent(${JSON.stringify(name)}), { method: 'POST', body: window.__pdfBuf }); return await r.json(); } catch (e) { return { ok: false, err: String(e) }; } })()`).catch((e) => ({ ok: false, err: String(e) }));
      row.status = posted?.ok ? 'ok' : 'sink-failed';
      row.bytes = posted?.bytes || 0;
      row.file = posted?.path;
      row.pdfUrl = ok.url;
    } else {
      const t = row.lastTry || {};
      row.status = t.status === 403 ? 'browser-http-403' : t.status === 202 ? 'http-202' : t.status ? 'http-' + t.status : 'fetch-error';
    }
  } catch (e) {
    row.status = 'error'; row.err = String(e).slice(0, 160);
  }
  row.ms = Date.now() - started;
  out.push(row);
  console.log(JSON.stringify(row));
}
c.close();
fs.writeFileSync(path.join(OUTDIR, 'pass3-' + PORT + '-' + new Date().toISOString().replace(/[:.]/g, '-') + '.json'), JSON.stringify(out, null, 2));
console.log('DONE ' + out.length);
process.exit(0);

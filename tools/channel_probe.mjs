// Probe one sample article per publisher through a managed Edge + campus egress.
// usage: node channel-probe.mjs --port 9326 --in <channels.json> --outdir <dir>
// For each channel: navigate DOI -> wait out challenge -> read citation_pdf_url ->
// fetch bytes in page and POST to local sink; fallback: navigate to PDF and read
// the document body through Network.getResponseBody.
import fs from 'node:fs';
import path from 'node:path';

const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, '')] = process.argv[i + 1];
const PORT = Number(args.port || 9326);
const IN = args.in || 'examples/channels.json';
const OUTDIR = args.outdir || 'out';
const SINK = args.sink || 'http://127.0.0.1:8899';
const BASE = `http://127.0.0.1:${PORT}`;
const CHALLENGE = /just a moment|security verification|captcha|access denied|attention required|checking your browser|verify you are human|人机验证/i;
fs.mkdirSync(OUTDIR, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const channels = JSON.parse(fs.readFileSync(IN, 'utf8')).filter((c) => c.url);
const t0 = Date.now();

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
  const docs = [];
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.method === 'Network.responseReceived' && m.params.type === 'Document') {
      docs.push({ requestId: m.params.requestId, response: m.params.response });
    }
    if (m.id && pending.has(m.id)) {
      const p = pending.get(m.id);
      pending.delete(m.id);
      m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result);
    }
  };
  const send = (method, params = {}, timeout = 90000) => new Promise((resolve, reject) => {
    const myId = ++id;
    pending.set(myId, { resolve, reject });
    ws.send(JSON.stringify({ id: myId, method, params }));
    setTimeout(() => { if (pending.has(myId)) { pending.delete(myId); reject(new Error('timeout ' + method)); } }, timeout);
  });
  const open = new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error('ws error')); });
  const evaluate = async (expression, timeout = 60000) => {
    const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, timeout);
    if (r.exceptionDetails) throw new Error('JS: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result?.value;
  };
  return { open, send, evaluate, docs: () => docs, close: () => ws.close() };
}

const page = await targetFor();
const c = cdp(page.webSocketDebuggerUrl);
await c.open;
await c.send('Page.enable');
await c.send('Runtime.enable');
await c.send('Network.enable');

const results = [];

for (const ch of channels) {
  const started = Date.now();
  const row = { site: ch.name, doi: ch.doi, landing: ch.url, status: 'unknown', stage: '', bytes: 0, pdfUrl: null };
  try {
    c.docs().length = 0;
    await c.send('Page.navigate', { url: ch.url });
    let cleared = false, last = null;
    for (let i = 0; i < 120; i++) {
      await sleep(400);
      const s = await c.evaluate(`({
        href: location.href, ready: document.readyState,
        title: document.title || '',
        text: (document.body?.innerText || '').slice(0, 1200)
      })`).catch(() => null);
      if (!s) continue;
      last = s;
      const blocked = CHALLENGE.test(s.title + ' ' + s.text);
      if (!blocked && s.ready === 'complete' && !/^https:\/\/doi\.org\//.test(s.href)) { cleared = true; break; }
      if (blocked && i > 40) break;
    }
    row.finalUrl = last?.href || '';
    row.title = (last?.title || '').slice(0, 160);
    const docResp = c.docs()[c.docs().length - 1]?.response;
    row.httpStatus = docResp?.status || 0;
    if (!cleared) {
      row.stage = 'landing';
      row.status = CHALLENGE.test((last?.title || '') + ' ' + (last?.text || '')) ? 'captcha' : 'landing-failed';
      results.push(row);
      console.log(JSON.stringify(row));
      continue;
    }

    const meta = await c.evaluate(`(() => {
      const m = document.querySelector('meta[name="citation_pdf_url"], meta[name="eprints.document_url"]');
      const links = [...document.querySelectorAll('a[href]')]
        .map(a => a.href).filter(h => /pdf|download|fulltext/i.test(h))
        .filter((v, i, arr) => arr.indexOf(v) === i).slice(0, 14);
      const inst = /Tianjin University|天津大学/i.test(document.body.innerText.slice(0, 40000));
      return { pdf: m ? m.content : null, links, inst, ct: document.contentType };
    })()`);
    row.institutionText = !!meta?.inst;
    row.pdfUrl = meta?.pdf ? new URL(meta.pdf, last.href).href : (meta?.links || []).find((h) => /\.pdf(\?|$)/i.test(h)) || null;
    if (!row.pdfUrl) {
      row.stage = 'pdf-entry';
      row.status = (meta?.links || []).length ? 'no-pdf-link' : 'no-pdf-entry';
      row.links = (meta?.links || []).slice(0, 6);
      results.push(row);
      console.log(JSON.stringify(row));
      continue;
    }

    const got = await c.evaluate(`(async () => {
      try {
        const r = await fetch(${JSON.stringify(row.pdfUrl)}, { credentials: 'include', redirect: 'follow', signal: AbortSignal.timeout(45000) });
        const ct = r.headers.get('content-type') || '';
        const buf = new Uint8Array(await r.arrayBuffer());
        let head = ''; for (let i = 0; i < Math.min(5, buf.length); i++) head += String.fromCharCode(buf[i]);
        const okPdf = head === '%PDF-' || /pdf/i.test(ct);
        if (okPdf) window.__pdfBuf = buf;
        return { status: r.status, ct, len: buf.length, head, okPdf };
      } catch (e) { return { status: 0, err: String(e) }; }
    })()`, 90000);
    row.fetchStatus = got?.status;
    row.ct = got?.ct;
    row.bytes = got?.len || 0;
    if (got?.okPdf && got.len > 1000) {
      const name = ch.name.replace(/[^a-z0-9]+/gi, '_') + '.pdf';
      const posted = await c.evaluate(`(async () => {
        try { const r = await fetch(${JSON.stringify(SINK)} + '/save?name=' + encodeURIComponent(${JSON.stringify(name)}), { method: 'POST', body: window.__pdfBuf }); return await r.json(); }
        catch (e) { return { ok: false, err: String(e) }; }
      })()`).catch((e) => ({ ok: false, err: String(e) }));
      if (posted?.ok) { row.status = 'ok'; row.stage = 'sink'; row.file = posted.path; row.bytes = posted.bytes; }
      else { row.status = 'sink-failed'; row.stage = 'sink'; row.err = posted?.err; }
    } else {
      row.stage = 'pdf-fetch';
      row.status = got?.status === 403 ? 'browser-http-403' : got?.status === 202 ? 'http-202' : got?.status ? 'http-' + got.status : 'fetch-error';
      if (got?.err) row.err = got.err;
    }
  } catch (e) {
    row.stage = 'exception';
    row.status = 'error';
    row.err = String(e).slice(0, 200);
  }
  row.ms = Date.now() - started;
  results.push(row);
  console.log(JSON.stringify(row));
}

c.close();
fs.writeFileSync(path.join(OUTDIR, 'channels-' + PORT + '-' + new Date().toISOString().replace(/[:.]/g, '-') + '.json'), JSON.stringify(results, null, 2));
console.log('DONE ' + results.length + ' channels in ' + Math.round((Date.now() - t0) / 1000) + 's');
process.exit(0);


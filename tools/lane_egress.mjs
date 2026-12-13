#!/usr/bin/env node
/**
 * Layer-2 egress check: ask every managed Edge lane what IP it leaves from.
 *
 * A healthy `curl` through 127.0.0.1:8898 only proves the proxy itself is on
 * campus.  It does NOT prove the browser lanes are: a lane started without
 * `--proxy-server=127.0.0.1:8898` keeps leaving through the phone hotspot and
 * every Cloudflare-protected publisher answers "Just a moment".
 *
 * This script opens a throw-away tab in each lane, navigates to
 * https://ipinfo.io/json inside that browser and reads the rendered body.
 *
 * usage: node tools/lane_egress.mjs [--ports 9326,9327,9328] [--timeout 25000]
 * exit : 0 all lanes on campus, 2 otherwise
 */
const argv = process.argv.slice(2);
const argOf = (name, dflt) => {
  const i = argv.indexOf(name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : dflt;
};
const ports = argOf('--ports', '9326,9327,9328')
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean);
const timeoutMs = Number(argOf('--timeout', '25000'));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function cdpHttp(port, path, method = 'GET') {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 10000);
  try {
    const r = await fetch(`http://127.0.0.1:${port}/${path}`, { method, signal: ctrl.signal });
    if (!r.ok) throw new Error(`HTTP ${r.status} ${path}`);
    const text = await r.text();
    return text.trim() ? JSON.parse(text) : {};
  } finally {
    clearTimeout(timer);
  }
}

class Cdp {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.id && this.pending.has(m.id)) {
        const p = this.pending.get(m.id);
        this.pending.delete(m.id);
        m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result);
      }
    };
  }
  open() {
    return new Promise((res, rej) => {
      this.ws.onopen = res;
      this.ws.onerror = () => rej(new Error('websocket error'));
    });
  }
  send(method, params = {}, timeout = timeoutMs) {
    return new Promise((res, rej) => {
      const id = ++this.id;
      this.pending.set(id, { resolve: res, reject: rej });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          rej(new Error(`timeout ${method}`));
        }
      }, timeout);
    });
  }
  close() {
    try {
      this.ws.close();
    } catch {
      /* ignore */
    }
  }
}

async function checkLane(port) {
  let tab = null;
  let c = null;
  try {
    tab = await cdpHttp(port, 'json/new?about:blank', 'PUT');
    c = new Cdp(tab.webSocketDebuggerUrl);
    await c.open();
    await c.send('Page.enable');
    await c.send('Page.navigate', { url: 'https://ipinfo.io/json' });

    const deadline = Date.now() + timeoutMs;
    let body = '';
    while (Date.now() < deadline) {
      await sleep(700);
      try {
        const r = await c.send('Runtime.evaluate', {
          expression: 'document.body ? document.body.innerText : ""',
          returnByValue: true,
        });
        body = (r.result && r.result.value) || '';
        if (body.trim().startsWith('{')) break;
      } catch {
        /* navigation destroyed the context; retry */
      }
    }
    const j = JSON.parse(body);
    const ok = String(j.ip || '').startsWith('202.113.') && /AS4538/.test(String(j.org || ''));
    return { port, ok, ip: j.ip, org: j.org };
  } catch (e) {
    return { port, ok: false, error: String((e && e.message) || e) };
  } finally {
    if (c) c.close();
    if (tab && tab.id) {
      try {
        await cdpHttp(port, `json/close/${tab.id}`);
      } catch {
        /* ignore */
      }
    }
  }
}

const results = [];
for (const p of ports) results.push(await checkLane(p));

let allOk = true;
for (const r of results) {
  if (r.ok) {
    console.log(`lane ${r.port}: ok ${r.ip} ${r.org}`);
  } else {
    console.log(`lane ${r.port}: FAIL ${r.error || `${r.ip} ${r.org}`}`);
    allOk = false;
  }
}
// Give the WebSocket handles a moment to close: exiting immediately trips a libuv
// assertion on Windows (exit code 3221226505) after the per-lane lines were printed.
await new Promise((r) => setTimeout(r, 300));
process.exit(allOk ? 0 : 2);

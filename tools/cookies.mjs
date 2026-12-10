// Inspect cookies of a managed Edge tab through CDP.
// usage: node cookies.mjs --port 9327 --domains rsc.org,tju.edu.cn,taobao.com
const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, '')] = process.argv[i + 1];
const port = Number(args.port || 9327);
const domains = (args.domains || 'rsc.org,tju.edu.cn,taobao.com').split(',').map((s) => s.trim()).filter(Boolean);
const base = `http://127.0.0.1:${port}`;

const list = await (await fetch(`${base}/json/list`)).json();
const page = list.find((t) => t.type === 'page' && !t.url.startsWith('devtools://')) || (await (await fetch(`${base}/json/new?about:blank`, { method: 'PUT' })).json());
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result); }
};
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error('ws')); });
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const myId = ++id;
  pending.set(myId, { resolve, reject });
  ws.send(JSON.stringify({ id: myId, method, params }));
  setTimeout(() => { if (pending.has(myId)) { pending.delete(myId); reject(new Error('timeout ' + method)); } }, 30000);
});
await send('Network.enable');
const { cookies } = await send('Network.getAllCookies');

const now = Math.floor(Date.now() / 1000);
for (const d of domains) {
  const hit = cookies.filter((c) => c.domain.includes(d));
  const session = hit.filter((c) => c.expires === -1 || c.expires === 0).length;
  const expired = hit.filter((c) => c.expires > 0 && c.expires < now).length;
  console.log(`--- ${d}: ${hit.length} cookies (session=${session}, expired=${expired}) ---`);
  for (const c of hit.slice(0, 12)) {
    const exp = c.expires > 0 ? new Date(c.expires * 1000).toISOString().slice(0, 16) : 'session';
    console.log(`  ${c.name.padEnd(24)} len=${String(c.value.length).padEnd(5)} httpOnly=${c.httpOnly ? 1 : 0} exp=${exp} domain=${c.domain}`);
  }
}
ws.close();
process.exit(0);

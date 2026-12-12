#!/usr/bin/env python3
"""TJU 文献客户端 —— 本地单页应用后端（标准库 + Playwright，零第三方 Web 框架）。

功能：
  * 20 个出版社渠道，每个渠道可设篇数；点「获取文献」按渠道检索候选（Crossref 题录）。
  * 每个候选在托管 Edge（9326/9327/9328）里打开一个标签页，前端显示标题与「端口 + 标签序号」。
  * 点标题 → 把那个标签页/窗口置顶到桌面。
  * 「筛掉不满意」→ 关闭标签、移出列表，并可按该渠道补一篇。
  * 「批量下载」/「手动下载」→ 调 tools/pw_harvest.py（同一套取字节逻辑）。

运行：python client/server.py --port 8897
"""

import argparse
import datetime as dt
import glob
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(ROOT, "tmp", "client")
CHANNELS_FILE = os.path.join(ROOT, "examples", "channels.json")
PY = sys.executable

# ---------------------------------------------------------------- 渠道表
# prefix 用于 Crossref 检索；port 只是默认车道，实际按轮转分配。
CHANNELS = [
    ("SpringerLink", "10.1007", "springer"),
    ("IOP", "10.1088", "iopscience"),
    ("Nature", "10.1038", "nature"),
    ("ACS", "10.1021", "acs"),
    ("Emerald", "10.1108", "emerald"),
    ("CUP", "10.1017", "cup"),
    ("Science", "10.1126", "science"),
    ("ACM", "10.1145", "acm"),
    ("APS", "10.1103", "aps"),
    ("ASCE", "10.1061", "asce"),
    ("AIAA", "10.2514", "aiaa"),
    ("ASME", "10.1115", "asme"),
    ("De Gruyter", "10.1515", "degruyter"),
    ("AIP", "10.1063", "aip"),
    ("Wiley", "10.1002", "wiley"),
    ("Karger", "10.1159", "karger"),
    ("IEEE", "10.1109", "ieee"),
    ("ScienceDirect", "10.1016", "sciencedirect"),
    ("arXiv", "arxiv", "arxiv"),
    ("RSS", "rss", "rss"),
]
CH_BY_NAME = {c[0]: c for c in CHANNELS}

LOCK = threading.Lock()
STATE = {"items": [], "seq": 0, "job": None}
PAGES = {}          # tabId -> playwright Page
BROWSERS = {}       # port -> (playwright, browser, context)



PORTS = [9326, 9327, 9328]


def log(*a):
    print(f"[{dt.datetime.now():%H:%M:%S}]", *a, flush=True)


def ensure_state_dir():
    os.makedirs(STATE_DIR, exist_ok=True)
    load_state()


STATE_FILE = os.path.join(STATE_DIR, "state.json")


def save_state():
    """把候选列表落盘，重启 server 不丢列表。"""
    try:
        with LOCK:
            data = {"items": [dict(it) for it in STATE["items"]], "seq": STATE["seq"]}
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_FILE)
    except Exception as e:
        log("save_state failed", e)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") or []
        for it in items:
            # 上次运行开过的标签页已经不存在：标成待重开
            if it.get("status") in ("open", "listed"):
                it["status"] = "open-failed"
        with LOCK:
            STATE["items"] = items
            STATE["seq"] = int(data.get("seq") or len(items))
    except FileNotFoundError:
        pass
    except Exception as e:
        log("load_state failed", e)


# ------------------------------------------------- 标签页（CDP HTTP，无线程问题）
def cdp_json(port, path, method="GET", timeout=15):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/{path.lstrip('/')}", method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    return json.loads(body) if body.strip() else {}


def cdp_targets(port):
    try:
        data = cdp_json(port, "json/list")
        return data if isinstance(data, list) else []
    except Exception:
        return []


def open_tab(port, url, attempts=3):
    """用 CDP 的 /json/new 开标签页，返回 target（含 id 与 port）。"""
    last = None
    for i in range(attempts):
        try:
            target = cdp_json(port, "json/new?" + urllib.parse.quote(url, safe=""), method="PUT", timeout=20)
            if target.get("id"):
                target["port"] = port
                return target
            last = RuntimeError("no target id")
        except Exception as e:
            last = e
        time.sleep(0.8 + i)
    raise last if last else RuntimeError("open tab failed")


def focus_tab(tab_id):
    target = PAGES.get(tab_id)
    if not target:
        return False
    port = target.get("port")
    tid = target.get("id")
    try:
        cdp_json(port, f"json/activate/{tid}", timeout=8)
    except Exception:
        pass
    # 再把 Edge 窗口提到前台（按标签标题匹配窗口标题）
    try:
        title = ""
        for t in cdp_targets(port):
            if t.get("id") == tid:
                title = t.get("title") or ""
                break
        raise_edge_window(title)
    except Exception as e:
        log("focus warn", e)
    return True


def raise_edge_window(title):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    needle = (title or "")[:40].lower()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        t = buf.value.lower()
        if "edge" in t and (not needle or needle in t):
            found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    if found:
        user32.ShowWindow(found[0], 9)        # SW_RESTORE
        user32.SetForegroundWindow(found[0])
    return bool(found)


def close_tab(tab_id):
    target = PAGES.pop(tab_id, None)
    if not target:
        return False
    try:
        cdp_json(target.get("port"), f"json/close/{target.get('id')}", timeout=8)
    except Exception:
        pass
    return True


def check_egress(port=8898):
    """第一层门禁：curl 显式走本地校园代理，必须 202.113.* + AS4538。

    ipinfo 有时限流（429 / 空 body），所以退回 ipinfo.io/ip + ip-api.com 查 ASN。
    """
    proxy = f"http://127.0.0.1:{port}"

    def curl(url, timeout="12"):
        out = subprocess.run(
            ["curl.exe", "-s", "-m", timeout, "-x", proxy, url],
            capture_output=True, text=True, timeout=25)
        return (out.stdout or "").strip()

    ip = org = None
    try:
        data = json.loads(curl("https://ipinfo.io/json") or "{}")
        if isinstance(data, dict):
            ip = str(data.get("ip") or "") or None
            org = str(data.get("org") or "") or None
    except Exception:
        pass

    if not ip:
        try:
            ip = curl("https://ipinfo.io/ip") or None
        except Exception:
            ip = None
    if not org and ip:
        try:
            info = json.loads(curl(f"http://ip-api.com/json/{ip}?fields=as,isp,country") or "{}")
            org = str(info.get("as") or info.get("isp") or "") or None
        except Exception:
            org = None

    ok = bool(ip and ip.startswith("202.113.") and org and "AS4538" in org)
    return {"ok": ok, "ip": ip, "org": org, "port": port}


# ---------------------------------------------------------------- 检索
def crossref(prefix, rows, query):
    q = urllib.parse.urlencode({
        "rows": max(rows * 3, 20),
        "filter": "type:journal-article,from-pub-date:2019-01-01",
        "select": "DOI,title,author,issued,container-title",
        "mailto": "dsh@example.com",
    })
    if query:
        q += "&query=" + urllib.parse.quote(query)
    url = f"https://api.crossref.org/prefixes/{prefix}/works?{q}"
    req = urllib.request.Request(url, headers={"User-Agent": "tju-lit-client/0.1 (mailto:dsh@example.com)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def search_channel(name, n, query=""):
    ch = CH_BY_NAME.get(name)
    if not ch:
        return []
    _, prefix, _slug = ch
    if prefix in ("arxiv", "rss"):
        return []          # 这两个渠道走别的方式，客户端里只占位
    try:
        data = crossref(prefix, n, query)
    except Exception as e:
        log("crossref failed", name, e)
        return []
    out = []
    for it in data.get("message", {}).get("items", []):
        doi = it.get("DOI")
        title = (it.get("title") or [""])[0].strip()
        if not doi or not title:
            continue
        year = ""
        try:
            year = str(it["issued"]["date-parts"][0][0])
        except Exception:
            pass
        venue = (it.get("container-title") or [""])[0]
        out.append({"channel": name, "doi": doi, "title": html.unescape(title),
                    "year": year, "venue": html.unescape(venue)})
    return out


def dedupe(channel, cands, n, have_dois):
    picked = []
    for c in cands:
        if c["doi"].lower() in have_dois:
            continue
        have_dois.add(c["doi"].lower())
        picked.append(c)
        if len(picked) >= n:
            break
    return picked


# ---------------------------------------------------------------- 下载
def run_download(items, outdir):
    ensure_state_dir()
    os.makedirs(outdir, exist_ok=True)
    spec = [{"name": it["channel"], "doi": it["doi"],
             "url": f"https://doi.org/{it['doi']}", "title": it["title"]} for it in items]
    spec_path = os.path.join(STATE_DIR, "download-input.json")
    with open(spec_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
    cmd = [PY, os.path.join(ROOT, "tools", "pw_harvest.py"),
           "--in", spec_path, "--outdir", outdir, "--port", str(PORTS[0]), "--wait", "90"]
    log("run", " ".join(cmd))
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    results = {}
    for line in proc.stdout:
        line = line.rstrip("\n")
        STATE["job"] = {"running": True, "line": line[-300:]}
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except Exception:
                continue
            site, doi = obj.get("site"), obj.get("doi")
            if site and doi:
                results[doi.lower()] = obj
                STATE["job"]["results"] = results
    proc.wait()
    # pw_harvest 的逐条 JSON 不带 doi，用落盘结果里的 landing URL 反解 doi，再与候选对齐
    results = {}
    try:
        files = sorted(glob.glob(os.path.join(outdir, "pw-*.json")), key=os.path.getmtime)
        if files:
            with open(files[-1], encoding="utf-8") as f:
                data = json.load(f)
            for obj in (data if isinstance(data, list) else [data]):
                m = re.search(r"(10\.\d{4,9}/[^\s?#]+)", str(obj.get("landing") or ""))
                key = (m.group(1) if m else str(obj.get("doi") or "")).lower()
                if key:
                    results[key] = obj
    except Exception as e:
        log("parse harvest result failed", e)
    STATE["job"] = {"running": False, "returncode": proc.returncode, "results": results}
    return results


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "tju-lit-client/0.1"

    def _send(self, code, obj=None, ctype="application/json; charset=utf-8"):
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
            with open(p, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/channels":
            with LOCK:
                counts = {}
                for it in STATE["items"]:
                    counts[it["channel"]] = counts.get(it["channel"], 0) + 1
            return self._send(200, {"channels": [{"name": c[0], "prefix": c[1]} for c in CHANNELS], "counts": counts})
        if path == "/api/state":
            with LOCK:
                items = [dict(it) for it in STATE["items"]]
                job = STATE["job"]
            return self._send(200, {"items": items, "job": job, "ports": PORTS})
        if path == "/api/egress":
            return self._send(200, check_egress())
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._body()
        except Exception as e:
            return self._send(400, {"error": f"bad json: {e}"})
        try:
            if path == "/api/search":
                return self._send(200, self.api_search(body))
            if path == "/api/focus":
                return self._send(200, {"ok": focus_tab(body.get("tabId"))})
            if path == "/api/drop":
                return self._send(200, self.api_drop(body))
            if path == "/api/clear":
                return self._send(200, self.api_clear(body))
            if path == "/api/download":
                return self._send(200, self.api_download(body))
            if path == "/api/open":
                return self._send(200, self.api_open(body))
            if path == "/api/retry-open":
                return self._send(200, self.api_retry_open())
            if path == "/api/egress-on":
                return self._send(200, self.api_egress_on(body))
        except Exception as e:
            log("api error", path, e)
            return self._send(500, {"error": str(e)})
        return self._send(404, {"error": "not found"})

    # ---- endpoints
    def api_search(self, body):
        channel = body.get("channel")
        n = max(1, min(int(body.get("n") or 1), 20))
        query = (body.get("query") or "").strip()
        cands = search_channel(channel, n, query)
        with LOCK:
            have = {it["doi"].lower() for it in STATE["items"]}
            picked = dedupe(channel, cands, n, have)
            added = []
            for c in picked:
                STATE["seq"] += 1
                tab_id = f"t{STATE['seq']}"
                port = PORTS[(STATE["seq"] - 1) % len(PORTS)]
                item = {**c, "tabId": tab_id, "port": port, "status": "listed",
                        "outfile": None, "bytes": None}
                STATE["items"].append(item)
                added.append(dict(item))
        # 开标签放锁外，避免阻塞其它请求
        for item in added:
            try:
                page = open_tab(item["port"], f"https://doi.org/{item['doi']}")
                PAGES[item["tabId"]] = page
                with LOCK:
                    for it in STATE["items"]:
                        if it["tabId"] == item["tabId"]:
                            it["status"] = "open"
                            it["error"] = None
            except Exception as e:
                log("open tab failed", item["doi"], e)
                with LOCK:
                    for it in STATE["items"]:
                        if it["tabId"] == item["tabId"]:
                            it["status"] = "open-failed"
                            it["error"] = f"{type(e).__name__}: {e}"[:300]
        with LOCK:
            snapshot = [dict(it) for it in STATE["items"]]
        save_state()
        return {"added": added, "items": snapshot}

    def api_open(self, body):
        doi = body.get("doi")
        port = int(body.get("port") or PORTS[0])
        with LOCK:
            for it in STATE["items"]:
                if it["doi"] == doi:
                    return {"ok": True, "item": dict(it)}
            STATE["seq"] += 1
            tab_id = f"t{STATE['seq']}"
        page = open_tab(port, f"https://doi.org/{doi}")
        PAGES[tab_id] = page
        item = {"channel": body.get("channel") or "manual", "doi": doi, "title": body.get("title") or doi,
                "year": "", "venue": "", "tabId": tab_id, "port": port, "status": "open",
                "outfile": None, "bytes": None}
        with LOCK:
            STATE["items"].append(item)
        save_state()
        return {"ok": True, "item": item}

    def api_retry_open(self):
        """重开所有「待开标签 / 打开失败」的条目。"""
        todo = [it for it in STATE["items"] if it["status"] in ("listed", "open-failed")]
        opened = 0
        for it in todo:
            try:
                page = open_tab(it["port"], f"https://doi.org/{it['doi']}")
                PAGES[it["tabId"]] = page
                with LOCK:
                    it["status"] = "open"
                opened += 1
            except Exception as e:
                log("retry open failed", it["doi"], e)
                with LOCK:
                    it["status"] = "open-failed"
        save_state()
        return {"retried": len(todo), "opened": opened}

    def api_egress_on(self, body):
        """切校园出口：优先触发最高权限计划任务 LitCampusOn（不弹 UAC），再轮询门禁。"""
        adapter = (body.get("adapter") or os.environ.get("LIT_CAMPUS_ADAPTER") or "WLAN 6").strip()
        task = os.environ.get("LIT_CAMPUS_TASK") or "LitCampusOn"
        tail = []
        try:
            run = subprocess.run(["schtasks", "/run", "/tn", task],
                                 capture_output=True, text=True, timeout=20)
            tail.append((run.stdout or run.stderr or "").strip()[:200])
        except Exception as e:
            tail.append(f"schtasks failed: {e}")

        # 任务内部：连 tjuwlan → 调接口跃点 → 重启 8898 → 自检；这里等它出结果
        gate = {"ok": False}
        for _ in range(25):
            time.sleep(2)
            gate = check_egress()
            if gate.get("ok"):
                break
        gate = dict(gate)
        gate["adapter"] = adapter
        gate["task"] = task
        gate["script_tail"] = tail
        return gate

    def api_clear(self, body):
        only_failed = bool(body.get("onlyFailed"))
        with LOCK:
            if only_failed:
                keep = [it for it in STATE["items"] if it.get("status") == "ok"]
            else:
                keep = []
            removed = len(STATE["items"]) - len(keep)
            STATE["items"] = keep
        save_state()
        return {"removed": removed}

    def api_drop(self, body):
        tab_id = body.get("tabId")
        with LOCK:
            kept = []
            dropped = None
            for it in STATE["items"]:
                if it["tabId"] == tab_id:
                    dropped = it
                else:
                    kept.append(it)
            STATE["items"] = kept
        close_tab(tab_id)
        save_state()
        return {"dropped": dropped}

    def api_download(self, body):
        tab_ids = set(body.get("tabIds") or [])
        with LOCK:
            if tab_ids:
                items = [dict(it) for it in STATE["items"] if it["tabId"] in tab_ids]
            else:
                items = [dict(it) for it in STATE["items"]]
        if not items:
            return {"error": "没有可下载的条目"}
        outdir = body.get("outdir") or os.path.join(
            ROOT, "tmp", "client", f"run-{dt.datetime.now():%Y%m%d-%H%M%S}")
        results = run_download(items, outdir)
        with LOCK:
            for it in STATE["items"]:
                r = results.get(it["doi"].lower())
                if not r:
                    continue
                it["status"] = r.get("status") or it["status"]
                it["outfile"] = r.get("file")
                it["bytes"] = r.get("bytes")
            snapshot = [dict(it) for it in STATE["items"]]
        ok = sum(1 for r in results.values() if r.get("status") == "ok")
        save_state()
        return {"outdir": outdir, "ok": ok, "total": len(items), "items": snapshot}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8897)
    a = ap.parse_args()
    ensure_state_dir()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    log(f"client on http://127.0.0.1:{a.port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()




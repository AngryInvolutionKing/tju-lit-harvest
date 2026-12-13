"""Batch runner: gate -> lanes -> per-item hard deadline -> run.json.

Design borrowed from PaperSearch:

* every run gets its own directory with `run.json` (structured, resumable) and
  a line in `runs/index.jsonl` (history);
* a per-item deadline is enforced from outside the worker, so one stuck
  publisher cannot eat a lane (PaperSearch solves the same problem with stage
  level AbortSignal);
* failures are recorded as codes and then mapped to the five classes in
  `failure_map.py`, never as a free-form string;
* the same run.json is pushed to PaperSearch's own progress capsule (`tools/capsule_ps.py`) or `tools/capsule.py` (Tk fallback)
  left headless in a script.

usage:
  python tools/tju_batch.py --in items.json --out out/batch1            # 默认用 PaperSearch 胶囊
  python tools/tju_batch.py --in items.json --out out/batch1 --resume
"""

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import failure_map as fm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BJ = timezone(timedelta(hours=8))


def stamp():
    return datetime.now(BJ).strftime("%Y%m%d-%H%M%S")


def iso():
    return datetime.now(BJ).isoformat(timespec="seconds")


def egress_check(port, timeout=20):
    """Layer 1: is the proxy itself leaving from campus?"""
    proxy = "http://127.0.0.1:%d" % port
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    try:
        with opener.open("https://ipinfo.io/json", timeout=timeout) as r:
            j = json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"ok": False, "error": str(e)[:160], "port": port}
    ip = str(j.get("ip") or "")
    org = str(j.get("org") or "")
    return {"ok": ip.startswith("202.113.") and "AS4538" in org, "ip": ip, "org": org, "port": port}


def lane_check(ports, timeout=90):
    """Layer 2: is each managed Edge lane leaving from campus?"""
    cmd = ["node", os.path.join(ROOT, "tools", "lane_egress.mjs"), "--ports", ",".join(str(p) for p in ports)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"ok": proc.returncode == 0, "output": (proc.stdout or "").strip(), "code": proc.returncode}
    except Exception as e:
        return {"ok": False, "error": str(e)[:160], "output": ""}


class Run:
    def __init__(self, args):
        self.args = args
        self.run_id = stamp()
        self.dir = os.path.abspath(args.out)
        self.pdfdir = os.path.join(self.dir, "pdfs")
        self.tmpdir = os.path.join(self.dir, "tmp")
        os.makedirs(self.pdfdir, exist_ok=True)
        os.makedirs(self.tmpdir, exist_ok=True)
        self.lock = threading.Lock()
        self.items = []
        self.events = []
        self.lanes = {str(p): {"stage": "idle", "item": ""} for p in args.ports}
        self.started = iso()
        self.finished = None
        self.egress = {}
        self.state_path = os.path.join(self.dir, "run.json")
        self.capsule_mode = getattr(args, "capsule", "off")
        self.current = {}

    # ---- state
    def snapshot(self):
        items = [i for i in self.items if i]
        total = len(self.items)
        ok = sum(1 for i in items if i["status"] == "ok")
        failed = sum(1 for i in items if i["status"] == "failed")
        skipped = sum(1 for i in items if i["status"] == "skipped")
        done = ok + failed + skipped
        elapsed = time.time() - self.t0
        eta = None
        if done and done < total:
            eta = int(elapsed / done * (total - done))
        return {
            "runId": self.run_id,
            "startedAt": self.started,
            "finishedAt": self.finished,
            "outdir": self.dir,
            "current": self.current,
            "egress": self.egress,
            "lanes": self.lanes,
            "items": items,
            "events": self.events[-20:],
            "progress": {
                "total": total,
                "done": done,
                "ok": ok,
                "failed": failed,
                "skipped": skipped,
                "percent": int(done * 100 / total) if total else 0,
                "etaSeconds": eta,
            },
        }

    def flush(self):
        snap = self.snapshot()
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.state_path)
        if self.capsule_mode == "paper-search":
            try:
                import capsule_ps

                capsule_ps.push(snap, start_window=False)
            except Exception as e:
                print("paper-search capsule: %s" % e, file=sys.stderr)

    def log(self, text):
        with self.lock:
            self.events.append({"at": iso(), "text": text[:160]})
            self.flush()

    def lane(self, port, stage, item=""):
        with self.lock:
            self.lanes[str(port)] = {"stage": stage, "item": item[:120]}
            self.flush()

    # ---- work
    def run_item(self, lane, item):
        spec = os.path.join(self.tmpdir, "item-%02d.json" % item["i"])
        with open(spec, "w", encoding="utf-8") as f:
            json.dump([{"name": item["channel"], "url": item.get("url") or ("https://doi.org/" + item["doi"])}], f)
        cmd = [PY, "-u", os.path.join(ROOT, "tools", "pw_harvest.py"),
               "--port", str(lane), "--in", spec, "--outdir", self.pdfdir,
               "--wait", str(self.args.wait)]
        self.current = {"channel": item["channel"], "doi": item["doi"], "title": item.get("title") or "", "stage": "fetching"}
        self.lane(lane, "fetching", item["doi"])
        t0 = time.time()
        code = "ok"
        row = {}
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.args.item_timeout)
            lines = [ln for ln in (proc.stdout or "").splitlines() if ln.startswith("{")]
            if lines:
                row = json.loads(lines[-1])
                code = row.get("status") or "no-bytes"
            else:
                code = "fetch-error"
                row = {"err": (proc.stderr or "")[-300:]}
        except subprocess.TimeoutExpired:
            code = "timeout"
            row = {"err": "item deadline %ss" % self.args.item_timeout}
        seconds = round(time.time() - t0, 1)

        rec = {
            "i": item["i"],
            "channel": item["channel"],
            "doi": item["doi"],
            "title": (row.get("title") or item.get("title") or "")[:160],
            "lane": lane,
            "status": "ok" if code == "ok" else ("skipped" if code == "skipped" else "failed"),
            "code": "" if code == "ok" else code,
            "class": "" if code == "ok" else fm.classify(code),
            "bytes": row.get("bytes") or 0,
            "file": row.get("file") or "",
            "url": row.get("landing") or "",
            "seconds": seconds,
            "err": (row.get("err") or "")[:200],
            "candidates": row.get("candidates") or [],
        }
        with self.lock:
            self.items[item["i"]] = rec
        self.lane(lane, "idle")
        self.log("%s %s %s" % (rec["channel"], "%d B" % rec["bytes"] if rec["status"] == "ok" else rec["code"], rec["doi"]))

    def worker(self, lane, tasks):
        while True:
            try:
                item = tasks.get_nowait()
            except queue.Empty:
                return
            try:
                self.run_item(lane, item)
            except Exception as e:  # never kill the lane
                with self.lock:
                    self.items[item["i"]] = {
                        "i": item["i"], "channel": item["channel"], "doi": item["doi"], "title": "",
                        "lane": lane, "status": "failed", "code": "fetch-error",
                        "class": fm.classify("fetch-error"), "bytes": 0, "file": "", "url": "",
                        "seconds": 0, "err": str(e)[:200], "candidates": [],
                    }
                self.log("lane %s error %s" % (lane, str(e)[:80]))


def load_items(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get("items") or []
    out = []
    for i, ch in enumerate(data):
        doi = (ch.get("doi") or "").strip()
        if not doi:
            continue
        out.append({
            "i": len(out),
            "channel": ch.get("channel") or ch.get("name") or "item",
            "doi": doi,
            "title": ch.get("title") or "",
            "url": ch.get("url") or "",
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="infile", required=True, help="items JSON: [{channel, doi, url?}]")
    ap.add_argument("--out", required=True, help="run directory (run.json + pdfs/)")
    ap.add_argument("--lanes", default="9326,9327,9328")
    ap.add_argument("--egress-port", type=int, default=8898)
    ap.add_argument("--wait", type=int, default=90, help="landing page wait, passed to pw_harvest")
    ap.add_argument("--item-timeout", type=int, default=240, help="hard deadline per item in seconds")
    ap.add_argument("--resume", action="store_true", help="skip items whose PDF already exists in this run dir")
    ap.add_argument("--capsule", choices=["paper-search", "tk", "off"], default="paper-search",
                    help="progress window: paper-search (default: PaperSearch 自己的胶囊) / tk / off")
    ap.add_argument("--skip-gate", action="store_true")
    args = ap.parse_args()

    ports = [int(p.strip()) for p in args.lanes.split(",") if p.strip()]
    args.ports = ports
    run = Run(args)
    run.t0 = time.time()
    items = load_items(args.infile)

    if not args.skip_gate:
        run.lane(ports[0], "gate")
        eg = egress_check(args.egress_port)
        lanes = lane_check(ports) if eg.get("ok") else {"ok": False, "output": "skipped (proxy not campus)"}
        run.egress = {"proxy": eg, "lanes": lanes}
        if not (eg.get("ok") and lanes.get("ok")):
            run.finished = iso()
            run.flush()
            print(json.dumps(run.snapshot(), ensure_ascii=False, indent=1))
            print("EGRESS-NOT-CAMPUS", file=sys.stderr)
            return 2
        run.log("gate ok %s %s" % (eg.get("ip"), eg.get("org", "")[:40]))

    done_keys = set()
    if args.resume:
        for name in os.listdir(run.pdfdir):
            if name.lower().endswith(".pdf"):
                done_keys.add(name.lower())
    tasks = queue.Queue()
    for it in items:
        key = (it["channel"] + ".pdf").replace("/", "_").lower()
        if args.resume and key in done_keys:
            run.items.append({"i": it["i"], "channel": it["channel"], "doi": it["doi"], "title": it["title"],
                              "lane": 0, "status": "skipped", "code": "", "class": "", "bytes": 0,
                              "file": os.path.join(run.pdfdir, key), "url": "", "seconds": 0, "err": "",
                              "candidates": []})
            continue
        run.items.append(None)
        tasks.put(it)
    run.flush()

    if args.capsule == "paper-search":
        try:
            import capsule_ps

            info = capsule_ps.push(run.snapshot())
            print("capsule: PaperSearch pid=%s state=%s" % (info.get("pid"), info.get("path")), file=sys.stderr)
        except Exception as e:
            print("capsule failed: %s" % e, file=sys.stderr)
    elif args.capsule == "tk":
        try:
            subprocess.Popen([sys.executable.replace("python.exe", "pythonw.exe"),
                              os.path.join(ROOT, "tools", "capsule.py"), "--run", run.dir],
                             close_fds=True)
        except Exception as e:
            print("capsule failed: %s" % e, file=sys.stderr)

    threads = []
    for lane in ports:
        t = threading.Thread(target=run.worker, args=(lane, tasks), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()

    run.finished = iso()
    run.flush()

    with open(os.path.join(os.path.dirname(run.dir), "index.jsonl"), "a", encoding="utf-8") as f:
        snap = run.snapshot()
        f.write(json.dumps({"runId": snap["runId"], "startedAt": snap["startedAt"], "finishedAt": snap["finishedAt"],
                            "progress": snap["progress"], "egress": (snap["egress"].get("proxy") or {}),
                            "classes": fm.counts_by_class(snap["items"])}, ensure_ascii=False) + "\n")

    snap = run.snapshot()
    print(json.dumps({"run": run.dir, "progress": snap["progress"],
                      "classes": fm.counts_by_class(snap["items"])}, ensure_ascii=False, indent=1))
    return 0 if snap["progress"]["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

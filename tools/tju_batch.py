"""One journal and capsule for campus Edge lanes and PaperSearch school batches."""

import argparse
import base64
from collections import Counter
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import failure_map as fm
import pick_candidates as pick
import ps_fetch as ps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BJ = timezone(timedelta(hours=8))


def stamp():
    return datetime.now(BJ).strftime("%Y%m%d-%H%M%S")


def iso():
    return datetime.now(BJ).isoformat(timespec="seconds")



# ---- Zotero (optional): hand each fetched paper to PaperSearch's zotero_save
def _zotero_counts(items):
    saved = sum(1 for i in items if isinstance(i.get("zotero"), dict) and i["zotero"].get("ok"))
    failed = sum(1 for i in items if isinstance(i.get("zotero"), dict) and not i["zotero"].get("ok"))
    return {"saved": saved, "failed": failed}


def paper_search_cmd():
    given = os.environ.get("PAPER_SEARCH_CLI")
    if given:
        try:
            parts = json.loads(given)
            if isinstance(parts, list) and parts:
                return [str(x) for x in parts]
        except ValueError:
            pass
    found = shutil.which("paper-search")
    if found:
        return [found]
    appdata = os.environ.get("APPDATA")
    if appdata:
        shim = os.path.join(appdata, "npm", "paper-search.cmd")
        if os.path.isfile(shim):
            return [shim]
    return None


def zotero_save(doi, pdf=None, dry=False, collection=None, timeout=180):
    """Save one paper (DOI + the PDF we just wrote) into the local Zotero library through PaperSearch.

    Returns {ok, message, counts?}; never raises, so a Zotero problem never fails the download.
    """
    cmd = paper_search_cmd()
    if not cmd:
        return {"ok": False, "code": "cli-missing", "message": "paper-search not on PATH (set PAPER_SEARCH_CLI)"}
    paper = {"doi": doi}
    if pdf and os.path.isfile(pdf):
        paper["pdf"] = os.path.abspath(pdf)
    payload = {"papers": [paper], "dryRun": bool(dry)}
    if collection:
        payload["collection"] = collection
    payload = json.dumps(payload, ensure_ascii=False)
    try:
        proc = subprocess.run(cmd + ["run", "zotero_save", "--json-args", payload],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
        data = json.loads(lines[-1]) if lines else {}
        return {"ok": bool(data.get("ok")),
                "message": (data.get("message") or "")[:200],
                "counts": (data.get("data") or {}).get("counts") or {}}
    except Exception as e:
        return {"ok": False, "code": "zotero-error", "message": "%s: %s" % (type(e).__name__, e)[:200]}


def egress_check(port, timeout=10):
    cmd = ["curl.exe" if os.name == "nt" else "curl", "--noproxy", "", "-sS",
           "-m", str(timeout), "-x", "http://127.0.0.1:%d" % port,
           "-w", "\n%{http_code}", "https://ipinfo.io/json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout + 2, check=True)
        body, _, status = proc.stdout.strip().rpartition("\n")
        info = json.loads(body)
        ip, org = str(info.get("ip") or ""), str(info.get("org") or "")
        return {"ok": status == "200" and ip.startswith("202.113.") and org.split()[:1] == ["AS4538"],
                "http": int(status), "ip": ip, "org": org, "port": port}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": str(exc)[:160], "port": port}


def lane_check(ports, timeout=90):
    cmd = ["node", os.path.join(ROOT, "tools", "lane_egress.mjs"), "--ports", ",".join(map(str, ports))]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
        out = proc.stdout.strip()
        found = set(re.findall(r"^lane (\d+): ok 202\.113\.\S+ AS4538(?:[ \r]|$)", out, re.M))
        return {"ok": found == set(map(str, ports)), "output": out, "code": proc.returncode}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": str(exc)[:160], "output": ""}


DAILY_CHANNELS = tuple(pick.CHANNELS)[:18]
EXPECTED_ROUTES = (
    "lane", "lane", "school", "school", "lane", "manual", "school", "lane",
    "school", "school", "school", "school", "manual", "school", "school",
    "lane", "lane", "lane",
)
FALLBACK_CODES = {"egress-blocked", "cloudflare", "landing-blocked",
                  "browser-http-403", "http-403", "403"}
STOP_CODES = {"captcha", "captcha-required", "challenge-required", "needs-login",
              "login-not-reached", "login-timeout", "subscription-unavailable"}


def validate_routes():
    if tuple(pick.ROUTES.get(channel) for channel in DAILY_CHANNELS) != EXPECTED_ROUTES:
        raise ValueError("daily channel routes no longer match pick_candidates.ROUTES")


def load_items(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):
        data = data.get("items", [])
    out, seen = [], set()
    for ch in data:
        doi = ps.normalize_doi(ch.get("doi"))
        if not doi or doi in seen:
            continue
        seen.add(doi)
        out.append({"i": len(out), "channel": ch.get("channel") or ch.get("name") or "item",
                    "doi": doi, "title": ch.get("title") or "", "inputUrl": ch.get("url") or ""})
    return out


def route_for(item, engine, forced):
    return forced.get(item["channel"], pick.ROUTES.get(item["channel"], "manual")) if engine == "auto" else engine


def evidence_url(item, url=""):
    for candidate in (url, item.get("inputUrl", "")):
        p = urlsplit(candidate)
        if p.scheme == "https" and p.hostname and not re.search(
                r"sciencedirectassets\.com|/pdfft|/stampPDF/|\.pdf(?:$|/)", candidate, re.I):
            return urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    return "https://doi.org/" + item["doi"]


def pdf_size(path):
    if not path:
        return 0
    try:
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            if f.read(5) != b"%PDF-":
                return 0
            f.seek(max(0, size - 64))
            return size if f.read().rstrip().endswith(b"%%EOF") else 0
    except OSError:
        return 0


class Run:
    def __init__(self, args, inputs):
        self.args = args
        self.run_id = stamp()
        self.dir = Path(args.out).resolve()
        self.pdfdir = self.dir / "pdfs"
        self.tmpdir = self.dir / "tmp"
        self.pdfdir.mkdir(parents=True, exist_ok=True)
        self.tmpdir.mkdir(exist_ok=True)
        self.state_path = self.dir / "run.json"
        self.identity = [[x["channel"], x["doi"], x["inputUrl"]] for x in inputs]
        self.items, self.events = [], []
        self.lanes = {str(p): {"stage": "idle", "item": ""} for p in args.ports}
        self.started, self.finished, self.t0 = iso(), None, time.monotonic()
        self.egress, self.current = {}, {}
        self.lock = threading.Lock()
        self.capsule_started = False
        previous = {}
        if args.resume and self.state_path.is_file():
            prior = json.loads(self.state_path.read_text(encoding="utf-8-sig"))
            if prior.get("input") == self.identity:
                previous = {x["doi"]: x for x in prior["items"]}
            else:
                raise ValueError("--resume requires the original candidate list; use a new --out")
        for item in inputs:
            prior = previous.get(item["doi"], {})
            route = route_for(item, args.engine, args.force_route)
            attempts = prior.get("attempts", [])
            for attempt in attempts:
                if attempt["status"] == "running":
                    attempt.update(status="failed", code="timeout", endedAt=iso())
            rec = {**item, "route": route, "engine": "school" if route == "school" else "lane",
                   "lane": 0, "status": "pending", "code": "", "class": "", "bytes": 0,
                   "file": "", "url": evidence_url(item), "seconds": 0, "err": "",
                   "candidates": [], "attempts": attempts, "evidenceUrl": evidence_url(item)}
            file = Path(prior["file"]).resolve() if prior.get("file") else None
            if (prior.get("status") in ("ok", "skipped") and file and file.is_relative_to(self.pdfdir)
                    and pdf_size(file)):
                rec.update(prior)
                rec.update(status="skipped", i=item["i"], route=route)
            elif attempts and (route == "manual" or len(attempts) >= 2
                               or fm._norm(attempts[-1].get("code")) in STOP_CODES):
                rec.update(prior)
                code = attempts[-1]["code"] or "no-bytes"
                rec.update(status="failed", i=item["i"], route=route, code=code,
                           bytes=0, file="", **{"class": fm.classify(code)})
            self.items.append(rec)
        self.site_attempts = Counter()
        for rec in self.items:
            self.site_attempts[rec["channel"]] += len(rec["attempts"])

    def snapshot(self):
        total = len(self.items)
        totals = Counter(i["status"] for i in self.items)
        done = totals["ok"] + totals["failed"] + totals["skipped"]
        engines = Counter(i["engine"] for i in self.items if i["attempts"] or i["status"] == "skipped")
        return {
            "runId": self.run_id, "startedAt": self.started, "finishedAt": self.finished,
            "outdir": str(self.dir), "input": self.identity, "current": self.current,
            "egress": self.egress, "lanes": self.lanes, "zotero": _zotero_counts(self.items),
            "items": self.items, "events": self.events[-20:],
            "site_attempts": dict(self.site_attempts),
            "engine_mix": {k: engines[k] for k in ("lane", "school")},
            "progress": {"total": total, "done": done, "ok": totals["ok"], "failed": totals["failed"],
                         "skipped": totals["skipped"], "percent": int(done * 100 / total) if total else 0,
                         "etaSeconds": round((time.monotonic() - self.t0) / done * (total - done))
                         if done and done < total else None},
        }

    def flush(self):
        snap = self.snapshot()
        ps.flush(str(self.state_path), snap)
        if self.capsule_started:
            try:
                import capsule_ps
                capsule_ps.push(snap, start_window=False)
            except Exception as exc:
                print("capsule update: %s" % type(exc).__name__, file=sys.stderr)

    def start_capsule(self):
        if self.args.capsule == "paper-search":
            try:
                import capsule_ps
                info = capsule_ps.push(self.snapshot())
                self.capsule_started = True
                print("capsule: PaperSearch pid=%s state=%s" % (info["pid"], info["path"]), file=sys.stderr)
            except Exception as exc:
                print("capsule start: %s" % exc, file=sys.stderr)

    def school_gate(self):
        cfg = ps.school_proxy_check(self.args.egress_port)
        self.egress["school"] = {"ok": cfg["ok"] and self.egress["proxy"]["ok"],
                                "proxy": self.egress["proxy"], "config": cfg}
        self.flush()
        return self.egress["school"]["ok"]

    def start_attempt(self, rec, engine, lane):
        channel = rec["channel"]
        limit = 1 if self.args.engine == "auto" and pick.ROUTES.get(channel, "manual") == "manual" else 2
        if len(rec["attempts"]) >= limit or self.site_attempts[channel] >= limit:
            code = rec["code"] or "fetch-error"
            rec.update(status="failed", code=code, **{"class": fm.classify(code)},
                       err="attempt limit reached for %s" % channel)
            return None
        a = {"engine": engine, "startedAt": iso(), "endedAt": None, "status": "running",
             "code": "", "bytes": 0, "file": ""}
        rec["attempts"].append(a)
        self.site_attempts[channel] += 1
        rec.update(engine=engine, lane=lane, status="running")
        self.current = {"channel": rec["channel"], "doi": rec["doi"], "title": rec["title"], "stage": "fetching"}
        if lane:
            self.lanes[str(lane)] = {"stage": "fetching", "item": rec["doi"]}
        return a

    def finish_attempt(self, rec, a, row):
        code = row.get("code") or ("fetch-error" if row.get("status") != "ok" else "")
        source = row.get("file") or ""
        size = pdf_size(source) if not code else 0
        if not code and not size:
            code = "no-bytes"
        final_file = ""
        if size:
            name = re.sub(r"[^a-zA-Z0-9 _-]", "_", rec["channel"])
            if sum(i["channel"] == rec["channel"] for i in self.items) > 1:
                name += "-%02d" % (rec["i"] + 1)
            dest = self.pdfdir / (name + ".pdf")
            try:
                if Path(source).resolve() != dest:
                    shutil.copyfile(source, dest)
                final_file = str(dest)
            except OSError as exc:
                code, size = "fetch-error", 0
                row["err"] = str(exc)[:160]
        status = "failed" if code else "ok"
        url = evidence_url(rec, row.get("url", "") if a["engine"] == "lane" else "")
        a.update(endedAt=iso(), status=status, code=code, bytes=size, file=final_file)
        if a["engine"] == "school":
            for key in ("startedAt", "endedAt"):
                backend_value = row.get(key)
                if isinstance(backend_value, str):
                    try:
                        parsed = datetime.fromisoformat(backend_value)
                    except ValueError:
                        continue
                    if parsed.tzinfo is not None:
                        a[key] = backend_value
            if row.get("backendEvents"):
                a["backendEvents"] = row["backendEvents"]
            if row.get("challengeType"):
                a["challengeType"] = row["challengeType"]
        elapsed = sum((datetime.fromisoformat(x["endedAt"]) - datetime.fromisoformat(x["startedAt"])).total_seconds()
                      for x in rec["attempts"] if x["endedAt"])
        rec.update(status=status, code=code, bytes=size, file=final_file, evidenceUrl=url,
                   title=(rec["title"] or row.get("title") or "")[:160], url=url,
                   seconds=round(elapsed, 1), err=(row.get("err") or "")[:200], candidates=[])
        rec["class"] = fm.classify(code) if code else ""
        if a["engine"] == "school" and fm._norm(code) in fm.PAPERSEARCH_TIMEOUT_CODES:
            rec["humanAction"] = "PaperSearch 页面等待超时，可在下载窗口调大「其他页面等待时间」后使用「接着下」重试。"
        if row.get("schoolRun"):
            a["schoolRun"] = row["schoolRun"]
        if rec["lane"]:
            self.lanes[str(rec["lane"])] = {"stage": "idle", "item": ""}
        self.events.append({"at": iso(), "text": "%s %s %s" % (rec["channel"], a["engine"], code or "ok")})

    def try_zotero(self, rec):
        if self.args.zotero and rec["status"] == "ok":
            result = zotero_save(rec["doi"], rec["file"], self.args.zotero_dry, self.args.zotero_collection)
            with self.lock:
                rec["zotero"] = result
                self.flush()

    def run_school(self, items):
        if not items:
            return
        active = [(rec, self.start_attempt(rec, "school", 0)) for rec in items]
        active = [(rec, attempt) for rec, attempt in active if attempt is not None]
        self.flush()
        if not active:
            return
        eligible = [rec for rec, _ in active]
        dest = tempfile.mkdtemp(prefix="school-", dir=self.tmpdir)
        try:
            results, code, error = ps.fetch_batch(eligible, dest, self.args.item_timeout * len(eligible))
        except (OSError, ValueError) as exc:
            results, code, error = {}, "fetch-error", str(exc)[:200]
        for rec, attempt in active:
            self.finish_attempt(rec, attempt, results.get(rec["doi"], {"code": code, "err": error}))
            self.flush()
            self.try_zotero(rec)

    def run_lane(self, lane, rec):
        with self.lock:
            attempt = self.start_attempt(rec, "lane", lane)
            self.flush()
        if attempt is None:
            return
        spec = Path(tempfile.mkdtemp(prefix="lane-", dir=self.tmpdir)) / "item.json"
        spec.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        cmd = [PY, "-X", "utf8", "-u", __file__, "--_lane-item", str(spec), str(lane), str(self.args.wait)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=self.args.item_timeout)
            lines = [x for x in proc.stdout.splitlines() if x.startswith("{")]
            row = json.loads(lines[-1]) if lines else {"code": "fetch-error", "err": proc.stderr.strip()[-200:]}
        except subprocess.TimeoutExpired:
            row = {"code": "timeout", "err": "item deadline %ss" % self.args.item_timeout}
        except (OSError, ValueError) as exc:
            row = {"code": "fetch-error", "err": str(exc)[:200]}
        with self.lock:
            self.finish_attempt(rec, attempt, row)
            self.flush()
        self.try_zotero(rec)

    def worker(self, port, tasks):
        while True:
            try:
                rec = tasks.get_nowait()
            except queue.Empty:
                return
            self.run_lane(port, rec)

    def fallback_for(self, rec):
        attempts = rec["attempts"]
        return (self.args.engine == "auto" and pick.ROUTES.get(rec["channel"]) == "school"
                and rec["route"] != "manual"
                and pick.STATUS.get(rec["channel"]) in ps.KEEP and len(attempts) == 1
                and attempts[0]["engine"] == "lane" and attempts[0]["status"] == "failed"
                and fm._norm(attempts[0]["code"]) in FALLBACK_CODES)

    def finish(self, code=None):
        if code == 2:
            for rec in self.items:
                if rec["status"] == "pending":
                    rec.update(status="failed", code="egress-not-campus",
                               **{"class": fm.classify("egress-not-campus")})
        self.finished = iso()
        self.flush()
        snap = self.snapshot()
        classes = fm.counts_by_class(i for i in snap["items"] if i["status"] == "failed")
        with (self.dir / "index.jsonl").open("a", encoding="utf-8") as f:
            summary = {k: snap[k] for k in ("runId", "startedAt", "finishedAt", "progress",
                                            "egress", "zotero", "engine_mix")}
            f.write(json.dumps({**summary, "classes": classes}, ensure_ascii=False) + "\n")
        print(json.dumps({"run": str(self.dir), "progress": snap["progress"], "zotero": snap["zotero"],
                          "classes": classes, "engine_mix": snap["engine_mix"]}, ensure_ascii=False, indent=1))
        return code if code is not None else int(any(i["status"] not in ("ok", "skipped") for i in self.items))


HUMAN_CHECK = re.compile(r"verify (?:that )?you are human|complete (?:the |a )?captcha|drag the slider|人机验证", re.I)
LOGIN = re.compile(r"^/(?:login|sign-?in|authenticate|Shibboleth|sso)(?:/|$)|/institutional-login", re.I)


def lane_state(page):
    return page.evaluate("""() => ({
      ready: document.readyState, title: document.title, body: (document.body?.innerText || '').slice(0, 6500),
      widget: [...document.querySelectorAll('iframe,input')].some(e =>
        /recaptcha|hcaptcha|captcha-response/.test((e.src || '') + ' ' + (e.name || '')) &&
        e.getBoundingClientRect().width > 15 && e.getBoundingClientRect().height > 15)
    })""")


def access_error(page, state, status=None):
    if state["widget"] or HUMAN_CHECK.search(state["title"] + " " + state["body"]):
        return "captcha"
    if LOGIN.search(urlsplit(page.url).path) or "idp.tju" in page.url:
        return "needs-login"
    if re.search(r"content unavailable within|not included in your subscription|institution does not subscribe",
                 state["body"], re.I):
        return "subscription-unavailable"
    if status in (401, 402):
        return "needs-login"
    return ""


def ready_article(page, wait):
    from pw_harvest import CF_RX, CHALLENGE

    last = {}
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            last = lane_state(page)
            code = access_error(page, last)
            if code:
                return code
            title = last["title"]
            if last["ready"] != "loading" and re.search(r"access denied|forbidden", title, re.I):
                return "browser-http-403"
            if (last["ready"] != "loading" and title and not title.startswith("Loading ")
                    and not CHALLENGE.search(title) and urlsplit(page.url).hostname != "doi.org"):
                return ""
        except Exception:
            pass  # a transient navigation context is not a publisher failure
        page.wait_for_timeout(600)
    title = last.get("title", "")
    if CF_RX.search(title):
        return "egress_blocked"
    return "captcha" if CHALLENGE.search(title) else "landing-blocked"


PUBLISHERS = {
    "SpringerLink": ("springer.com", "springernature.com"), "IOP": ("iop.org",),
    "Nature": ("nature.com", "springernature.com"), "ACS": ("acs.org",),
    "Emerald": ("emerald.com",), "CUP": ("cambridge.org",), "Science": ("science.org",),
    "ACM": ("acm.org",), "APS": ("journals.aps.org",), "ASCE": ("ascelibrary.org",),
    "AIAA": ("aiaa.org",), "ASME": ("asme.org",), "De Gruyter": ("degruyterbrill.com", "degruyter.com"),
    "AIP": ("aip.org",), "Wiley": ("wiley.com",), "Karger": ("karger.com",),
    "IEEE": ("ieee.org",), "ScienceDirect": ("sciencedirect.com", "sciencedirectassets.com"),
}


def matches_domain(url, hosts):
    p = urlsplit(url)
    h = p.hostname or ""
    return p.scheme == "https" and any(h == x or h.endswith("." + x) for x in hosts)


def pdf_target(page, item, hosts):
    from pw_harvest import candidates

    site, doi = item["channel"], item["doi"]
    links = candidates(page)
    if site == "IOP" and "/article/" in page.url:
        links.insert(0, page.url.split("?")[0].rstrip("/") + "/pdf")
    elif site == "SpringerLink":
        links.insert(0, "https://link.springer.com/content/pdf/" + doi + ".pdf")
    elif site == "IEEE":
        match = re.search(r"/document/(\d+)", urlsplit(page.url).path)
        if match:
            links.insert(0, "https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber="
                         + match[1] + "&ref=")
    elif site == "APS":
        p = urlsplit(page.url)
        if "/abstract/" in p.path:
            links.insert(0, "https://journals.aps.org" + p.path.replace("/abstract/", "/pdf/", 1))
    elif site == "Wiley":
        host = urlsplit(page.url).hostname
        if host and host.endswith(".wiley.com"):
            links.insert(0, "https://" + host + "/doi/pdfdirect/" + doi)
    elif site in {"ACS", "ACM", "ASCE", "AIAA", "Science", "Nature"}:
        forms = {
            "ACS": "https://pubs.acs.org/doi/pdf/",
            "ACM": "https://dl.acm.org/doi/pdf/",
            "ASCE": "https://ascelibrary.org/doi/pdf/",
            "AIAA": "https://arc.aiaa.org/doi/pdf/",
            "Science": "https://www.science.org/doi/pdf/",
        }
        direct = page.url.split("?")[0].rstrip("/") + ".pdf" if site == "Nature" else forms[site] + doi
        if site in {"AIAA", "Science"}:
            direct += "?download=true"
        links.append(direct)
    return next((u for u in links if matches_domain(u, hosts)
                 and not re.search(r"suppl|supporting|userguide|_reference\.pdf", u, re.I)
                 and (site != "Karger" or "article-pdf" in u)), "")


def science_pdf_page(page, new_pages):
    page.on("popup", new_pages.append)
    button = page.get_by_role("link", name=re.compile(r"view pdf|download pdf", re.I)).first
    if not button.count():
        button = page.get_by_role("button", name=re.compile(r"view pdf|download pdf", re.I)).first
    if not button.count():
        return None, "no-pdf-entry"
    button.click(timeout=8000)
    until = time.monotonic() + 28
    last, stable = "", 0
    while time.monotonic() < until:
        target = new_pages[-1] if new_pages else page
        url = target.url
        if "pdf.sciencedirectassets.com" == urlsplit(url).hostname:
            return target, ""
        if "/pdfft" in urlsplit(url).path:
            stable = stable + 1 if url == last else 0
            last = url
            if stable >= 24:
                return target, ""
        page.wait_for_timeout(400)
    return None, "viewer-only"


def lane_item(spec, port, wait):
    """One bounded article/PDF transaction using pw_harvest's link and byte primitives."""
    from playwright.sync_api import sync_playwright
    from pw_harvest import GRAB

    item = json.loads(spec.read_text(encoding="utf-8"))
    initial = item["inputUrl"] or "https://doi.org/" + item["doi"]
    row = {"status": "failed", "code": "fetch-error", "url": evidence_url(item)}
    if urlsplit(initial).scheme != "https":
        return {**row, "code": "no-url"}
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://127.0.0.1:%d" % port, timeout=10000)
        context = browser.contexts[0]
        page = context.new_page()
        launched = []
        try:
            response = page.goto(initial, wait_until="commit", timeout=30000)
            code = ready_article(page, wait)
            row["url"] = evidence_url(item, page.url)
            if code:
                return {**row, "code": code}
            state = lane_state(page)
            row["title"] = state["title"]
            code = access_error(page, state, response.status if response else None)
            if code:
                return {**row, "code": code}
            if response and response.status == 403:
                return {**row, "code": "browser-http-403"}
            site = item["channel"]
            hosts = PUBLISHERS.get(site) or (urlsplit(page.url).hostname or "",)
            if not matches_domain(page.url, hosts):
                return {**row, "code": "no-pdf-entry"}
            if site == "ScienceDirect":
                pdf_page, code = science_pdf_page(page, launched)
                if code:
                    return {**row, "code": code}
                pdf_page.wait_for_load_state("domcontentloaded", timeout=10000)
                target = pdf_page.url
                code = access_error(pdf_page, lane_state(pdf_page))
                if code:
                    return {**row, "code": code}
            else:
                pdf_page = page
                target = pdf_target(page, item, hosts)
            if not target or not matches_domain(target, hosts):
                return {**row, "code": "no-pdf-entry"}
            js = GRAB.replace(
                "if (!r.ok) return {ok: false, status: r.status, ct};",
                "if (!r.ok || ct.includes('html')) return {ok:false,status:r.status,ct,"
                "body:(await r.text()).slice(0,700),finalUrl:r.url};"
            ).replace("b64: btoa(s)", "b64: btoa(s), finalUrl:r.url")
            if site == "ScienceDirect":
                js = js.replace("fetch(url,", "fetch(location.href,")
            result = pdf_page.evaluate(js, target)
            if not result.get("ok"):
                row["code"] = ("captcha" if HUMAN_CHECK.search(result.get("body", ""))
                               else "needs-login" if result["status"] == 401 or LOGIN.search(urlsplit(result.get("finalUrl", "")).path)
                               else "browser-http-403" if result["status"] == 403 else "viewer-only")
                return row
            if not matches_domain(result.get("finalUrl", ""), hosts):
                return {**row, "code": "no-pdf-entry"}
            pdf_path = spec.parent / "body.pdf"
            pdf_path.write_bytes(base64.b64decode(result["b64"]))
            if pdf_size(pdf_path):
                row.update(status="ok", code="", file=str(pdf_path))
            else:
                row["code"] = "no-bytes"
        except Exception as exc:
            row["code"] = "timeout" if "timeout" in str(exc).lower() else "fetch-error"
            row["err"] = type(exc).__name__
        finally:
            for tab in launched:
                if not tab.is_closed():
                    tab.close()
            page.close()
    return row


def main():
    if len(sys.argv) == 5 and sys.argv[1] == "--_lane-item":
        row = lane_item(Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
        print(json.dumps(row, ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="infile", required=True, help="items JSON: [{channel, doi, url?}]")
    ap.add_argument("--out", required=True, help="run directory (run.json, index.jsonl and pdfs/)")
    ap.add_argument("--engine", choices=["auto", "lane", "lanes", "school"], default="auto")
    ap.add_argument("--force-route", action="append", default=[], help=argparse.SUPPRESS)
    ap.add_argument("--lanes", default="9326,9327,9328")
    ap.add_argument("--egress-port", type=int, default=8898)
    ap.add_argument("--wait", type=int, default=90, help="landing page wait in seconds")
    ap.add_argument("--item-timeout", type=int, default=240, help="hard deadline per item in seconds")
    ap.add_argument("--resume", action="store_true", help="reuse verified PDFs for the same input and run directory")
    ap.add_argument("--capsule", choices=["paper-search", "off"], default="paper-search")
    ap.add_argument("--zotero", action="store_true")
    ap.add_argument("--zotero-dry", action="store_true")
    ap.add_argument("--zotero-collection")
    args = ap.parse_args()
    validate_routes()
    args.engine = "lane" if args.engine == "lanes" else args.engine
    args.ports = list(dict.fromkeys(int(p.strip()) for p in args.lanes.split(",") if p.strip()))
    overrides = {}
    for raw in args.force_route:
        channel, _, route = raw.rpartition("=")
        if channel not in pick.CHANNELS or route not in ("lane", "school"):
            ap.error("--force-route must be a known CHANNEL=lane|school")
        overrides[channel] = route
    args.force_route = overrides
    inputs = load_items(args.infile)
    if not inputs:
        ap.error("no DOI candidates in input")
    try:
        run = Run(args, inputs)
    except ValueError as exc:
        ap.error(str(exc))
    pending = [i for i in run.items if i["status"] == "pending"]
    first_school, lane_tasks, fallback = [], [], []
    for rec in pending:
        if run.fallback_for(rec):
            fallback.append(rec)
        elif rec["route"] == "school":
            first_school.append(rec)
        else:
            lane_tasks.append(rec)
    if lane_tasks and not args.ports:
        ap.error("at least one lane is required for lane/manual candidates")

    if pending:
        eg = egress_check(args.egress_port)
        run.egress["proxy"] = eg
        run.egress["lanes"] = (lane_check(args.ports) if eg["ok"] and lane_tasks
                               else {"ok": not lane_tasks, "skipped": True})
        school_ok = not (first_school or fallback) or run.school_gate()
        if not (eg["ok"] and run.egress["lanes"]["ok"] and school_ok):
            print("EGRESS-NOT-CAMPUS", file=sys.stderr)
            return run.finish(2)
        run.events.append({"at": iso(), "text": "gate ok %s %s" % (eg["ip"], eg["org"])})
    run.flush()
    run.start_capsule()
    run.run_school(first_school)

    tasks = queue.Queue()
    for rec in lane_tasks:
        tasks.put(rec)
    threads = [threading.Thread(target=run.worker, args=(port, tasks)) for port in args.ports if lane_tasks]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    fallback.extend(rec for rec in lane_tasks if run.fallback_for(rec))
    if fallback:
        if "school" not in run.egress:
            run.egress["proxy"] = egress_check(args.egress_port)
            if not run.school_gate():
                print("EGRESS-NOT-CAMPUS", file=sys.stderr)
                return run.finish(2)
        run.run_school(fallback)
    return run.finish()


if __name__ == "__main__":
    sys.exit(main())

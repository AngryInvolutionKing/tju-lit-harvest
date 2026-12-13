"""Full-auto harvest probe (Playwright over the managed Edge CDP ports).

Goal: find the automation ceiling per publisher. For each channel it does:
  1. open the landing page, wait out challenge/interstitials
  2. collect PDF candidates (citation_pdf_url, anchors, iframe src)
  3. for each candidate: navigate, then same-origin fetch(location.href) -> bytes
  4. fallback: click the site's PDF control and accept a download / popup
  5. validate %PDF- and save

usage:
  python pw_harvest.py --port 9327 --in channels.json --outdir dir [--only A,B]
"""
import argparse
import base64
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

CHALLENGE = re.compile(
    r"just a moment|security verification|access denied|attention required|"
    r"checking your browser|verify you are human|captcha|client challenge|人机验证|请稍候",
    re.I,
)
# Cloudflare 拦截页：换车道或走学校后端，别在同一车道死等（2026-12-13）
CF_RX = re.compile(
    r"just a moment|security verification|verify you are human|"
    r"checking your browser|attention required|cloudflare",
    re.I,
)
PDF_RX = r"(\/pdf\/|\.pdf(\?|$)|pdfft|article-pdf|pdfdirect|stampPDF|viewmedia|showPdf)"

GRAB = """async (url) => {
  const r = await fetch(url, {credentials: 'include', redirect: 'follow'});
  const ct = (r.headers.get('content-type') || '').toLowerCase();
  if (!r.ok) return {ok: false, status: r.status, ct};
  const b = await r.arrayBuffer();
  const u8 = new Uint8Array(b);
  if (u8.length < 5) return {ok: false, status: r.status, ct, bytes: u8.length};
  let head = '';
  for (let i = 0; i < 5; i++) head += String.fromCharCode(u8[i]);
  if (head !== '%PDF-') return {ok: false, status: r.status, ct, bytes: u8.length, head};
  const chunk = 0x8000;
  let s = '';
  for (let i = 0; i < u8.length; i += chunk) s += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
  return {ok: true, status: r.status, ct, bytes: u8.length, b64: btoa(s)};
}"""


def wait_ready(page, timeout_s=90):
    deadline = time.time() + timeout_s
    title = ""
    while time.time() < deadline:
        try:
            title = page.title() or ""
            url = page.url or ""
            ready = page.evaluate("document.readyState")
        except Exception:
            # Right after goto(wait_until="commit") the old execution context is being
            # destroyed; that is transient, not a blocked landing page. Keep waiting.
            page.wait_for_timeout(700)
            continue
        if "doi.org/" not in url and ready != "loading" and not CHALLENGE.search(title):
            if title.strip().startswith("Loading "):
                pass
            else:
                try:
                    body_len = page.evaluate("(document.body && document.body.innerText || '').length")
                except Exception:
                    body_len = 0
                if title.strip() or body_len > 200:
                    return True, title
        page.wait_for_timeout(700)
    return False, title


def candidates(page):
    out = []
    try:
        out += page.eval_on_selector_all(
            'meta[name="citation_pdf_url"], link[type="application/pdf"]',
            "els => els.map(e => e.content || e.href).filter(Boolean)")
    except Exception:
        pass
    try:
        out += page.eval_on_selector_all(
            "a[href]",
            "els => els.map(e => e.href).filter(h => new RegExp(%r,'i').test(h))" % PDF_RX)
    except Exception:
        pass
    try:
        out += page.eval_on_selector_all(
            "iframe[src]", "els => els.map(e => e.src).filter(s => new RegExp(%r,'i').test(s))" % PDF_RX)
    except Exception:
        pass
    seen, uniq = set(), []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    # Taylor & Francis: /doi/epdf/<DOI> is a viewer; the PDF itself is /doi/pdf/<DOI>?needAccess=true&download=true
    if "tandfonline" in (page.url or ""):
        m = re.search(r"/doi/(?:full|abs|epdf|pdf)/([^?#]+)", page.url or "")
        if m:
            pdf_url = "https://www.tandfonline.com/doi/pdf/%s?needAccess=true&download=true" % m.group(1)
            if pdf_url not in seen:
                uniq.append(pdf_url)
    return uniq[:6]


def grab(page, url, referer):
    try:
        page.goto(url, wait_until="commit", timeout=60000, referer=referer)
    except PWTimeout:
        pass
    except Exception:
        pass
    for _ in range(3):
        try:
            res = page.evaluate(GRAB, url)
        except Exception:
            res = None
        if res and res.get("ok"):
            return base64.b64decode(res["b64"]), None
        if res and res.get("status") in (401, 402, 403, 404):
            return None, "http-%d" % res["status"]
        page.wait_for_timeout(1500)
        try:
            if page.url != url:
                res = page.evaluate(GRAB, page.url)
                if res and res.get("ok"):
                    return base64.b64decode(res["b64"]), None
        except Exception:
            pass
    return None, (res or {}).get("head", "no-bytes")


def click_pdf(page, landing):
    try:
        box = page.eval_on_selector_all(
            'a,button,[role="button"]',
            """els => els.map(e => ({t:(e.innerText||'').trim(), r:e.getBoundingClientRect()}))
                 .filter(o => /pdf|下载|download/i.test(o.t) && o.r.width>4 && o.r.height>4)
                 .map(o => ({t:o.t.slice(0,40), x:o.r.x+o.r.width/2, y:o.r.y+o.r.height/2}))""")
    except Exception:
        return None, "no-controls"
    if not box:
        return None, "no-controls"
    for item in box[:3]:
        try:
            with page.expect_download(timeout=25000) as dl:
                page.mouse.click(item["x"], item["y"])
            d = dl.value
            path = d.path()
            with open(path, "rb") as fh:
                data = fh.read()
            if data[:5] == b"%PDF-":
                return data, None
        except Exception:
            pass
        page.wait_for_timeout(1200)
    return None, "no-download"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--in", dest="infile", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--wait", type=int, default=90, help="seconds to wait for the landing page")
    ap.add_argument("--retries", type=int, default=1,
                    help="landing-page retries when blocked but the page is not a challenge")
    ap.add_argument("--resume", action="store_true",
                    help="skip sites already recorded ok in <outdir>/done.json")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    chans = json.load(open(args.infile, encoding="utf-8"))
    if isinstance(chans, dict):
        chans = [chans]
    only = [s.strip() for s in args.only.split(",") if s.strip()]
    if only:
        chans = [c for c in chans if c.get("name") in only]

    done_path = os.path.join(args.outdir, "done.json")
    done = {}
    if args.resume and os.path.exists(done_path):
        try:
            done = json.load(open(done_path, encoding="utf-8"))
        except Exception:
            done = {}
        print("RESUME loaded %d completed sites" % len(done), flush=True)

    rows = []
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://127.0.0.1:%d" % args.port)
        ctx = browser.contexts[0]
        ctx.set_default_timeout(45000)
        for ch in chans:
            page = ctx.new_page()
            name, landing = (ch.get("name") or ch.get("site") or ch.get("channel")
                             or ch.get("doi") or ch.get("url")), ch.get("url")
            row = {"site": name, "port": args.port, "landing": landing}
            t0 = time.time()
            prev = done.get(name) if isinstance(done, dict) else None
            if prev and prev.get("file") and os.path.exists(prev.get("file")):
                row.update(status="skipped", bytes=prev.get("bytes", 0), file=prev.get("file"))
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                page.close()
                continue
            if not landing:
                row["status"] = "no-url"
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                page.close()
                continue
            data = None
            try:
                try:
                    page.goto(landing, wait_until="commit", timeout=60000)
                except Exception:
                    pass
                ok, title = wait_ready(page, args.wait)
                tries = 0
                while not ok and tries < args.retries and not CHALLENGE.search(title or ""):
                    tries += 1
                    try:
                        page.goto(landing, wait_until="commit", timeout=60000)
                    except Exception:
                        pass
                    ok, title = wait_ready(page, args.wait)
                row["title"] = (title or "")[:70]
                if not ok:
                    if CF_RX.search(title or ""):
                        row["status"] = "egress_blocked"
                        row["hint"] = "Cloudflare 5 秒盾：换 9327/9328 车道，或走 PaperSearch 学校后端"
                    elif CHALLENGE.search(title or ""):
                        row["status"] = "captcha"
                    else:
                        row["status"] = "landing-blocked"
                else:
                    cands = candidates(page)
                    row["candidates"] = [c[:110] for c in cands[:3]]
                    for url in cands:
                        data, err = grab(page, url, landing)
                        if data:
                            break
                        row.setdefault("tries", []).append({"u": url[:90], "e": err})
                    if not data:
                        data, err = click_pdf(page, landing)
                        if not data:
                            row.setdefault("tries", []).append({"click": err})
                if data:
                    path = os.path.join(args.outdir, name.replace("/", "_") + ".pdf")
                    with open(path, "wb") as fh:
                        fh.write(data)
                    row.update(status="ok", bytes=len(data), file=path)
                    if isinstance(done, dict):
                        done[name] = {"bytes": len(data), "file": path}
                        try:
                            tmp = done_path + ".tmp"
                            json.dump(done, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                            os.replace(tmp, done_path)
                        except Exception:
                            pass
                else:
                    body = ""
                    try:
                        body = page.evaluate("() => document.body.innerText.slice(0, 4000)")
                    except Exception:
                        pass
                    if re.search(r"not available within|Content unavailable", body or "", re.I):
                        row["status"] = "subscription-unavailable"
                    else:
                        row.setdefault("status", "no-bytes")
            except Exception as error:
                row["status"] = "error"
                row["err"] = str(error)[:150]
                try:
                    page.close()
                except Exception:
                    pass
            row["ms"] = int((time.time() - t0) * 1000)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            try:
                page.close()
            except Exception:
                pass
        browser.close()

    out = os.path.join(args.outdir, "pw-%d-%s.json" % (args.port, time.strftime("%H%M%S")))
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for r in rows if r.get("status") == "ok")
    skipped = sum(1 for r in rows if r.get("status") == "skipped")
    print("DONE port=%d ok=%d/%d skipped=%d" % (args.port, ok, len(rows), skipped))


if __name__ == "__main__":
    sys.exit(main())




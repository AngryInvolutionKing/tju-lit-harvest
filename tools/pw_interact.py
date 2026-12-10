"""Phase 3: sites that need an interaction (accept terms / click download / wait out WAF).

usage: python pw_interact.py --port 9326 --outdir <dir>
"""
import base64
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pw_harvest import GRAB, CHALLENGE

ACCEPT = re.compile(r"accept|continue|agree|proceed|接受|同意|继续", re.I)
PDF_HREF = re.compile(r"(\/pdf\/|\.pdf(\?|$)|pdfft|article-pdf|pdfdirect|stampPDF)", re.I)


def grab(page, url, referer=None):
    try:
        page.goto(url, wait_until="commit", timeout=60000, referer=referer)
    except Exception:
        pass
    for _ in range(3):
        try:
            res = page.evaluate(GRAB, url)
        except Exception:
            res = None
        if res and res.get("ok"):
            return base64.b64decode(res["b64"]), None
        if res and res.get("status") in (401, 403, 404):
            return None, "http-%d" % res["status"]
        page.wait_for_timeout(1200)
        try:
            if page.url and page.url != url:
                res = page.evaluate(GRAB, page.url)
                if res and res.get("ok"):
                    return base64.b64decode(res["b64"]), None
        except Exception:
            pass
    return None, (res or {}).get("head", "no-bytes")


def click_by_text(page, rx, limit=3):
    try:
        box = page.eval_on_selector_all(
            'a,button,[role="button"]',
            """els => els.map(e => ({t:(e.innerText||e.value||'').trim(), r:e.getBoundingClientRect(), h:e.href||''}))
                 .filter(o => o.r.width>4 && o.r.height>4)
                 .map(o => ({t:o.t.slice(0,40), h:o.h, x:o.r.x+o.r.width/2, y:o.r.y+o.r.height/2}))""")
    except Exception:
        return []
    pat = re.compile(rx, re.I)
    hits = [o for o in box if pat.search(o["t"])]
    clicked = []
    for o in hits[:limit]:
        try:
            page.mouse.click(o["x"], o["y"])
            clicked.append(o["t"])
            page.wait_for_timeout(2500)
        except Exception:
            pass
    return clicked


def save(outdir, name, data):
    path = os.path.join(outdir, name.replace("/", "_") + ".pdf")
    open(path, "wb").write(data)
    return path


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9326)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    rows = []

    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp("http://127.0.0.1:%d" % a.port)
        ctx = b.contexts[0]
        ctx.set_default_timeout(45000)

        jobs = [
            ("JSTOR", "https://www.jstor.org/stable/27031294", "https://www.jstor.org/stable/pdf/27031294.pdf"),
            ("Taylor & Francis", "https://www.tandfonline.com/doi/full/10.1080/08956308.2021.1868827", None),
            ("OUP", "https://academic.oup.com/neuro-oncology/article/21/Supplement_6/vi58/5619708", None),
        ]

        for name, landing, direct_pdf in jobs:
            t0 = time.time()
            row = {"site": name}
            page = ctx.new_page()
            try:
                try:
                    page.goto(landing, wait_until="commit", timeout=60000)
                except Exception:
                    pass
                # wait out Cloudflare up to 90 s
                deadline = time.time() + 90
                while time.time() < deadline:
                    page.wait_for_timeout(2500)
                    t = (page.title() or "")
                    if t and not CHALLENGE.search(t):
                        break
                row["title"] = (page.title() or "")[:70]
                if CHALLENGE.search(row["title"]):
                    row["status"] = "captcha"
                else:
                    clicked = click_by_text(page, r"accept|continue|agree|proceed|接受|同意")
                    row["clicked"] = clicked[:2]

                    data, err = None, None
                    if direct_pdf:
                        data, err = grab(page, direct_pdf, landing)
                    if not data:
                        anchors = []
                        try:
                            anchors = page.eval_on_selector_all(
                                "a[href]", "els => els.map(e => e.href).filter(h => /(\\/pdf\\/|\\.pdf(\\?|$)|pdfft|article-pdf|pdfdirect|stampPDF)/i.test(h))")
                        except Exception:
                            pass
                        row["anchors"] = [x[:90] for x in anchors[:3]]
                        for url in anchors[:3]:
                            data, err = grab(page, url, landing)
                            if data:
                                break
                    if not data:
                        try:
                            with page.expect_download(timeout=30000) as dl:
                                click_by_text(page, r"pdf|download|下载", 1)
                            d = dl.value
                            data = open(d.path(), "rb").read()
                        except Exception as e:
                            row["dl_err"] = str(e)[:80]
                    if data and data[:5] == b"%PDF-":
                        row.update(status="ok", bytes=len(data), file=save(a.outdir, name, data))
                    else:
                        row["status"] = "no-bytes"
                        row["err"] = err
            except Exception as e:
                row["status"] = "error"
                row["err"] = str(e)[:140]
            finally:
                try:
                    page.close()
                except Exception:
                    pass
            row["ms"] = int((time.time() - t0) * 1000)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        b.close()

    out = os.path.join(a.outdir, "pw3-%s.json" % time.strftime("%H%M%S"))
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("DONE ok=%d/%d" % (sum(1 for r in rows if r.get("status") == "ok"), len(rows)))


if __name__ == "__main__":
    main()

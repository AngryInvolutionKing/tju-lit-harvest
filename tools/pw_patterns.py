"""Phase 2: explicit per-site PDF paths for channels the generic probe missed.

Each site gets a landing URL (warm-up) plus one or more explicit PDF URL
templates. The browser fetches the PDF URL from the page context (same-origin
fetch), which keeps cookies/referer and avoids CORS.

usage: python pw_patterns.py --port 9327 --batch a --outdir <dir>
"""
import argparse
import base64
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pw_harvest import GRAB, CHALLENGE  # reuse the page-side fetch + challenge regex

OUT = {}

BATCH_A = [
    ("Science", "10.1126/science.adi3423", "https://www.science.org/doi/10.1126/science.adi3423",
     ["https://www.science.org/doi/pdf/{doi}?download=true"]),
    ("IEEE", "10.1109/toh.2023.3269086", "https://ieeexplore.ieee.org/document/10109195",
     ["https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=10109195&ref="]),
    ("JSTOR", "10.2307/27031294", "https://www.jstor.org/stable/27031294",
     ["https://www.jstor.org/stable/pdf/27031294.pdf"]),
    ("OUP", "10.1093/neuonc/noz175.233", "https://academic.oup.com/neuro-oncology/article/21/Supplement_6/vi58/5619708",
     []),
    ("Taylor & Francis", "10.1080/08956308.2021.1868827", "https://www.tandfonline.com/doi/full/10.1080/08956308.2021.1868827",
     ["https://www.tandfonline.com/doi/pdf/{doi}?needAccess=true&download=true"]),
]

BATCH_B = [
    ("AIP", "10.1063/1.5088448", "https://pubs.aip.org/aip/jcp/article/150/5/054701/1071482", []),
    ("Thieme", "10.1055/a-2646-6249", "https://www.thieme-connect.de/products/ejournals/abstract/10.1055/a-2646-6249", []),
    ("Wolters Kluwer", "10.1097/prs.0000000000009424", "https://journals.lww.com/plasreconsurg/abstract/10.1097/prs.0000000000009424", []),
    ("SPIE", "10.1117/1.nph.10.1.015002", "https://www.spiedigitallibrary.org/journals/neurophotonics/volume-10/issue-01/015002/Deep-learning-based-approach-for-monitoring-cerebral-oxygenation/10.1117/1.NPh.10.1.015002.full", ["https://www.spiedigitallibrary.org/doi/pdf/{doi}"]),
    ("SAGE", "10.1177/0144598720922309", "https://journals.sagepub.com/doi/10.1177/0144598720922309",
     ["https://journals.sagepub.com/doi/pdf/{doi}"]),
    ("Wiley", "10.1002/ijop.13191", "https://onlinelibrary.wiley.com/doi/10.1002/ijop.13191",
     ["https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}", "https://onlinelibrary.wiley.com/doi/pdf/{doi}?download=true"]),
    ("Karger", "10.1159/000543005", "https://karger.com/cop/article/16/1/48/917951", []),  # /doi/pdf/ 404；用文内 article-pdf 链接
    ("RSC", "10.1039/d5qo01181g", "https://pubs.rsc.org/en/content/articlelanding/2025/qo/d5qo01181g", []),
]


def links(page):
    try:
        return page.eval_on_selector_all(
            'meta[name="citation_pdf_url"], a[href], iframe[src]',
            """els => els.map(e => e.content || e.href || e.src || '')
                 .filter(u => /(\\/pdf\\/|\\.pdf(\\?|$)|pdfft|article-pdf|pdfdirect|stampPDF|viewmedia|showPdf)/i.test(u))""")
    except Exception:
        return []


def grab(page, url, referer):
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
        if res and res.get("status") in (401, 402, 403, 404):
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


def run(sites, port, outdir):
    os.makedirs(outdir, exist_ok=True)
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://127.0.0.1:%d" % port)
        ctx = browser.contexts[0]
        ctx.set_default_timeout(45000)
        for name, doi, landing, patterns in sites:
            t0 = time.time()
            row = {"site": name, "port": port}
            page = ctx.new_page()
            try:
                try:
                    page.goto(landing, wait_until="commit", timeout=60000)
                except Exception:
                    pass
                page.wait_for_timeout(7000)
                row["title"] = (page.title() or "")[:70]
                if CHALLENGE.search(row["title"]):
                    row["status"] = "captcha"
                else:
                    cands = [u.format(doi=doi) for u in patterns] + links(page)
                    seen, uniq = set(), []
                    for u in cands:
                        if u and u not in seen:
                            seen.add(u)
                            uniq.append(u)
                    row["candidates"] = [u[:110] for u in uniq[:4]]
                    data = None
                    for url in uniq[:4]:
                        data, err = grab(page, url, landing)
                        if data:
                            break
                        row.setdefault("tries", []).append({"u": url[:90], "e": err})
                    if data:
                        path = os.path.join(outdir, name.replace("/", "_") + ".pdf")
                        open(path, "wb").write(data)
                        row.update(status="ok", bytes=len(data), file=path)
                    else:
                        row["status"] = "no-bytes"
            except Exception as e:
                row["status"] = "error"
                row["err"] = str(e)[:150]
            finally:
                try:
                    page.close()
                except Exception:
                    pass
            row["ms"] = int((time.time() - t0) * 1000)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        browser.close()
    out = os.path.join(outdir, "pw2-%d-%s.json" % (port, time.strftime("%H%M%S")))
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("DONE ok=%d/%d" % (sum(1 for r in rows if r.get("status") == "ok"), len(rows)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--batch", choices=["a", "b"], required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    run(BATCH_A if a.batch == "a" else BATCH_B, a.port, a.outdir)

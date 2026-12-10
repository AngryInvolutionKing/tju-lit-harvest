"""Targeted retries: Karger via its article-pdf path, RSC with download variants."""
import base64
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pw_harvest import GRAB, wait_ready

OUT = r"C:\Users\zhang\Documents\dsh-workspace\tmp\pdftest\limit-20261211\run2\batchD"
os.makedirs(OUT, exist_ok=True)

JOBS = [
    ("Karger", "https://karger.com/cop/article/16/1/48/917951/Bilateral-Serous-Retinal-Detachment-as-an-Initial",
     ["https://karger.com/cop/article-pdf/16/1/48/4313157/000543005.pdf"]),
    ("RSC", "https://pubs.rsc.org/qo/article/13/1/244-250/905604",
     ["https://pubs.rsc.org/qo/article-pdf/13/1/244/10567757/d5qo01181g.pdf?download=true",
      "https://pubs.rsc.org/en/content/articlepdf/2025/qo/d5qo01181g"]),
]

with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9327")
    ctx = b.contexts[0]
    ctx.set_default_timeout(40000)
    for name, landing, urls in JOBS:
        t0 = time.time()
        row = {"site": name}
        page = ctx.new_page()
        try:
            try:
                page.goto(landing, wait_until="commit", timeout=45000)
            except Exception:
                pass
            wait_ready(page, 40)
            row["title"] = (page.title() or "")[:60]
            data = None
            for u in urls:
                try:
                    page.goto(u, wait_until="commit", timeout=45000)
                except Exception:
                    pass
                page.wait_for_timeout(1500)
                try:
                    res = page.evaluate(GRAB, u)
                except Exception:
                    res = None
                if res and res.get("ok"):
                    data = base64.b64decode(res["b64"])
                    row["via"] = u
                    break
                row.setdefault("tries", []).append({"u": u[:80], "e": (res or {}).get("head") or (res or {}).get("error") or "no-bytes"})
            if data and data[:5] == b"%PDF-":
                path = os.path.join(OUT, name.replace(" ", "_") + ".pdf")
                open(path, "wb").write(data)
                row.update(status="ok", bytes=len(data), file=path)
            else:
                row["status"] = "no-bytes"
        except Exception as e:
            row["status"] = "error"
            row["err"] = str(e)[:140]
        finally:
            try:
                page.close()
            except Exception:
                pass
        row["ms"] = int((time.time() - t0) * 1000)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    b.close()

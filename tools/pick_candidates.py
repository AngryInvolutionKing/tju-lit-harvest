#!/usr/bin/env python3
"""Pick paywalled research-article candidates per publisher channel.

Why this exists: "got a PDF" is not "got the paper".  Earlier rounds wasted
attempts on corrections, replies, CONTRIBUTORS lists, news items and
introduction pages.  This script filters those out before a single browser
request is made.

Pipeline per channel
  1. Crossref: rows=60, filter=type:journal-article, sort=published desc
  2. drop titles matching the non-research blacklist
  3. prefer entries whose page span is >= 4 pages
  4. keep only paywalled works (OpenAlex open_access.is_oa == false)
  5. drop DOIs already tried (optional --tried file with one DOI per line)
  6. keep up to --per-channel candidates

usage
  python tools/pick_candidates.py --out tmp/candidates.json
  python tools/pick_candidates.py --names ACS,Karger --per-channel 1 --out tmp/c.json
  python tools/pick_candidates.py --route school --per-channel 1 --out tmp/school.json

route (2026-12-13)
  each channel is tagged with the engine that actually works for it:
  "school" = PaperSearch 学校后端（Cloudflare 5 秒盾 / 订阅判定），
  "lane"   = Edge 车道直取（pw_harvest.py），
  "manual" = 未证或未通，留给人工。
  `--route` filters by that tag; the output items carry `route` and `status`.

notes
  - honours HTTPS_PROXY if set (use http://127.0.0.1:10808 outside campus)
  - polite pool: adds mailto to Crossref and a real UA to both services
  - exits 3 when every channel came back empty
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "tju-lit-harvest-candidates/1.0 (mailto:candidates@tju-lit-harvest.local)"
MAILTO = "candidates@tju-lit-harvest.local"

# publisher channel -> (crossref prefix list, optional ISSN list)
CHANNELS = {
    "SpringerLink": (["10.1007"], []),
    "IOP": (["10.1088"], ["1742-6596", "1742-6588"]),
    "Nature": (["10.1038"], []),
    "ACS": (["10.1021"], ["1944-8244"]),
    "Emerald": (["10.1108"], []),
    "CUP": (["10.1017"], []),
    "Science": (["10.1126"], []),
    "ACM": (["10.1145"], []),
    "APS": (["10.1103"], []),
    "ASCE": (["10.1061"], []),
    "AIAA": (["10.2514"], []),
    "ASME": (["10.1115"], []),
    "De Gruyter": (["10.1515"], []),
    "AIP": (["10.1063"], []),
    "Wiley": (["10.1002"], []),
    "Karger": (["10.1159"], []),
    "IEEE": (["10.1109"], []),
    "ScienceDirect": (["10.1016"], []),
    "Annual Reviews": (["10.1146"], ["2573-5144"]),
    "Neurology": (["10.1212"], ["0028-3878"]),
    "LWW": (["10.1097"], []),
    "T&F": (["10.1080"], []),
    # PaperSearch 28 渠道测试里多出来的 11 家（2026-12-13 补入）
    "Oxford": (["10.1093"], []),
    "Thieme": (["10.1055"], []),
    "Optica": (["10.1364"], []),
    "World Scientific": (["10.1142"], []),
    "RSC": (["10.1039"], []),
    "AMS": (["10.1090"], []),
    "AHA": (["10.1161"], []),
    "JAMA": (["10.1001"], []),
    "BMJ": (["10.1136"], []),
    "SAGE": (["10.1177"], []),
    "NEJM": (["10.1056"], []),
}

# preferred engine per channel; see docs/CHANNELS.md「2026-12-13 定稿」
ROUTES = {
    # PaperSearch 学校后端：Cloudflare 5 秒盾 + 机构订阅判定
    "ACS": "school", "Science": "school", "ASCE": "school", "AIAA": "school",
    "AIP": "school", "APS": "school", "Wiley": "school", "ASME": "school",
    "Nature": "school", "Oxford": "school", "Thieme": "school", "Optica": "school",
    "World Scientific": "school", "RSC": "school", "AMS": "school",
    "LWW": "school", "Neurology": "school", "Annual Reviews": "school",
    # Edge 车道直取
    "SpringerLink": "lane", "IOP": "lane", "IEEE": "lane", "ACM": "lane",
    "Karger": "lane", "ScienceDirect": "lane", "Emerald": "lane", "T&F": "lane",
    # 未证 / 未通，留给人工
    "CUP": "manual", "De Gruyter": "manual", "JAMA": "manual", "BMJ": "manual",
    "AHA": "manual", "SAGE": "manual", "NEJM": "manual",
}

# verified = 已取到订阅独占全文；partial = 取法可用但样本显示本校未订；
# unproven = 只有 OA 样本；unavailable = 学校未订或站点不可用。
STATUS = {
    "ACS": "verified", "Science": "verified", "ASCE": "verified", "AIAA": "verified",
    "AIP": "verified", "APS": "verified", "Wiley": "verified", "ASME": "verified",
    "Nature": "verified", "Oxford": "verified", "Thieme": "verified", "Optica": "verified",
    "World Scientific": "verified", "RSC": "verified", "AMS": "verified",
    "LWW": "verified", "Neurology": "verified", "Annual Reviews": "verified",
    "SpringerLink": "verified", "IOP": "verified", "IEEE": "verified", "ACM": "verified",
    "Karger": "verified", "ScienceDirect": "verified", "Emerald": "verified",
    "T&F": "partial",
    "CUP": "unproven", "De Gruyter": "unproven", "JAMA": "unproven",
    "BMJ": "unproven", "AHA": "unproven",
    "SAGE": "unavailable", "NEJM": "unavailable",
}

BAD_TITLE = re.compile(
    r"\b(correction|corrigendum|erratum|retraction|retracted|reply|comment|"
    r"contributors|in this issue|front matter|book review|news|editorial|"
    r"introduction to the special|guest editorial|index)\b",
    re.I,
)


def http_json(url: str, timeout: int = 25, attempts: int = 3) -> dict:
    last = None
    for i in range(attempts):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 502, 503, 504):
                time.sleep(2.0 * (i + 1))
                continue
            if e.code == 404:
                return {}
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last if last else RuntimeError("no response")


def page_span(page: str) -> int:
    """'171-183' -> 13, 'e12345' -> 0 (unknown)."""
    if not page:
        return 0
    m = re.search(r"(\d+)\s*[-–]\s*(\d+)", page)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return max(0, b - a + 1)
    return 0


def crossref_query(prefix: str | None, issn: str | None, rows: int = 60) -> list[dict]:
    select = "DOI,title,page,container-title,issued"
    if issn:
        base = f"https://api.crossref.org/journals/{issn}/works"
    else:
        base = f"https://api.crossref.org/prefixes/{prefix}/works"
    q = urllib.parse.urlencode(
        {
            "rows": rows,
            "filter": "type:journal-article",
            "sort": "published",
            "order": "desc",
            "select": select,
            "mailto": MAILTO,
        }
    )
    data = http_json(f"{base}?{q}")
    return data.get("message", {}).get("items", []) or []


def is_oa(doi: str) -> bool | None:
    try:
        data = http_json("https://api.openalex.org/works/doi:" + urllib.parse.quote(doi), attempts=2)
    except Exception:
        return None
    if not data:
        return None
    return bool((data.get("open_access") or {}).get("is_oa"))


def pick(channel: str, prefixes: list[str], issns: list[str], per_channel: int, tried: set[str]) -> list[dict]:
    items: list[dict] = []
    sources = [(p, None) for p in prefixes] + [(None, i) for i in issns]
    for prefix, issn in sources:
        try:
            items.extend(crossref_query(prefix, issn))
        except Exception as e:  # keep going with the next endpoint
            print(f"  ! {channel}: crossref failed ({type(e).__name__}: {e})", file=sys.stderr)
        if len(items) >= 60:
            break

    picked: list[dict] = []
    seen: set[str] = set()
    for it in items:
        doi = (it.get("DOI") or "").strip()
        if not doi or doi.lower() in seen:
            continue
        seen.add(doi.lower())
        if doi.lower() in tried:
            continue
        title = ((it.get("title") or [""])[0] or "").strip()
        if not title or BAD_TITLE.search(title):
            continue
        span = page_span(it.get("page") or "")
        if span and span < 4:
            continue
        oa = is_oa(doi)
        if oa is not False:  # None (unknown) is kept but flagged
            continue
        picked.append(
            {
                "channel": channel,
                "doi": doi,
                "title": title,
                "journal": ((it.get("container-title") or [""])[0] or "").strip(),
                "pages": it.get("page") or "",
                "year": ((it.get("issued", {}).get("date-parts") or [[None]])[0] or [None])[0],
                "is_oa": oa,
                "route": ROUTES.get(channel, "manual"),
                "status": STATUS.get(channel, "unproven"),
            }
        )
        if len(picked) >= per_channel:
            break
    return picked


def main() -> int:
    ap = argparse.ArgumentParser(description="Pick paywalled research-article candidates per channel")
    ap.add_argument("--names", default="", help="comma separated subset of channels (default: all)")
    ap.add_argument("--route", default="", choices=["", "school", "lane", "manual"],
                    help="only channels whose preferred engine is this route (default: all)")
    ap.add_argument("--per-channel", type=int, default=2)
    ap.add_argument("--tried", default="", help="file with one previously tried DOI per line")
    ap.add_argument("--out", default="tmp/candidates.json")
    args = ap.parse_args()

    names = [n.strip() for n in args.names.split(",") if n.strip()] or list(CHANNELS)
    if args.route:
        names = [n for n in names if ROUTES.get(n, "manual") == args.route]
    tried: set[str] = set()
    if args.tried and os.path.exists(args.tried):
        with open(args.tried, encoding="utf-8") as f:
            tried = {line.strip().lower() for line in f if line.strip()}

    out: list[dict] = []
    for name in names:
        if name not in CHANNELS:
            print(f"  ? unknown channel {name}", file=sys.stderr)
            continue
        prefixes, issns = CHANNELS[name]
        got = pick(name, prefixes, issns, args.per_channel, tried)
        print(f"  {name}: {len(got)} candidate(s)")
        out.extend(got)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {args.out}: {len(out)} candidate(s) from {len(names)} channel(s)")
    return 0 if out else 3


if __name__ == "__main__":
    sys.exit(main())

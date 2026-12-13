"""School-backend fetch: candidates (or DOIs) -> PaperSearch download_batch -> run.json.

This is the second engine of the work chain.  The Edge lanes (`pw_harvest.py`)
cannot pass Cloudflare's 5-second shield, and the publisher subscription check
is done by PaperSearch's school backend (Patchright + CARSI session).  This
script feeds that backend from the same candidate file `pick_candidates.py`
produces, then normalizes the result into the same `run.json` / `index.jsonl`
shape so the capsule and the rest of the tooling keep working.

usage
  python tools/ps_fetch.py --cand tmp/candidates.json --out tmp/ps-run
  python tools/ps_fetch.py --cand tmp/candidates.json --route school --limit 5 --zotero
  python tools/ps_fetch.py --dois 10.1021/acsami.6c20460,10.1126/sciadv.adv2052 --out tmp/ps-run

inputs
  --cand accepts the JSON list written by pick_candidates.py: each item has
  channel/doi/title/route/status.  By default only route=school channels with
  status in {verified, partial} are taken; --route / --statuses widen it.

outputs
  <out>/_run/<runId>/run.json     same schema as tju_batch.py (items[], progress)
  <out>/_run/index.jsonl          appended one summary line per run
  <out>/pdfs/                     PaperSearch writes the PDFs here (savePath)

notes
  - honours PAPER_SEARCH_CLI / PATH / %APPDATA%\\npm\\paper-search.cmd
  - PaperSearch itself must be installed and configured (school data dir);
    this repo does not vendor it.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

import failure_map as fm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

DEFAULT_RUNS = os.path.join(os.path.expanduser("~"), ".local", "share",
                            "paper-search-cli", "runs")
KEEP = {"verified", "partial"}


def iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def paper_search_cmd():
    """Same lookup order as tju_batch.py."""
    given = os.environ.get("PAPER_SEARCH_CLI")
    if given:
        try:
            parts = json.loads(given)
            if isinstance(parts, list) and parts:
                return [str(x) for x in parts]
        except ValueError:
            pass
    import shutil

    found = shutil.which("paper-search")
    if found:
        return [found]
    appdata = os.environ.get("APPDATA")
    if appdata:
        shim = os.path.join(appdata, "npm", "paper-search.cmd")
        if os.path.isfile(shim):
            return [shim]
    return None


def load_items(args):
    """-> [{channel, doi, title}], deduped by DOI."""
    items, seen = [], set()

    def add(channel, doi, title=""):
        doi = (doi or "").strip().lower()
        if not doi or doi in seen:
            return
        seen.add(doi)
        items.append({"channel": channel or "school", "doi": doi, "title": (title or "").strip()})

    if args.dois:
        for doi in args.dois.split(","):
            add("school", doi)
    else:
        with open(args.cand, encoding="utf-8") as fh:
            cands = json.load(fh)
        if not isinstance(cands, list):
            raise SystemExit("--cand must be a JSON list from pick_candidates.py")
        for c in cands:
            if not isinstance(c, dict):
                continue
            route = c.get("route") or "school"
            status = c.get("status") or "verified"
            if args.route and route != args.route:
                continue
            if status not in args.statuses:
                continue
            add(c.get("channel"), c.get("doi"), c.get("title"))

    if args.limit and args.limit > 0:
        items = items[: args.limit]
    return items


def build_args(items, save_path):
    return {
        "items": [{"source": it["channel"], "doi": it["doi"], "title": it["title"]}
                  for it in items],
        "savePath": os.path.abspath(save_path),
        "useEntitledAccess": True,
        "useSciHub": False,
        "mode": "entitled_only",
        "content": "pdf",
    }


def runs_dir():
    return os.environ.get("PAPER_SEARCH_RUNS") or DEFAULT_RUNS


def newest_run(before, started_at=None, save_path=None):
    """Return the run directory created by this batch.

    Preference order: a name not in `before`, mtime >= started_at, and whose
    run.json savePath matches the batch savePath.  Returns None instead of
    falling back to an older run when nothing fresh matches.
    """
    base = runs_dir()
    if not os.path.isdir(base):
        return None
    candidates = []
    for d in os.listdir(base):
        full = os.path.join(base, d)
        if not os.path.isdir(full) or d in before:
            continue
        if started_at and os.path.getmtime(full) < started_at - 120:
            continue
        run_json = os.path.join(full, "run.json")
        if save_path and os.path.isfile(run_json):
            try:
                with open(run_json, encoding="utf-8") as fh:
                    meta = json.load(fh)
                got = os.path.normcase(os.path.abspath(meta.get("savePath") or ""))
                want = os.path.normcase(os.path.abspath(save_path))
                # PaperSearch writes into savePath\<runId>_PaperSearchDownload, so match the prefix too
                if got != want and not got.startswith(want + os.sep):
                    continue
            except (OSError, ValueError):
                pass
        candidates.append(full)
    if not candidates:
        return None
    candidates.sort(key=os.path.getmtime)
    return candidates[-1]


def load_items_jsonl(run_dir):
    rows = []
    path = os.path.join(run_dir, "items.jsonl")
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def to_records(rows, by_doi):
    out = []
    for i, r in enumerate(rows):
        doi = (r.get("doi") or "").strip().lower()
        status = (r.get("status") or "").strip().lower()
        path = r.get("path") or ""
        size = os.path.getsize(path) if path and os.path.isfile(path) else 0
        code = "" if status == "ok" else (status or "unknown")
        out.append({
            "i": i,
            "channel": (by_doi.get(doi) or {}).get("channel") or r.get("paperId") or "",
            "doi": doi,
            "title": (r.get("title") or (by_doi.get(doi) or {}).get("title") or "")[:160],
            "lane": 0,
            "status": "ok" if status == "ok" else "failed",
            "code": code,
            "class": "" if status == "ok" else fm.classify(code),
            "bytes": size,
            "file": path,
            "url": "https://doi.org/" + doi if doi else "",
            "seconds": round((r.get("durationMs") or 0) / 1000.0, 1),
            "err": (r.get("error") or "")[:200],
        })
    return out


def snapshot(run_id, outdir, items, started, finished=None):
    ok = sum(1 for x in items if x["status"] == "ok")
    failed = sum(1 for x in items if x["status"] == "failed")
    total = len(items)
    return {
        "runId": run_id,
        "startedAt": started,
        "finishedAt": finished,
        "outdir": outdir,
        "engine": "paper-search-school",
        "current": items[-1] if items else {},
        "egress": {"mode": "paper-search-school"},
        "lanes": {},
        "zotero": {"saved": 0, "failed": 0},
        "items": items,
        "events": [],
        "progress": {
            "total": total,
            "done": ok + failed,
            "ok": ok,
            "failed": failed,
            "skipped": 0,
            "percent": int((ok + failed) * 100 / total) if total else 0,
            "etaSeconds": None,
        },
    }


def flush(path, snap):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def zotero_save_all(items, collection):
    try:
        from tju_batch import zotero_save
    except Exception as e:
        return {"saved": 0, "failed": 0, "error": "%s: %s" % (type(e).__name__, e)}
    saved = failed = 0
    for it in items:
        if it["status"] != "ok" or not it.get("file"):
            continue
        res = zotero_save(it["doi"], it["file"], collection=collection)
        it["zotero"] = res
        if res.get("ok"):
            saved += 1
        else:
            failed += 1
    return {"saved": saved, "failed": failed}


def main():
    ap = argparse.ArgumentParser(description="Fetch via PaperSearch school backend (Cloudflare / subscriptions)")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--cand", help="candidates.json from pick_candidates.py")
    src.add_argument("--dois", help="comma separated DOIs")
    ap.add_argument("--route", default="school", choices=["", "school", "lane", "manual"])
    ap.add_argument("--statuses", default="verified,partial",
                    help="candidate statuses to take (default: verified,partial)")
    ap.add_argument("--limit", type=int, default=0, help="take the first N items (0 = all)")
    ap.add_argument("--out", required=True, help="output directory (pdfs/ + _run/)")
    ap.add_argument("--zotero", action="store_true", help="save each captured PDF into local Zotero")
    ap.add_argument("--zotero-collection", default="", help="optional Zotero collection name")
    ap.add_argument("--timeout", type=int, default=3600, help="hard timeout for the batch (s)")
    ap.add_argument("--dry-run", action="store_true", help="write args.json and stop")
    args = ap.parse_args()

    cmd = paper_search_cmd()
    if not cmd and not args.dry_run:
        print("paper-search not found: install it or set PAPER_SEARCH_CLI", file=sys.stderr)
        return 2

    args.statuses = [s.strip() for s in args.statuses.split(",") if s.strip()]
    items = load_items(args)
    if not items:
        print("no candidates matched (route=%s statuses=%s)" % (args.route, args.statuses),
              file=sys.stderr)
        return 1

    outdir = os.path.abspath(args.out)
    pdfdir = os.path.join(outdir, "pdfs")
    os.makedirs(pdfdir, exist_ok=True)
    payload = build_args(items, pdfdir)
    args_path = os.path.join(outdir, "batch-args.json")
    with open(args_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)

    print("candidates: %d  route=%s  statuses=%s" % (len(items), args.route or "all", args.statuses))
    if args.dry_run:
        print("dry-run: wrote %s" % args_path)
        return 0

    before = set(os.listdir(runs_dir())) if os.path.isdir(runs_dir()) else set()
    started = iso()
    print("run: %s run download_batch --json-args @%s" % (" ".join(cmd), args_path))
    t0 = time.time()
    try:
        proc = subprocess.run(cmd + ["run", "download_batch", "--json-args", "@" + args_path],
                              cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=args.timeout)
    except subprocess.TimeoutExpired:
        print("paper-search batch timed out after %ss" % args.timeout, file=sys.stderr)
        return 3
    tail = (proc.stdout or "").strip().splitlines()[-3:]
    for line in tail:
        print("  ps: " + line[:200])
    if proc.returncode != 0:
        print("paper-search exited %d" % proc.returncode, file=sys.stderr)
        if proc.stderr:
            print((proc.stderr or "").strip()[-800:], file=sys.stderr)

    run_dir = newest_run(before, t0, pdfdir)
    if not run_dir or not os.path.isdir(run_dir):
        print("cannot locate the run directory created by this batch under %s" % runs_dir(),
              file=sys.stderr)
        return 4
    run_id = os.path.basename(run_dir)
    rows = load_items_jsonl(run_dir)
    by_doi = {it["doi"]: it for it in items}
    records = to_records(rows, by_doi)
    finished = iso()

    dest = os.path.join(outdir, "_run", run_id)
    os.makedirs(dest, exist_ok=True)
    snap = snapshot(run_id, dest, records, started, finished)
    flush(os.path.join(dest, "run.json"), snap)

    if args.zotero:
        snap["zotero"] = zotero_save_all(records, args.zotero_collection)
        flush(os.path.join(dest, "run.json"), snap)

    classes = fm.counts_by_class(records)
    try:
        with open(os.path.join(outdir, "_run", "index.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "runId": run_id, "finishedAt": finished,
                "progress": snap["progress"], "classes": classes,
                "zotero": snap["zotero"], "elapsedSeconds": round(time.time() - t0, 1),
            }, ensure_ascii=False) + "\n")
    except OSError:
        pass

    try:
        import capsule_ps

        capsule_ps.push(snap, start_window=False)
    except Exception:
        pass

    print(json.dumps({"run": dest, "pdfdir": pdfdir, "progress": snap["progress"],
                      "zotero": snap["zotero"], "classes": classes},
                     ensure_ascii=False, indent=1))
    return 0 if snap["progress"]["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

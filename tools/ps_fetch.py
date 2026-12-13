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
  <out>/run.json and <out>/index.jsonl, through tju_batch.py
  <out>/pdfs/ includes only verified files

notes
  - honours PAPER_SEARCH_CLI / PATH / %APPDATA%\\npm\\paper-search.cmd
  - PaperSearch itself must be installed and configured (school data dir);
    this repo does not vendor it.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import failure_map as fm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

DEFAULT_RUNS = os.path.join(os.path.expanduser("~"), ".local", "share",
                            "paper-search-cli", "runs")
KEEP = {"verified", "partial"}
SCHOOL_DATA = os.path.join(os.path.expanduser("~"), ".local", "share",
                           "paper-search-cli", "school")


def normalize_doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "",
                  (value or "").strip(), flags=re.I).strip().casefold()


def school_proxy_check(port):
    """Read only the proxy settings required for the gate, never the credentials."""
    path = os.path.join(SCHOOL_DATA, "config.json")
    expected = "http://127.0.0.1:%d" % port
    try:
        with open(path, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": "cannot read PaperSearch school config: %s" % type(exc).__name__}
    configured = str(cfg.get("network_proxy") or "").strip().rstrip("/")
    static = str(cfg.get("browser_static_proxy") or "").strip().rstrip("/")
    override = os.environ.get("SCHOOL_PROXY", "").strip().rstrip("/")
    ok = (port == 8898 and configured == expected
          and all(value in ("", expected) for value in (static, override))
          and not cfg.get("proxy_pool"))
    visible = configured if re.fullmatch(r"https?://127\.0\.0\.1:\d+", configured) else "<non-loopback or missing>"
    print("PaperSearch network_proxy=%s" % visible, file=sys.stderr)
    return {"ok": ok, "network_proxy": visible, "expected": expected}


def check_version(cmd):
    proc = subprocess.run(cmd + ["--version"], capture_output=True,
                          encoding="utf-8", errors="replace", timeout=15, check=True)
    version = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", proc.stdout)
    if not version or tuple(map(int, version.groups())) < (0, 9, 3):
        raise ValueError("PaperSearch 0.9.3 or newer is required")
    return version[0]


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
        doi = normalize_doi(doi)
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


def newest_run(before, started_at=None, save_path=None, base=None):
    """Return the run directory created by this batch.

    Preference order: a name not in `before`, mtime >= started_at, and whose
    run.json savePath matches the batch savePath.  Returns None instead of
    falling back to an older run when nothing fresh matches.
    """
    base = base or runs_dir()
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
        if save_path:
            try:
                with open(run_json, encoding="utf-8") as fh:
                    meta = json.load(fh)
                got = os.path.normcase(os.path.abspath(meta.get("savePath") or ""))
                want = os.path.normcase(os.path.abspath(save_path))
                # PaperSearch writes into savePath\<runId>_PaperSearchDownload, so match the prefix too
                if got != want and not got.startswith(want + os.sep):
                    continue
            except (OSError, ValueError):
                continue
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


def school_events(run_dir):
    """Keep only recognized DOI-scoped event codes from the external ledger."""
    events = {}
    if not run_dir:
        return events
    try:
        with (Path(run_dir) / "timeline.log").open(encoding="utf-8-sig") as f:
            for line in f:
                m = re.search(r"#\d+ (10\.\S+) ", line)
                if not m:
                    continue
                doi = normalize_doi(m[1])
                found = re.findall(r"\b(?:captcha_solved|challenge_manual_wait|needs[-_]login)\b", line)
                events.setdefault(doi, set()).update(x.replace("-", "_") for x in found)
    except OSError:
        pass
    return events


def school_flags(r, stage, doi, run_dir, events):
    trace = stage.get("trace") or {}
    flags = set(events.get(doi, ()))
    for value in (r.get("code"), stage.get("code"), trace.get("state")):
        code = str(value or "").lower().replace("-", "_")
        if code in {"captcha_solved", "challenge_manual_wait", "needs_login", "login_not_reached"}:
            flags.add(code)
    if trace.get("loginWaitPage") == "school_login":
        flags.add("needs_login")
    challenge_type = trace.get("challengeType")
    record_path = trace.get("record")
    if run_dir and record_path:
        record_path = Path(record_path).resolve()
        if record_path.is_relative_to(Path(run_dir).resolve()):
            try:
                record = json.loads(record_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                record = {}
            if normalize_doi(record.get("doi")) == doi:
                challenge_type = record.get("challenge_type") or challenge_type
                for key in ("state", "raw_state", "reason"):
                    value = record.get(key)
                    if value in ("captcha_solved", "challenge_manual_wait", "needs_login"):
                        flags.add(value)
    return flags, challenge_type


def to_records(rows, by_doi, run_dir=None):
    out = []
    events = school_events(run_dir)
    for i, r in enumerate(rows):
        doi = normalize_doi(r.get("doi"))
        status = (r.get("status") or "").strip().lower()
        path = r.get("path") or ""
        size = os.path.getsize(path) if path and os.path.isfile(path) else 0
        school = [stage for stage in r.get("stages", []) if stage.get("stage") == "entitled_access"
                  and stage.get("status") != "skipped"]
        stage = school[-1] if school else {}
        flags, challenge_type = school_flags(r, stage, doi, run_dir, events)
        stopped = ("captcha" if "challenge_manual_wait" in flags else
                   "needs-login" if flags & {"needs_login", "login_not_reached"} else "")
        success = not stopped and status == "ok" and stage.get("status") == "ok" and size > 0
        code = "" if success else (stopped or stage.get("code") or
                                   (status if status not in ("ok", "error") else "no-bytes") or "fetch-error")
        error = "invalid or non-entitled PaperSearch result" if status == "ok" and not success else ""
        out.append({
            "i": i,
            "channel": (by_doi.get(doi) or {}).get("channel") or r.get("paperId") or "",
            "doi": doi,
            "title": (r.get("title") or (by_doi.get(doi) or {}).get("title") or "")[:160],
            "lane": 0,
            "status": "ok" if success else "failed",
            "code": code,
            "class": "" if status == "ok" else fm.classify(code),
            "bytes": size,
            "file": path,
            "url": "https://doi.org/" + doi if doi else "",
            "seconds": round((r.get("durationMs") or 0) / 1000.0, 1),
            "err": error,
            "startedAt": r.get("startedAt"),
            "endedAt": r.get("endedAt"),
            "backendEvents": sorted(flags),
            "challengeType": challenge_type or "",
        })
    return out


def fetch_batch(items, workdir, timeout):
    """Run one isolated school batch and return outcomes keyed by DOI.

    The caller owns the public run.json, index and progress capsule.
    Missing ledger records are individual failures.
    """
    cmd = paper_search_cmd()
    if not cmd:
        return {}, "fetch-error", "paper-search not on PATH"
    try:
        check_version(cmd)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {}, "fetch-error", str(exc)[:250]

    save_path = os.path.join(workdir, "pdfs")
    os.makedirs(save_path, exist_ok=True)
    payload = build_args(items, save_path)
    args_file = os.path.join(workdir, "batch-args.json")
    with open(args_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    log_dir = os.path.join(workdir, "paper-search-runs")
    env = {**os.environ, "PAPER_SEARCH_RUNLOG_DIR": log_dir, "SCHOOL_PROGRESS_BAR": "0"}
    started = time.time()
    try:
        proc = subprocess.run(cmd + ["run", "download_batch", "--json-args", "@" + args_file],
                              cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
        code, error = "fetch-error", "paper-search exited %d; item missing from ledger" % proc.returncode
    except subprocess.TimeoutExpired:
        code, error = "timeout", "paper-search batch deadline %ss" % timeout
    except OSError as exc:
        return {}, "fetch-error", str(exc)[:180]
    run_dir = newest_run(set(), started, save_path, base=log_dir)
    if not run_dir:
        return {}, code, error
    by_doi = {it["doi"]: it for it in items}
    records = {}
    rows = []
    for item in load_items_jsonl(run_dir):
        if normalize_doi(item.get("doi")) not in by_doi:
            continue
        path = item.get("path")
        if path and not Path(path).resolve().is_relative_to(Path(save_path).resolve()):
            item = {**item, "path": ""}
        rows.append(item)
    for row in to_records(rows, by_doi, run_dir):
        doi = row["doi"]
        if doi not in by_doi:
            continue
        row["schoolRun"] = os.path.basename(run_dir)
        # Prefer a successful terminal outcome; the input has one job per DOI.
        if records.get(doi, {}).get("status") != "ok":
            records[doi] = row
    return records, code, error


def flush(path, snap):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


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
    ap.add_argument("--capsule", choices=["paper-search", "off"], nargs="?", const="paper-search",
                    default="paper-search", help="use the shared progress capsule (default: paper-search)")
    ap.add_argument("--dry-run", action="store_true", help="write args.json and stop")
    args = ap.parse_args()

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

    infile = os.path.join(outdir, "school-candidates.json")
    with open(infile, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    cmd = [sys.executable, os.path.join(TOOLS, "tju_batch.py"), "--engine", "school",
           "--in", infile, "--out", outdir, "--capsule", args.capsule,
           "--item-timeout", str(max(1, args.timeout // len(items)))]
    if args.zotero:
        cmd.append("--zotero")
    if args.zotero_collection:
        cmd.extend(["--zotero-collection", args.zotero_collection])
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main())

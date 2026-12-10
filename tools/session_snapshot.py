"""Save and restore browser cookies for a CDP-attached Edge profile.

Institutional sessions (CARSI / RSC / JSTOR …) often use session cookies
(expires = -1) that die when the browser closes. `save` snapshots them into a
JSON file; `restore` injects them back into a running browser before a run.

usage:
  python session_snapshot.py save    --port 9327 --out sessions/rsc.json --domain pubs.rsc.org --domain rsc.org
  python session_snapshot.py restore --port 9327 --in sessions/rsc.json
  python session_snapshot.py list    --port 9327 --domain pubs.rsc.org
"""

import argparse
import json
import os

from playwright.sync_api import sync_playwright


def connect(port):
    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    return pw, browser, browser.contexts[0]


def keep(cookie, domains):
    if not domains:
        return True
    host = (cookie.get("domain") or "").lstrip(".")
    return any(host == d.lstrip(".") or host.endswith("." + d.lstrip(".")) for d in domains)


def cmd_save(args):
    pw, browser, ctx = connect(args.port)
    state = ctx.storage_state()
    cookies = [c for c in state.get("cookies", []) if keep(c, args.domain)]
    origins = [o for o in state.get("origins", []) if not args.domain or any(
        d.lstrip(".") in (o.get("origin") or "") for d in args.domain)]
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump({"cookies": cookies, "origins": origins}, fh, ensure_ascii=False, indent=1)
    session_cookies = [c["name"] for c in cookies if c.get("expires") in (-1, None)]
    print(json.dumps({
        "saved": args.out,
        "cookies": len(cookies),
        "session_cookies": session_cookies[:12],
        "origins": len(origins),
    }, ensure_ascii=False))
    browser.close()
    pw.stop()


def cmd_restore(args):
    with open(args.inp, encoding="utf-8") as fh:
        state = json.load(fh)
    pw, browser, ctx = connect(args.port)
    before = len(ctx.cookies())
    if state.get("cookies"):
        ctx.add_cookies(state["cookies"])
    after = len(ctx.cookies())
    print(json.dumps({"restored": args.inp, "cookies_in_file": len(state.get("cookies", [])),
                      "context_cookies_before": before, "context_cookies_after": after},
                     ensure_ascii=False))
    browser.close()
    pw.stop()


def cmd_list(args):
    pw, browser, ctx = connect(args.port)
    cookies = [c for c in ctx.cookies() if keep(c, args.domain)]
    rows = [{"name": c["name"], "domain": c["domain"],
             "session": c.get("expires") in (-1, None),
             "expires": c.get("expires")} for c in cookies]
    print(json.dumps({"count": len(rows), "cookies": rows[:40]}, ensure_ascii=False, indent=1))
    browser.close()
    pw.stop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=["save", "restore", "list"])
    ap.add_argument("--port", type=int, default=9327)
    ap.add_argument("--out", default="sessions/session.json")
    ap.add_argument("--in", dest="inp", default="sessions/session.json")
    ap.add_argument("--domain", action="append", default=[],
                    help="only keep cookies whose host matches this domain (repeatable)")
    args = ap.parse_args()
    {"save": cmd_save, "restore": cmd_restore, "list": cmd_list}[args.action](args)

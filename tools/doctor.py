"""Environment doctor: one command that says whether a run can start.

Ported from PaperSearch's `doctor` command: check every dependency the batch
needs, print PASS/FAIL per line with the exact command to fix it.

usage: python tools/doctor.py [--full]
exit : 0 everything needed is ready, 1 something is broken
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = (9326, 9327, 9328)
EGRESS = 8898


def tcp(port, timeout=1.5):
    with socket.socket() as s:
        s.settimeout(timeout)
        return s.connect_ex(("127.0.0.1", port)) == 0


def cdp(port, timeout=6):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"error": str(e)[:120]}


def egress(timeout=20):
    proxy = "http://127.0.0.1:%d" % EGRESS
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    try:
        with opener.open("https://ipinfo.io/json", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"error": str(e)[:120]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="also run the per-lane browser egress check")
    args = ap.parse_args()

    rows = []

    def add(name, ok, detail, fix="", optional=False):
        rows.append((name, bool(ok), detail, fix, optional))

    add("python", sys.version_info >= (3, 10), sys.version.split()[0], "install Python 3.10+")
    add("playwright", shutil.which("python") is not None and _has_playwright(),
        "import playwright ok" if _has_playwright() else "not installed", "pip install playwright")

    node = shutil.which("node")
    add("node", node is not None, _cmd([node, "--version"]) if node else "missing", "install Node 20+")

    add("egress:%d" % EGRESS, tcp(EGRESS), "listening" if tcp(EGRESS) else "closed",
        "powershell -File scripts\\campus-egress-on.ps1")

    eg = egress()
    campus = str(eg.get("ip", "")).startswith("202.113.") and "AS4538" in str(eg.get("org", ""))
    add("exit-ip", campus, "%s %s" % (eg.get("ip", "?"), str(eg.get("org", ""))[:40]),
        "the proxy is up but not on campus: re-run campus-egress-on.ps1")

    for port in PORTS:
        v = cdp(port)
        add("lane:%d" % port, bool(v.get("Browser")), v.get("Browser", v.get("error", "?")),
            "schtasks /run /tn LiteratureBrowsers")

    sess = os.path.join(ROOT, "sessions", "session.json")
    add("session", os.path.exists(sess), "sessions/session.json" if os.path.exists(sess) else "absent (optional)",
        "python tools/session_snapshot.py save --port 9327", optional=True)

    if args.full:
        cmd = ["node", os.path.join(ROOT, "tools", "lane_egress.mjs"), "--ports", ",".join(map(str, PORTS))]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            add("lane-egress", p.returncode == 0, (p.stdout or "").strip().replace("\n", " | ")[:160],
                "a lane is not on campus: restart it with --proxy-server=http://127.0.0.1:8898")
        except Exception as e:
            add("lane-egress", False, str(e)[:120], "run node tools/lane_egress.mjs manually")

    width = max(len(r[0]) for r in rows)
    bad = 0
    for name, ok, detail, fix, optional in rows:
        flag = "PASS" if ok else ("WARN" if optional else "FAIL")
        print("%-5s %-*s  %s" % (flag, width, name, detail))
        if not ok and not optional:
            bad += 1
            if fix:
                print("      fix: %s" % fix)
    print("doctor: %s" % ("ok" if bad == 0 else "%d problem(s)" % bad))
    return 0 if bad == 0 else 1


def _has_playwright():
    try:
        import playwright  # noqa: F401
        return True
    except Exception:
        return False


def _cmd(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=10)
        return (p.stdout or p.stderr or "").strip()[:40]
    except Exception as e:
        return str(e)[:40]


if __name__ == "__main__":
    sys.exit(main())

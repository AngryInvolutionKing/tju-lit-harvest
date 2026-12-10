#!/usr/bin/env python3
"""Minimal stdio MCP server for tju-lit-harvest.

Hand-written JSON-RPC over newline-delimited stdio (no SDK, no npm packages), so it
can be registered in Codex/Claude Desktop or any MCP client:

    codex mcp add tju-lit -- python tools/mcp_server.py

Tools:
  check_egress    verify 127.0.0.1:8898 really exits from the campus IP
  fetch_pdf       resolve a DOI/landing through the browser lane and save the PDF
  restore_session inject a saved browser session (RSC/CARSI session cookies)
  list_channels   list the channel samples shipped in examples/channels.json
"""

import json
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PYTHON = sys.executable
PROTOCOL = "2024-11-05"

PREFIX_SITE = {
    "10.1007": "SpringerLink", "10.1103": "APS", "10.1088": "IOP", "10.1108": "Emerald",
    "10.1061": "ASCE", "10.1145": "ACM", "10.1126": "Science", "10.2514": "AIAA",
    "10.1038": "Nature", "10.1109": "IEEE", "10.1002": "Wiley", "10.1039": "RSC",
    "10.1063": "AIP", "10.1021": "ACS", "10.1115": "ASME", "10.2307": "JSTOR",
    "10.1016": "ScienceDirect", "10.1364": "Optica", "10.1117": "SPIE", "10.1177": "SAGE",
    "10.1017": "CUP", "10.1093": "OUP", "10.1080": "Taylor & Francis",
    "10.1515": "De Gruyter", "10.1055": "Thieme", "10.1159": "Karger", "10.1097": "Wolters Kluwer",
}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def site_for(doi):
    for prefix, name in PREFIX_SITE.items():
        if doi.lower().startswith(prefix):
            return name
    return "Unknown"


def check_egress(port=8898):
    url = "https://ipinfo.io/json"
    cmd = ["curl.exe" if os.name == "nt" else "curl", "-s", "-m", "15",
           "-x", "http://127.0.0.1:%d" % port, url]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    body = (out.stdout or "").strip()
    ip, org = "", ""
    try:
        data = json.loads(body)
        ip = data.get("ip", "")
        org = data.get("org", "")
    except Exception:
        pass
    ok = ip.startswith("202.113.") or "AS4538" in org
    return {"ok": ok, "ip": ip, "org": org, "exit": out.returncode,
            "detail": body[:300] if not ok else ""}


def fetch_pdf(doi, site=None, port=9326, outdir="out"):
    name = site or site_for(doi)
    os.makedirs(outdir, exist_ok=True)
    spec = os.path.join(outdir, "_mcp-channel.json")
    with open(spec, "w", encoding="utf-8") as fh:
        json.dump([{"name": name, "url": "https://doi.org/" + doi}], fh, ensure_ascii=False)
    cmd = [PYTHON, os.path.join(HERE, "pw_harvest.py"),
           "--port", str(port), "--in", spec, "--outdir", outdir, "--only", name]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    rows = []
    for line in (out.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    log(out.stderr[-800:] if out.stderr else "")
    if not rows:
        return {"ok": False, "site": name, "error": "no result", "exit": out.returncode}
    row = rows[-1]
    row["ok"] = row.get("status") == "ok"
    return row


def restore_session(port=9327, path="sessions/session.json"):
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    cmd = [PYTHON, os.path.join(HERE, "session_snapshot.py"), "restore", "--port", str(port), "--in", path]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    return {"ok": out.returncode == 0, "stdout": (out.stdout or "")[-500:], "stderr": (out.stderr or "")[-300:]}


def list_channels():
    path = os.path.join(ROOT, "examples", "channels.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return {"ok": True, "count": len(data), "sites": [c.get("name") for c in data]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


TOOLS = [
    {
        "name": "check_egress",
        "description": "Verify that the local campus egress proxy really exits from the university IP (202.113.* / AS4538). Run this before any download.",
        "inputSchema": {"type": "object", "properties": {"port": {"type": "integer", "default": 8898}}},
    },
    {
        "name": "fetch_pdf",
        "description": "Open the DOI through the managed browser lane and save the PDF. Returns status/bytes/file; ok only when the file starts with %PDF-.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doi": {"type": "string"},
                "site": {"type": "string", "description": "channel name, optional (inferred from DOI prefix)"},
                "port": {"type": "integer", "default": 9326},
                "outdir": {"type": "string", "default": "out"},
            },
            "required": ["doi"],
        },
    },
    {
        "name": "restore_session",
        "description": "Inject a previously saved browser session (session cookies for CARSI/RSC logins) into the managed browser.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "port": {"type": "integer", "default": 9327},
                "path": {"type": "string", "default": "sessions/session.json"},
            },
        },
    },
    {
        "name": "list_channels",
        "description": "List the channel samples shipped in examples/channels.json.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

DISPATCH = {
    "check_egress": lambda a: check_egress(a.get("port", 8898)),
    "fetch_pdf": lambda a: fetch_pdf(a["doi"], a.get("site"), a.get("port", 9326), a.get("outdir", "out")),
    "restore_session": lambda a: restore_session(a.get("port", 9327), a.get("path", "sessions/session.json")),
    "list_channels": lambda a: list_channels(),
}


def reply(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(req):
    method = req.get("method")
    rid = req.get("id")
    if rid is None:
        return
    if method == "initialize":
        return reply({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "tju-lit-harvest", "version": "0.1.0"},
        }})
    if method == "tools/list":
        return reply({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = DISPATCH.get(name)
        if not fn:
            return reply({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "unknown tool " + str(name)}})
        try:
            result = fn(args)
            return reply({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=1)}],
                "isError": False,
            }})
        except Exception as e:
            log("tool %s failed: %r" % (name, e))
            return reply({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": "error: %s" % e}],
                "isError": True,
            }})
    if method == "ping":
        return reply({"jsonrpc": "2.0", "id": rid, "result": {}})
    return reply({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}})


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    log("tju-lit-harvest MCP ready (stdio, tools=%d)" % len(TOOLS))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as e:
            log("bad json: %r" % (e,))
            continue
        try:
            handle(req)
        except Exception as e:
            log("handler error: %r" % (e,))


if __name__ == "__main__":
    main()

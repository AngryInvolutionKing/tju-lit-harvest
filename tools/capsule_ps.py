"""用 PaperSearch 自己的进度胶囊（pywebview + assets/capsule.html）显示本仓库的批量任务。

这里只做两件事，窗口本体一行都不复制、不修改：
1. 把 `tju_batch.py` 的 `run.json` 翻译成 PaperSearch 胶囊读取的
   `<PaperSearch 数据目录>/progress/current.json`（字段取自它自己的 progress_reporter）；
2. 胶囊没在跑时，用它的 school-runtime 启动 `python -m paper_search_school.ui.progress_capsule`。

环境变量：
  PAPER_SEARCH_DATA_DIR   默认 %USERPROFILE%\\.local\\share\\paper-search-cli\\school
  PAPER_SEARCH_PYTHON     默认 <data 的兄弟目录>\\school-runtime\\venv\\Scripts\\python.exe
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from failure_map import classify, label

DEFAULT_DATA = Path.home() / ".local" / "share" / "paper-search-cli" / "school"

STAGES = {
    "gate": "checking_access",
    "fetching": "fetching_pdf",
    "ok": "pdf_captured",
    "failed": "failed",
    "skipped": "unknown",
    "idle": "unknown",
}


def data_dir() -> Path:
    env = os.environ.get("PAPER_SEARCH_DATA_DIR")
    return Path(env) if env else DEFAULT_DATA


def progress_path() -> Path:
    return data_dir() / "progress" / "current.json"


def runtime_python() -> Path:
    env = os.environ.get("PAPER_SEARCH_PYTHON")
    if env:
        return Path(env)
    return data_dir().parent / "school-runtime" / "venv" / "Scripts" / "python.exe"


def _atomic(payload: dict) -> None:
    path = progress_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def capsule_pid() -> int:
    bar = data_dir() / "progress" / "bar.pid"
    try:
        return int(bar.read_text(encoding="utf-8").strip() or 0)
    except Exception:
        return 0


def running() -> bool:
    return _pid_alive(capsule_pid())


def ensure_window() -> bool:
    """胶囊在跑就返回 False；刚拉起返回 True。"""
    if running():
        return False
    py = runtime_python()
    if not py.exists():
        raise RuntimeError(f"找不到 PaperSearch 运行时：{py}")
    flags = 0
    if sys.platform == "win32":
        flags = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
    subprocess.Popen(
        [str(py), "-m", "paper_search_school.ui.progress_capsule"],
        cwd=str(data_dir()),
        creationflags=flags,
        close_fds=True,
    )
    for _ in range(40):
        if running():
            return True
        time.sleep(0.25)
    return False


_revision = 0


def _iso(ts: str | None) -> str:
    return (ts or "")[:19] or time.strftime("%Y-%m-%dT%H:%M:%S")


def translate(run: dict) -> dict:
    """run.json → PaperSearch current.json 的字段结构。"""
    global _revision
    _revision += 1
    items = [it for it in run.get("items") or [] if it]
    prog = run.get("progress") or {}
    total = int(prog.get("total") or len(items) or 0)
    done = int(prog.get("done") or 0)
    ok = int(prog.get("ok") or 0)
    failed = int(prog.get("failed") or 0)
    finished = bool(run.get("finishedAt"))
    current = run.get("current") or {}
    if not current:
        for it in items:
            if it.get("status") in ("failed", None):
                current = it
                break
    lane = {}
    for port, info in (run.get("lanes") or {}).items():
        if info.get("item") and info.get("stage") not in ("idle", ""):
            lane = {"port": port, **info}
            break

    failures = []
    for it in items:
        if it.get("status") != "failed":
            continue
        failures.append({
            "cls": classify(it.get("status_code") or ""),
            "reason": label(classify(it.get("status_code") or "")),
            "title": it.get("title") or it.get("doi") or "",
            "journal": it.get("channel") or "",
            "doi": it.get("doi") or "",
            "note": it.get("error") or "",
        })

    phase = (
        f"批量下载结束：成功 {ok}，失败 {failed}"
        if finished
        else f"抓取中 {done}/{total} · 正文"
    )
    payload = {
        "task": "机构 PDF 批量下载",
        "schema_version": 1,
        "run_id": run.get("runId") or uuid.uuid4().hex,
        "batch_id": run.get("runId") or uuid.uuid4().hex,
        "revision": _revision,
        "owner_pid": 0,
        "total": total,
        "done": done,
        "success": ok,
        "failed": failed,
        "status": "done" if finished else "running",
        "started_at": _iso(run.get("startedAt")),
        "finished_at": _iso(run.get("finishedAt")) if finished else None,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "current": current.get("doi") or "",
        "stage": STAGES.get((lane.get("stage") or current.get("stage") or "idle"), "unknown"),
        "channel": current.get("channel") or "",
        "journal": current.get("channel") or "",
        "publisher": current.get("channel") or "",
        "title": current.get("title") or "",
        "phase": phase,
        "content": "main",
        "part": "main",
        "markdown": False,
        "page_reading": False,
        "batch_content": "main",
        "batch_content_of": run.get("runId") or "",
        "output_dir": run.get("outdir") or "",
        "away": 0,
        "login_off": "",
        "parallel": {"publishers": 1, "per_publisher": 1},
        "supplements_saved": 0,
        "supplements_total": None,
        "browser_pids": [],
        "transfer": None,
        "lanes": "",
        "later": {},
        "notice": {},
        "held": [],
        "held_wait": False,
        "attention": {},
        "awaiting_next": False,
        "results": {
            "content": "main",
            "main": ok,
            "supplements": 0,
            "no_supplements": 0,
            "sources": [["机构下载", ok]],
            "source_details": {},
            "failures": failures,
            "supplement_failures": [],
        },
    }
    return payload


def push(run: dict, start_window: bool = True) -> dict:
    """确保胶囊在跑，并把这次 run 的当前状态写进去。"""
    started = ensure_window() if start_window else False
    payload = translate(run)
    _atomic(payload)
    return {"started": started, "pid": capsule_pid(), "path": str(progress_path())}


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="把 run.json 推给 PaperSearch 的进度胶囊")
    ap.add_argument("--run", required=True, help="<outdir>/run.json")
    ap.add_argument("--no-start", action="store_true", help="只写状态，不拉起窗口")
    args = ap.parse_args()
    run = json.loads(Path(args.run).read_text(encoding="utf-8-sig"))
    info = push(run, start_window=not args.no_start)
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

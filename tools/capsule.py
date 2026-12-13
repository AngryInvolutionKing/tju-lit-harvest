"""Always-on-top progress capsule for a batch run.

Reads `<run>/run.json` every 400 ms and paints a small dark window:
progress bar, ok/failed counts, one line per lane, and the last few events.

    python tools/capsule.py --run runs/20261213-101500
    python tools/capsule.py --run runs/20261213-101500 --opacity 0.92

Ported from PaperSearch's desktop capsule idea; the data source is our own
run.json, so the batch runner can also run headless.
"""

import argparse
import json
import os
import tkinter as tk

BG = "#12151c"
FG = "#e8eaf0"
DIM = "#8b93a7"
OK = "#4ade80"
BAD = "#f87171"
ACCENT = "#3b82f6"

STAGE_NAMES = {
    "gate": "门禁",
    "idle": "空闲",
    "opening": "打开页面",
    "fetching": "取字节",
    "done": "完成",
    "failed": "失败",
}


def load(run_dir):
    path = os.path.join(run_dir, "run.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


class Capsule:
    def __init__(self, run_dir, opacity):
        self.run_dir = run_dir
        self.root = tk.Tk()
        self.root.title("文献抓取")
        self.root.geometry("440x190")
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", opacity)
        except Exception:
            pass
        self.root.resizable(False, False)

        self.header = tk.Label(self.root, bg=BG, fg=FG, anchor="w",
                               font=("Microsoft YaHei", 11, "bold"), text="准备中")
        self.header.pack(fill="x", padx=12, pady=(10, 4))
        self.bar = tk.Canvas(self.root, height=6, bg="#1f2430", highlightthickness=0)
        self.bar.pack(fill="x", padx=12)
        self.counts = tk.Label(self.root, bg=BG, fg=DIM, anchor="w",
                               font=("Consolas", 9), text="")
        self.counts.pack(fill="x", padx=12, pady=(6, 2))
        self.lanes = tk.Label(self.root, bg=BG, fg=DIM, anchor="w", justify="left",
                              font=("Consolas", 9), text="")
        self.lanes.pack(fill="x", padx=12)
        self.events = tk.Label(self.root, bg=BG, fg=DIM, anchor="w", justify="left",
                               font=("Consolas", 8), text="")
        self.events.pack(fill="x", padx=12, pady=(4, 8))

        self.root.bind("<Escape>", lambda _e: self.root.destroy())
        self.tick()

    def tick(self):
        data = load(self.run_dir)
        if data:
            self.paint(data)
        self.root.after(400, self.tick)

    def paint(self, d):
        prog = d.get("progress") or {}
        total = prog.get("total") or 0
        done = prog.get("done") or 0
        pct = prog.get("percent") or 0
        finished = d.get("finishedAt")
        head = "完成 %d/%d" % (done, total) if finished else "抓取中 %d/%d · %d%%" % (done, total, pct)
        self.header.config(text=head, fg=OK if finished else FG)

        self.bar.delete("all")
        w = max(self.bar.winfo_width(), 400)
        self.bar.create_rectangle(0, 0, w, 6, fill="#1f2430", outline="")
        self.bar.create_rectangle(0, 0, int(w * min(pct, 100) / 100.0), 6, fill=OK if finished else ACCENT, outline="")

        self.counts.config(
            text="成功 %d   失败 %d   跳过 %d" % (prog.get("ok", 0), prog.get("failed", 0), prog.get("skipped", 0)))

        lanes = d.get("lanes") or {}
        rows = []
        for port in sorted(lanes, key=lambda x: str(x)):
            info = lanes[port] or {}
            stage = STAGE_NAMES.get(info.get("stage"), info.get("stage") or "")
            rows.append("%s  %-6s %s" % (port, stage, (info.get("item") or "")[:42]))
        self.lanes.config(text="\n".join(rows) or "—")

        ev = (d.get("events") or [])[-3:]
        lines = []
        for e in ev:
            t = (e.get("at") or "")[11:19]
            lines.append("%s %s" % (t, e.get("text") or ""))
        self.events.config(text="\n".join(lines))

    def run(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run directory containing run.json")
    ap.add_argument("--opacity", type=float, default=0.95)
    args = ap.parse_args()
    Capsule(args.run, args.opacity).run()


if __name__ == "__main__":
    main()

# 交给 Codex 的任务说明（可直接粘贴）

> 复制下面整段发给 Codex。它假设仓库已 clone 到本机，且校园网/代理已可用。

---

你在 Windows 本机上处理「用天津大学校园网订阅身份抓取文献 PDF」的任务。仓库是 `tju-lit-harvest`（内含 tools/、scripts/、docs/、examples/）。不要重新发明流程，先读 `docs/RUNBOOK.md` 和 `docs/CHANNELS.md`。

## 环境约定（已就绪，不要改）

- 校园出口代理：`http://127.0.0.1:8898`（`campus_egress.py`，把上游 socket 钉到校园网卡的 `172.18.x` 源地址）。
- 抓取用浏览器：Edge 的三个调试端口 `9326 / 9327 / 9328`，都由 `--proxy-server=http://127.0.0.1:8898` 启动；用 Playwright 的 `connect_over_cdp` 接管。
- 落盘目录：`tmp/pdftest/<日期>/`；证据文件与 PDF 放同一目录。
- 不要动 MANIFEST/台账；不要注册或修改计划任务；不要关闭用户正在用的浏览器，只操作上面三个端口。

## 硬规则

1. **出口门禁（两层，缺一不可）**：
   - 代理侧：`curl -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json` 必须同时出现 `202.113.` 与 `AS4538`。
   - **浏览器侧**：在你实际要用的浏览器上下文里 `page.evaluate(() => fetch('https://ipinfo.io/json').then(r => r.json()))`，同样必须命中 `202.113.` / `AS4538`。curl 通过但浏览器不通过 = 浏览器没挂 `--proxy-server`，此时跑渠道只会得到一片 `403 + Just a moment`（2026-12-11 的 `ok=5/18` 就是这么来的）。
   - 502 / 超时 / 连不上都不算结论：先 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\campus-egress-on.ps1` 自愈再复测。
   - 仍不通过 → 整轮中止，记 `egress-not-campus`，**禁止用 arXiv / 开放获取 / 任何公开镜像顶替订阅渠道**。
1b. **只用浏览器取字节**：落地页必须用浏览器打开，禁止 `curl` / `requests` 抓落地页（TLS 指纹会直接 403）；PDF 用页内 `fetch` 或 `ctx.request.get`，不要 curl 硬拉。
2. 遇验证码、滑块、`Just a moment` 超过 90 秒、要求登录：**停手记录**，不要破解、不要重试超过两次。
3. 只有「完整字节 + `%PDF-` 头 + 末尾 `%%EOF`」三样齐全才记 `ok`。
4. curl 403 / 202 / HTML 只是「这条路径的结果」，不能写成「渠道不可用」。

## 要跑的渠道

`examples/channels.json` 里有 12 家样本（site + doi）。按下面顺序：

```powershell
# 0) 恢复机构登录态（可选；RSC 已剔除，仅在临时手动取 RSC 时用）
python tools\session_snapshot.py restore --port 9327 --in sessions\rsc.json

# 1) 批量：落地页 → 候选 PDF → 页内 fetch/下载
python tools\pw_harvest.py --port 9326 --in examples\channels.json --outdir tmp\pdftest\run

# 2) 对第 1 步没拿到的，用显式 URL 模板兜底
python tools\pw_patterns.py --port 9327 --outdir tmp\pdftest\run --batch A

# 3) 还剩的（按钮/条款/下载语义），用交互式
python tools\pw_interact.py --port 9328 --outdir tmp\pdftest\run
```

每个脚本都会逐行打印 JSON（`{"site":..., "status":..., "bytes":..., "file":...}`），把输出原样保留到 `tmp/pdftest/run/lane-*.log`。

## 交付物

1. 一张表：`渠道 | 结果 | 字节 | 失败码 | 证据 URL`，成功与失败分开。
2. 失败按 `captcha / browser-http-403 / no-pdf-entry / viewer-only / timeout / needs-login / egress-not-campus` 分类，每条附上卡在哪一步。
3. 把新结论补进 `docs/CHANNELS.md`（已有表格，按同样格式追加），不要改动与本次无关的行。
4. 汇报时先说「本轮出口 IP / ASN」，再说 `ok=N/M`。

## 已知坑

- IEEE：PDF 在 `stampPDF/getPDF.jsp?tp=&arnumber=<N>&ref=`，用模板兜底。
- ScienceDirect：`pdfft` 会 302 到 `pdf.sciencedirectassets.com` 的签名 URL；在页面内取，别用 curl。
- Science / Wiley / AIP：`?download=true` 与 `pdfdirect` 往往决定成功。
- RSC 已从无人值守清单剔除（`needs-login`）：会话只有约 25 分钟，cookie 活着服务端也会 403。不要尝试自动取 RSC，遇到就记 `needs-login` 跳过。
- 大文件不要 base64 回传；统一写盘。

## 两种调用方式（任选）

**A. 命令行**（本文件默认）

```powershell
python tools\session_snapshot.py restore --port 9327 --in sessions\rsc.json   # 仅临时手动取 RSC 时用（RSC 不在无人值守清单）
python tools\pw_harvest.py --port 9326 --in lanes\lane1.json --outdir out --resume
python tools\pw_patterns.py --port 9327 --in lanes\lane2.json --outdir out --batch A
python tools\pw_interact.py --port 9328 --in lanes\lane3.json --outdir out
```

`--resume` 会跳过 `<outdir>/done.json` 里已成功的站，只补失败的；`done.json` 只记 `ok` 的站。

**B. MCP**（AI 客户端可直接调）

```powershell
codex mcp add tju-lit -- python C:\path\to\tju-lit-harvest\tools\mcp_server.py
```

工具：`check_egress()`（门禁）、`fetch_pdf(doi)`（单篇取字节）、`restore_session()`（注入登录态）、`list_channels()`。
返回的 `status=ok` 才代表 `%PDF-` 完整落盘，其余按失败码记录。

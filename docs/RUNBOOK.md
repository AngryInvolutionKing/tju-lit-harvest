# 每日流程（RUNBOOK）

## 0. 一次性准备

- 一块能连校园网的网卡（`LIT_CAMPUS_ADAPTER`），以及一个能上网的默认出口（手机 USB 共享 / 热点）。
- 该网卡首次接校园网时，新 MAC 需要在校园门户登录一次（见 README「首次使用新网卡」）。
- Python 3.10+、Node 20+、Edge。

## 1. 跑批前（02:55 预热）

```powershell
schtasks /run /tn LitWarmup          # 或手动：powershell -File scripts\lit-warmup.ps1
Get-Content tmp\lit-warmup.log -Tail 5
```

预热一次做两件事，最后一行给出结论：

- **浏览器**：`browsers missing=...` → `browsers ready=9326,9327,9328`。端口没在听就自动 `schtasks /run /tn LiteratureBrowsers` 把三台托管 Edge 拉起来，一般 10 秒内就绪；profile 是持久的，重启浏览器不需要重新登录。
- **校园出口**：`egress already OK ...`，或 `egress started nic=... src=172.18.x ...`。前者表示 `8898` 已经是 `202.113.*`，后者表示刚用 `tools/campus_egress.py` 重绑到当前 WLAN 地址。

日志出现 `warmup OK (browsers + egress)` 即可。脚本用 `netstat` + .NET 探测端口和 IP：`Get-NetTCPConnection` / `Get-NetIPAddress` 走 WMI，在这类机器上单次可能几十秒，不要换回去。

## 2. 门禁（每次跑批都做）

一条命令跑完两层（推荐）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\gate.ps1
# [PASS] egress:curl ip=202.113.x org=AS4538 ...
# [PASS] egress:browser
# egress-ok (202.113.* / AS4538)   → 退出码 0
```

退出码 `2` 表示 `egress-not-campus`：先 `scripts\campus-egress-on.ps1`，再复跑本命令；仍失败就中止整轮，不许换公开来源顶替。

手动核验（等价）：

```powershell
netsh wlan show interfaces                                  # SSID = tjuwlan, State = connected
curl -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json
# 必须同时出现 "ip": "202.113. 与 AS4538
```

不通过 → `powershell -File scripts\campus-egress-on.ps1`，再复测；仍不通过 → **中止**，记录 `egress-not-campus`，不许换公开来源顶替。

上面的 curl 只验证「代理本身」是校园出口。**还要在浏览器里再验一次**，否则会出现「门禁 200、渠道全军覆没」：

```python
ctx = p.chromium.connect_over_cdp("http://127.0.0.1:9326")
page = ctx.contexts[0].pages[0] or ctx.contexts[0].new_page()
print(page.evaluate("() => fetch('https://ipinfo.io/json').then(r => r.json())"))
# 必须命中 202.113. 或 AS4538；否则说明这个浏览器没挂 8898
```

2026-12-11 的 `ok=5/18` 就是这么来的：curl 门禁通过，但抓取用的浏览器/客户端没走 8898，失败码清一色 `403 + Just a moment`。

## 3. 起浏览器与 sink

```powershell
Start-Process msedge -ArgumentList '--remote-debugging-port=9326','--user-data-dir=%TEMP%\lit-9326','--proxy-server=http://127.0.0.1:8898'
Start-Process msedge -ArgumentList '--remote-debugging-port=9327','--user-data-dir=%TEMP%\lit-9327','--proxy-server=http://127.0.0.1:8898'
Start-Process msedge -ArgumentList '--remote-debugging-port=9328','--user-data-dir=%TEMP%\lit-9328','--proxy-server=http://127.0.0.1:8898'

node tools\pdf_sink.mjs 8899 .\out
curl -s http://127.0.0.1:8899/ping     # pong
```

sink 必须带目标目录启动；同一端口只能有一个 sink，换目录要重启。

## 4. 跑渠道

```powershell
# 单车道
node tools\channel_probe.mjs  --port 9326 --in examples\channels.json --outdir .\out
# 打不通静态链接的站点，用 probe3（先预热再取 DOM 链接）
node tools\channel_probe3.mjs --port 9327 --in examples\channels.json --outdir .\out
```

三车道并行时按 `i % 3` 拆样本表，每车道独立 `--port` 与日志。

## 5. 证据与收尾

每个渠道一行：

```
<site> | ok | bytes=<n> | %PDF-=yes | %%EOF=yes | time=<s> | url=<pdfUrl>
<site> | <失败码> | http=<code> | ctype=<type> | url=<url>
```

收尾：

```powershell
powershell -File scripts\campus-egress-off.ps1
# coexist 状态下只停 8898，不断 Wi-Fi
```

- 台账（如 `MANIFEST.tsv`）只在**正式入库**时改；渠道复测不动字节。
- 停掉本轮自己起的临时服务，保留既有浏览器与代理。

## 6. 常见故障

| 现象 | 处置 |
|---|---|
| 8898 返回 502 | 校园网掉线或 IP 变了 → `campus-egress-on.ps1` |
| `schannel: SEC_E_UNTRUSTED_ROOT` | 请求被劫持到校园门户（未认证）→ 浏览器过门户 |
| 页面 `Just a moment...` | 出口 IP 变了，`cf_clearance` 失效 → 等挑战（≤45 s）或重跑门禁 |
| `no-pdf-link` | 用 `channel_probe3.mjs` 取 DOM 真实链接；仍无 → 记 `no-pdf-entry` |
| 落地页 `readyState=interactive` | 别等 `complete`，直接取 `citation_pdf_url` |
| 落地页 4–5 秒就报 `landing-blocked`、标题为空 | 大概率是导航后立刻读 DOM 撞上 `Execution context was destroyed`，不是被拦。catch 异常后继续等（≤45 s）再判死；`tools/pw_harvest.py` 已修 |
| Karger / ACM 等到 45 秒仍是 `Just a moment...` | 挑战只是还没过完，别判死。`pw_harvest.py` 默认等待已抬到 **90 秒**（`--wait` 可调）；实测 Karger 44.6 s 过、ACM 18.6 s 过 |
| IEEE 记 `viewer-only`（点 PDF 无下载事件） | 不要点控件。直接导航 `https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=<编号>&ref=`，抓 Document 响应体（`pw_patterns.py` 的 IEEE 模式，实测 6,187,718 B） |
| 大文件很慢 | 不要 base64 回传，统一 sink |

## 机构登录态（RSC / CARSI）

> **2026-12-11 实测更正**：保存 cookie 只能救「浏览器重启」，救不了「服务端会话过期」。
> 登录约 25 分钟后，浏览器 context 里 35 条 RSC cookie 仍在（`RSCJ_SessionId`、`.AspNet.Cookies` 均为 `expires=-1`），
> 但 `pubs.rsc.org/qo/article-pdf/.../d5qo01181g.pdf` 已返回 `403 text/html`、文章页不再生成 `silverchair-cdn` 签名链接、
> `Access provided by` 也消失。即 **RSC 会话是短 TTL**：无人值守跑批前必须人工登录一次。
>
> 结论：**RSC 已从无人值守渠道清单剔除**（2026-12-11，用户决定），记 `needs-login`；下面步骤只在你临时需要某一篇 RSC 时手动使用。

登录只能由真人完成：`pubs.rsc.org/institutional-login` → 精确选 **Tianjin University**（禁止子串匹配，别选成 Tianjin University of Science & Technology）→ 跳 `idp.tju.edu.cn` → 学号 + 密码 → 回到 RSC 看到 `Access provided by Tianjin University`。

登录后**立刻**保存 cookie（`RSCJ_SessionId` / `.AspNet.Cookies` 都是 session cookie，浏览器一关就失效）：

```powershell
python tools\session_snapshot.py save --port 9327 --out sessions\rsc.json --domain pubs.rsc.org --domain rsc.org
```

之后每次跑批前注入：

```powershell
python tools\session_snapshot.py restore --port 9327 --in sessions\rsc.json
python tools\session_snapshot.py list --port 9327 --domain pubs.rsc.org   # 确认 RSCJ_SessionId 在
```

取 PDF 用文章页里的 `rscj.silverchair-cdn.com/...pdf` 签名链接（`ctx.request.get` 即可）。`sessions/` 已在 `.gitignore`，不要提交登录态。

## 断点续跑（`--resume`）

`pw_harvest.py` 每成功一个站就把 `{site: {bytes, file}}` 写进 `<outdir>/done.json`；重跑时加 `--resume` 会直接跳过，只补失败的：

```powershell
python tools\pw_harvest.py --port 9326 --in lanes\lane1.json --outdir out --resume
# 输出里 status=skipped 的即已存在，DONE 行会分别给 ok / skipped
```

`done.json` 只记录状态为 `ok`（`%PDF-` 完整落盘）的站；失败站不会被记住，下一轮自动重试。

## MCP 调用（给 AI 客户端）

```powershell
codex mcp add tju-lit -- python C:\path\to\tju-lit-harvest\tools\mcp_server.py
```

之后 AI 可直接调 `check_egress`（门禁）、`fetch_pdf(doi)`（取单篇）、`restore_session`（注入登录态）、`list_channels`。
MCP server 是手写 stdio JSON-RPC（无第三方依赖），日志只写 stderr，工具异常以 `isError` 返回、不崩服务。

## 默认路由不动（iface-only 模式，2026-12-12）

之前通过调低 USB 网卡跃点让校园网成为默认路由，这样跑批期间本机所有流量都会走校园出口。
现在默认改成 **iface-only**：`campus_egress.py` 只给上游 socket 设 `IP_UNICAST_IF`（option 31），
不绑定源地址、也不改接口跃点，于是系统默认路由仍留在热点 / USB 共享，只有经 `127.0.0.1:8898`
的请求从校园网卡出去。

```powershell
python tools\campus_egress.py --interface <ifIndex> --port 8898      # iface-only（推荐）
python tools\campus_egress.py --interface <ifIndex> --source 172.18.x.x --port 8898   # 旧方式，会依赖默认路由
```

实测（2026-12-12，默认路由 = 以太网 5 热点）：

| 检查 | 结果 |
|---|---|
| `curl -x 8898 https://ipinfo.io/json` | `202.113.185.104` / `AS4538` |
| 默认路由 | `以太网 5`（未变化） |
| 直连出口 | 仍是运营商 IP |

`scripts\lit-campus.ps1` 默认走 iface-only；只有加 `-LegacyRouting` 才会切换默认路由（跃点 5/100），
那种情况下 `campus-off` 会把跃点还原。内置 Wi-Fi（WLAN）全程不参与，也不改它的 SSID 或状态。

## 出口优先级策略（本机，2026-12-12）

`C:\Users\zhang\Documents\dsh-workspace\scripts\lit-campus.ps1 -Mode priority` 由 `LitCampusGuard` 每 10 分钟执行一次，固定三件事：

| 出口 | 适配器 | 接口跃点 | 说明 |
|---|---|---|---|
| USB 共享（手机拖线上网） | `以太网 5`（RNDIS） | **5** | 系统默认路由 |
| Wi-Fi 热点 | 内置网卡 `WLAN` | **50** | 第二顺位；外置卡占着校园网 SSID 时，它优先连热点 SSID（`tmp\lit-hotspot.ssid`，默认 `月夜のひみつ回線`） |
| 校园网 | 外置 USB 网卡 `WLAN 6` | **9000** | 永远连 `tjuwlan`，但跃点最高，不会成为默认路由 |

两个随之而来的行为：

- **`8898` 不是常驻的**：只有 `LitCampusOn`（`scripts\campus-on.cmd`，或客户端「重连校园网」按钮）才会把代理起起来；`LitCampusOff` 只停代理，不动上面这三条跃点。
- **热点不可达时**：内置网卡保持当前 SSID（通常是 `tjuwlan`），日志写 `internal WLAN did not move to '<ssid>'`；一旦热点重新广播，下一次 guard 会把它切过去。USB 共享掉线时，默认路由按 50 → 9000 顺位落到内置 Wi-Fi，再落到外置校园网卡。

手动查看：`powershell -File scripts\lit-campus.ps1 -Mode status`；日志 `tmp\lit-campus.log`。

## 4.5 双引擎批量（run.json + 桌面胶囊）

```powershell
python tools\doctor.py
python tools\tju_batch.py --in items.json --out tmp\batch --engine auto
python tools\tju_batch.py --in items.json --out tmp\batch --engine auto --resume
```

- 输入为 `[{"channel":"Nature","doi":"10.1038/nature14539"}, ...]`，可给正式发表页 URL。DOI 去前缀和大小写后去重。
- `--engine auto` 默认按 [渠道表](CHANNELS.md#每日-18-家的自动分流) 分派。`--engine lane` 固定车道，兼容 `lanes`。`--engine school` 固定学校后端。
- 所有批次先用 curl 显式经 8898 核对校园出口，并要求 HTTP 200、`202.113.*`、`AS4538`。用到 Edge 才检查车道，学校后端还须核对 `network_proxy=http://127.0.0.1:8898`。运行记录保存这两类门禁证据。补跑可能新增一种门禁，必须在该引擎发请求前通过。
- 每个渠道累计最多两次，由调度器维护计数。一篇提交到一个引擎计一次。车道出现人工验证或登录就停手。普通 403 保留原码。原路线为 school 且状态为 verified 或 partial 的渠道，强制走 lane 后若找不到全文且返回 `egress_blocked`、`cloudflare`、`landing_blocked`、`browser-http-403`、`http-403` 或 `403`，允许回退到 school 一次。manual 渠道只跑一次。单篇截止由 `--item-timeout` 控制，默认 240 秒。
- `<out>/run.json` 原子更新，包含最终 `engine`、逐次 `attempts`、无临时签名的 `evidenceUrl` 和顶层 `engine_mix`。每批结束在 `<out>/index.jsonl` 追加一条记录。胶囊默认沿用 PaperSearch 原有窗口，由调度器统一更新。可用 `--capsule off` 关闭。
- `--resume` 只复用同目录、同名单且 PDF 仍通过头尾验证的成功项。跳过项沿用原尝试记录，失败项也保留已用次数。`--force-route ACS=lane` 仅供测试分流和切换，站点的实际响应决定是否切换。
- 验收回退时核对两条尝试和学校后端的 `schoolRun`。第二次实际执行 school 并记录结果即通过机制验收，论文是否取得仍按最终尝试和 PDF 校验判定。
- 退出码仍为 `0` 全成功，`1` 有失败，`2` 门禁失败（`egress-not-campus`）。

尝试记录保留原始码，`tools/failure_map.py` 另写汇总类别。PaperSearch 的 `browser_operation_timeout`、`download_timeout`、`page_not_saved` 归入 `timeout`。待人工表引用 `humanAction`，说明可以在 PaperSearch 下载窗口调大「其他页面等待时间」后使用「接着下」重试。口径见 [`FAILURES.md`](FAILURES.md)。

### 单独调用学校后端

```powershell
python tools\pick_candidates.py --route school --per-channel 1 --out tmp\candidates.json
python tools\ps_fetch.py --cand tmp\candidates.json --limit 10 --out tmp\ps-run
python tools\ps_fetch.py --dois 10.1021/acsami.6c18603 --out tmp\ps-run --zotero
```

- 候选默认只取 `route=school` 且 `status in {verified,partial}`。`--statuses` 可放宽，`--limit` 控制篇数。
- 独立入口也走批量调度器的学校门禁和记录格式。`--dry-run` 只写参数供核对。
- PaperSearch 仍是外部依赖，版本须为 0.9.3 或更高。学校引擎提交 `entitled_only` 和 `pdf`，从独立运行日志按 DOI 读回每篇结果。调度器记录尝试和失败码。PaperSearch 报 `challenge_manual_wait` 或 `needs-login` 时，该篇列入待人工。后端有可核验的自动验证成功事件时，尝试记录附 `captcha_solved`。独立 `ps_fetch.py` 默认使用共享胶囊。

## 4.6 顺手落进 Zotero（可选）

```powershell
python tools\tju_batch.py --in items.json --out tmp\batch --zotero --zotero-dry     # 先演练
python tools\tju_batch.py --in items.json --out tmp\batch --zotero                 # 建条目 + 附 PDF
python tools\tju_batch.py --in items.json --out tmp\batch --zotero --zotero-collection "每日文献精选"
```

前置（Zotero 10+ 正在运行、高级里允许其他应用通讯、首次写入弹窗选「始终允许」、`paper-search zotero allow`）与错误码见 [`ZOTERO.md`](ZOTERO.md)。Zotero 失败只写 `items[i].zotero.ok=false`，不影响下载与退出码。

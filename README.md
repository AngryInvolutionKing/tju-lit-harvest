# TJU 校园网文献抓取工具（Campus-IP Literature Harvester）

把「GPT / Codex / 任意自动化」变成能用学校订阅身份下 PDF 的助手：一个绑定校园网源地址的本地代理，加一套「浏览器取字节 → 本地 sink 落盘 → 逐渠道证据」的流水线。

> Campus-IP pinned egress proxy + browser-driven PDF capture for IP-authenticated institutional access.
> Built for Tianjin University (TJU) `tjuwlan`, adaptable to any university that authorizes by campus IP.

---

## 你先要做的三件事（第 1 件可省）

其余所有步骤（装依赖、导 Wi-Fi 配置、起代理、起浏览器、跑渠道、建计划任务、汇总证据）都可以交给 AI，按 [`docs/RUNBOOK.md`](docs/RUNBOOK.md) 执行。下面三件必须由人完成：

### 1.（可选）第二块 Wi-Fi 网卡

**不买也能用。** 三种做法任选：

| 做法 | 需要买网卡 | 代价 |
|---|---|---|
| **A. 单网卡 + USB 共享**（本仓库默认思路） | 否 | 手机必须用**数据线**做 USB 网络共享，Wi-Fi 留给 `tjuwlan`；要走第 3 步的跃点设置 |
| **B. 第二块网卡**（我这台机器的做法） | 是（¥29–37 的 Type-C AC650 够用） | 热点可以是 Wi-Fi，不必插线；两块网卡分别连，互不打扰 |
| **C. 什么都不改** | 否 | 接受校园网作为默认出口：慢、有限流，部分站点还会时不稳；本地代理仍指向 8898 |

A 和 B 的本质一样：**让默认路由留在热点，另外给校园网一条绑源地址（`172.18.*`）的本地代理 `127.0.0.1:8898`**。B 只是把“另一块网卡”变成物理隔离，省掉第 3 步的跃点设置。

选网卡的话，只要满足：双频、免驱、支持 WPA2-Enterprise。本机用的是 Type-C AC650（RTL8821CU，¥29–37），给 8898 当出口完全够用；具体推荐与避坑见 [`docs/SETUP.md`](docs/SETUP.md)。

### 2. 用学号 + 密码过一次校园门户（每块新网卡只需一次）

校园网按 **IP + MAC** 授权。新网卡的 MAC 没有授权记录时，所有 HTTPS 都会被劫持到 `http://202.113.9.18/index_19.html?sip=<你的172.18地址>`，看起来像「不支持安全连接」。

这一步需要你亲自输入学号和密码（密码不该交给任何自动化）；AI 可以负责把带代理和证书参数的 Edge 窗口打到你面前、并把地址填好。完整流程与报错处理见 [`docs/SETUP.md`](docs/SETUP.md) 的「二、门户登录流程」。

**拔插网卡要重新验证吗？** 一般不用。实测断开重连、甚至强制 DHCP release 之后，网关仍按 MAC 把同一个地址（`172.18.31.32`）发回来，出口还是 `202.113.185.35`。只有这几种情况要重登：分配到的地址不在 `172.18.*`、租约过期被换网段、或者页面又跳回 `202.113.9.18`（那时重跑一次 `scripts/campus-egress-on.ps1` 就能看出来）。

### 3. 允许一次管理员操作（改接口跃点）

把「USB 共享/热点」的接口跃点设为 5、校园网卡设为 55，让默认出口留在热点。

不改的话，校园网一连上就会抢走默认路由，GPT 和浏览器也走校园网（慢且不稳）。这一步要一次 UAC 确认，之后长期有效。走做法 A（单网卡）时这一步是**必须**的；走做法 B 时建议做，不做也能跑，只是默认出口会跟着先连上的那块走。

> 做完这三件，环境就绪。验证标准：`curl -x http://127.0.0.1:8898 https://ipinfo.io/json` 同时出现 `202.113.` 与 `AS4538`，而直连仍返回运营商 IP。
>
> **注意**：这条 curl 只能证明「代理本身是校园出口」，不能证明「你的浏览器用了这个代理」。跑渠道前必须再在**浏览器里**验证一次（见下一节）。

---

## 交给 AI

把 [`examples/prompt.md`](examples/prompt.md) 整段贴给支持终端/浏览器的 AI（Codex、DSH 等），它会：

1. 按 [`docs/RUNBOOK.md`](docs/RUNBOOK.md) 做出口门禁（不是校园出口就中止，绝不退回公开镜像）；
2. 起 sink 与抓取用 Edge；
3. 逐渠道取字节，按 `site | status | bytes | %PDF-` 输出证据；
4. 只把完整文件记为 `ok`，遇验证码/403 记录后停手。

依赖只有 Python 的 `playwright`（`pip install playwright`，**不需要** `playwright install`——脚本用 `connect_over_cdp` 直接接管已经开着的 Edge）。

> 每日 10 篇双引擎版提示词（两层门禁、18 家轮换游标、主文甄别与归档）见 [`examples/CODEX-PROMPT-daily-10.md`](examples/CODEX-PROMPT-daily-10.md)。路径与适配器名按机器替换。

批量命令为 `python tools/tju_batch.py --engine auto --in items.json --out tmp/batch`。隐藏参数 `--force-route CHANNEL=lane|school` 仅供测试覆盖分流。对于原路线为 school 且已验证或部分验证的渠道，可强制走一次 lane 检查真实 403 后的回退。校园网门禁照常执行。学校后端要求 PaperSearch 0.9.3 或更高版本。 [运行手册](docs/RUNBOOK.md#单独调用学校后端)

---

## 它解决什么问题

- 校园网按 **IP + MAC** 授权：手机热点做默认出口时，出版商看到的是运营商 IP，订阅全文直接 403 / 人机验证。
- 传统做法是「切默认路由到校园网」，副作用是整机流量都走校园网（GPT 也跟着走，体验差、还容易被墙）。
- 这里的做法：**默认路由留给手机热点，只有文献流量绑到校园网网卡**。浏览器与 curl 走 `127.0.0.1:8898`，代理内部用 `IP_UNICAST_IF` + `bind(172.18.x)` 强制从校园网出去。
- 出版商页面大量用 Cloudflare / JS 按钮 / 签名 URL 藏 PDF，纯 curl 拿不到。所以取字节走**真实 Edge**（CDP 驱动），页面内 `fetch` 后 POST 到本地 sink 直接落盘，绕开 base64 分块与 CORS。

## 架构

```
                    ┌─────────────────────────────┐
  Edge 9326/9327/9328│  --proxy-server=127.0.0.1:8898│
  (CDP 驱动)          └──────────────┬──────────────┘
                                     │
   curl -x 127.0.0.1:8898 ───────────┤
                                     ▼
                       ┌───────────────────────────┐
                       │ campus_egress.py  :8898    │
                       │ IP_UNICAST_IF + bind      │
                       └─────────────┬─────────────┘
                                     │  172.18.x（校园网网卡）
                                     ▼
                        出版商 / 数据库（看到校园 IP）
                                     │
                                     │ 页面内 fetch → POST /save
                                     ▼
                       ┌───────────────────────────┐
                       │ pdf_sink.mjs  :8899        │
                       │ 校验 %PDF- 后写盘          │
                       └───────────────────────────┘
```

## 渠道实测（2026-12-11，天津大学订阅）

**29 个渠道里 20 个能拿到完整字节**（含 2 个开放渠道）。RSC 需现场人工登录且服务端会话只有约 25 分钟，**已从无人值守清单剔除**（记 `needs-login`）。逐条取法与失败码见 [`docs/CHANNELS.md`](docs/CHANNELS.md)。

2026-12-13 用 PaperSearch 学校后端复核后，渠道总账扩到 **33 家：25 家已验证能取订阅独占全文**（含 8 家 Cloudflare 站，并行 40 篇过 36 篇），5 家未证、3 家未通。两种取法与总账见 [`docs/CHANNELS.md` 的「2026-12-13 定稿」](docs/CHANNELS.md#2026-12-13-定稿两种取法与-33-家渠道总账)。

取法在候选端就已分流：`python tools\pick_candidates.py --route school|lane|manual` 按渠道的「该走哪条路」过滤，输出条目自带 `route` 与 `status`，不用再人工挑渠道。`school` = PaperSearch 学校后端（Cloudflare 5 秒盾 / 机构订阅判定），`lane` = 托管 Edge 车道直取，`manual` = 未证或未通、留给人工。

每日精选使用其中 **18 个渠道轮换，目标 10 篇**。arXiv 和 RSS 保留在历史实测表，已停用于每日精选；RSC 不运行。某条路径失败后继续轮换，整轮不足 10 篇时按实收汇报。见 [每日精选执行口径](docs/CHANNELS.md#每日精选执行口径)。

| 渠道 | 取法 | 结果 |
|---|---|---|
| arXiv | curl 直取 | ✅ 5,810,238 B（历史实测；每日禁用） |
| RSS | 直链 PDF | ✅ 35,586,264 B（历史实测；每日禁用） |
| SpringerLink | 详情页 `citation_pdf_url` | ✅ 1,857,050 B |
| IOP | `/article/<DOI>/pdf` | ✅ 3,050,240 B |
| Nature | 文章页 `.pdf` | ✅ 194,047 B |
| ACS | 详情页 `article-pdf` | ✅ 770,210 B |
| Emerald | 详情页 `article-pdf` | ✅ 69,644 B |
| CUP | Cambridge Core 页内 PDF | ✅ 3,314,420 B |
| Science | `/doi/pdf/<DOI>?download=true` | ✅ 883,753 B |
| ACM | `dl.acm.org/doi/pdf/<DOI>` | ✅ 356,807 B |
| APS | `journals.aps.org/<刊>/pdf/<DOI>`（**不要** `link.aps.org`） | ✅ 470,197 B |
| ASCE | 详情页 `citation_pdf_url` | ✅ 1,316,056 B |
| AIAA | `arc.aiaa.org/doi/pdf/<DOI>?download=true` | ✅ 2,720,386 B |
| ASME | `citation_pdf_url` → `/article-pdf/…` | ✅ 3,861,278 B |
| De Gruyter | `/document/doi/<DOI>/pdf` | ✅ 2,214,710 B |
| AIP | `citation_pdf_url` → `/article-pdf/doi/…` | ✅ 3,459,490 B |
| Wiley | `/doi/pdfdirect/<DOI>` | ✅ 629,759 B |
| Karger | `a[href*="article-pdf"]` | ✅ 1,321,471 B |
| IEEE | `stampPDF/getPDF.jsp?tp=&arnumber=<N>` 页内 fetch | ✅ 6,187,721 B |
| ScienceDirect | `pdfft` 302 签名 S3 → 页内 `fetch(location.href)` | ✅ 3,868,470 B |

**仍未纳入无人值守的两类**（与 33 家总账的 `unproven`/`unavailable` 对齐）：人工层 CUP、De Gruyter、JAMA、BMJ、AHA 还缺订阅独占样本；T&F 按篇订阅（`partial`，`?needAccess=true&download=true` 已解决 PDF URL 格式）；SAGE 会重写到 `sage.cnpereading.com` 镜像、NEJM 学校未订。SPIE（Imperva）与 JSTOR（条款页后仍空 body）不在 33 家矩阵内。车道侧另有两个已知限制：RSC 直取要人工登录且会话约 25 分钟（`needs-login`，改走学校后端可 2/2），Optica 只在学校后端路径上需要 YesCaptcha 图片码。

### 为什么「门禁通过」却只拿到 5/18

2026-12-11 有一次真实跑批：`curl -x 127.0.0.1:8898` 门禁 200、出口 `202.113.185.35 / AS4538`，但 18 个渠道只有 5 个成功，失败全是 `403 + Just a moment`、`202 + HTML`、`Checking your browser`。这不是渠道坏了，而是**抓取路径没有走校园出口**：

- 浏览器没带 `--proxy-server=http://127.0.0.1:8898`（走的是热点出口，等于没有机构身份）；
- 或者用 `curl` / `requests` 直接抓落地页（Cloudflare 按 TLS 指纹拦，IP 再干净也 403）；
- 恰好剩下 ScienceDirect、SpringerLink、IOP、Nature、CUP 这 5 家不查身份，所以看起来「部分可用」。

**硬规则**：每轮开始，在**要用的那个浏览器上下文里**执行

```js
await page.evaluate(() => fetch('https://ipinfo.io/json').then(r => r.json()))
```

返回值必须含 `202.113.` 或 `AS4538`，否则整轮中止（记 `egress-not-campus`）。落地页一律用浏览器打开、PDF 用页内 `fetch` 取；**不要用 curl 判断渠道可用性**，也不要拿 curl 的门禁结果替代浏览器侧的出口验证。

### 2026-12-11 轮换复测：三轮 5/18 → 6/18 → 15/18 → 18/18

同一份渠道文档交给 Codex 跑 18 站轮换，三轮分别是 5/18、6/18、15/18。最后的三个失败码都在本机用同一套工具复现为成功：

| 渠道 | 失败码 | 根因 | 复核结果 |
|---|---|---|---:|
| ACM | `captcha` | 挑战被挂住，属于重试，不是渠道失败 | 356,807 B / 18.6 s |
| Karger | `captcha` | 挑战要 **44–45 秒**，正好越过 45 秒判死线 | 1,321,471 B / 44.6 s |
| IEEE | `viewer-only` | 点 PDF 控件只打开 Edge 阅读器；应改走 `stampPDF` 导航抓 body | 6,187,718 B / 30.2 s |

工具侧随之修了两处：`wait_ready()` 不再把「导航后立即读 DOM」的瞬时异常记成 `landing-blocked`；落地页默认等待 45 s → **90 s**（`--wait` 可调）。逐条证据见 [`docs/CHANNELS.md`](docs/CHANNELS.md#2026-12-11-轮换复测codex-三轮最终-1818)。

**落盘前的正文校验**：字节数、`%PDF-`、`%%EOF` 三样都过也可能是**补充材料**。首页文本必须能匹配文章标题（至少前 40 字符）或 DOI；若出现 `Supplementary` / `Supporting Information` / `Supplemental` 而缺正文标题，换下一个候选；确实需要补充材料时另存 `-suppl`，不要与主文混算。

## 工具

| 文件 | 作用 |
|---|---|
| `tools/campus_egress.py` | 校园源地址绑定代理（HTTPS CONNECT + 明文 HTTP，供门户页使用） |
| `tools/pdf_sink.mjs` | 本地落盘 `:8899`，校验 `%PDF-` 后写文件 |
| `tools/cdp_fetch_pdf.mjs` | 裸 CDP：预热落地页 → 页内 fetch → sink |
| `tools/channel_probe{,3}.mjs` | 裸 CDP：逐渠道探测与证据输出 |
| `tools/pw_harvest.py` | Playwright：落地页 → 候选 PDF → 页内 fetch / 下载，支持批量与 `--only`；**`--resume` 跳过 `<outdir>/done.json` 里已成功的站**；落地页被 Cloudflare 挡时记 `egress_blocked` 并提示换车道/走学校后端，`--retries` 重试非挑战的 blocked 页 |
| `tools/pw_patterns.py` | Playwright：显式 URL 模板兜底（Science / IEEE / AIP / Wiley / T&F 的 `?needAccess=true&download=true`；Karger 改走文内 `article-pdf`） |
| `tools/pw_interact.py` | Playwright：点按钮、接受条款、等 Cloudflare、接 `download` 事件 |
| `tools/pw_retry.py` | 单站重试样板（改 URL 即用） |
| `tools/session_snapshot.py` | 保存 / 注入机构登录态 cookie（含 `expires=-1` 的 session cookie） |
| `tools/mcp_server.py` | **MCP server（stdio）**：`check_egress` / `fetch_pdf` / `restore_session` / `list_channels`，供 Codex、Claude Desktop 等直接调用 |
| `tools/lane_egress.mjs` | **第二层门禁**：在每条托管 Edge 车道里 `fetch(ipinfo.io/json)`，证明浏览器本身走校园出口 |
| `tools/pick_candidates.py` | 33 家渠道候选：Crossref → 排除 correction/Reply/CONTRIBUTORS/News → 页跨度 ≥4 → OpenAlex 付费 → 去重；每条带 `route`（school/lane/manual）与 `status`（verified/partial/unproven/unavailable），`--route` 按取法过滤 |
| `tools/tju_batch.py` | **双引擎批量**。默认 `--engine auto`，按渠道选三车道或 PaperSearch 学校后端。每批统一输出 `run.json`、`index.jsonl` 和一个胶囊进度。指定 `lane` 或 `school` 固定引擎。 |
| `tools/capsule_ps.py` | **进度面板**：把 `run.json` 翻译成 PaperSearch 胶囊读取的 `current.json`，并拉起它自己的胶囊窗口（`--capsule paper-search`，默认；`off` 关闭）——窗口本体是 PaperSearch 的，这里不复制不改 |
| `tools/doctor.py` | **环境体检**：Python / Playwright / Node / 8898 / 出口 IP / 三条车道 / 登录态；`--full` 再用页内 fetch 验每条车道 |
| `tools/failure_map.py` | 失败码分类（与 `docs/FAILURES.md` 同源）。匹配时将 `_` 归一成 `-`，保留尝试中的原始码，单独汇总 `timeout`。 |
| `tools/tju_batch.py --zotero` | 把拿到的 PDF 直接落进本地 Zotero（建条目 + 附 PDF + 可选分类），详见 [`docs/ZOTERO.md`](docs/ZOTERO.md) |
| `tools/ps_fetch.py` | **学校后端适配器**。调用 PaperSearch 的 `download_batch`，按 DOI 回读结果和阶段记录。PaperSearch 报人工验证或登录后保留人工处理状态，主调度器统一管理批次尝试和胶囊进度。 |

## 给 AI 直接调（MCP）

```powershell
# Codex
codex mcp add tju-lit -- python C:\path\to\tju-lit-harvest\tools\mcp_server.py

# Claude Desktop / 其他客户端（JSON）
# {"mcpServers":{"tju-lit":{"command":"python","args":["C:\\path\\to\\tools\\mcp_server.py"]}}}
```

工具语义：

| 工具 | 参数 | 返回 |
|---|---|---|
| `check_egress` | `port`（默认 8898） | `{ok, ip, org, exit}`，`ok` 要求 `202.113.*` 或 `AS4538` |
| `fetch_pdf` | `doi`、`site?`、`port`（默认 9326）、`outdir` | 渠道行 `{site, status, bytes, file, ms}`，`ok` 只给 `%PDF-` 完整文件 |
| `restore_session` | `port`（默认 9327）、`path` | 注入 cookie 的结果 |
| `list_channels` | — | `examples/channels.json` 里的渠道名与数量 |

已实测：`initialize` → `tools/list` → `fetch_pdf(10.1007/s10586-023-04231-3)` 返回 `ok / 1,857,050 B`；`check_egress` 返回 `202.113.185.35 / AS4538`。

## 机构登录态（临时人工，不进无人值守）

RSC 已剔除（`needs-login`）：它的会话是 session cookie，且**服务端约 25 分钟就失效**——cookie 还在，`article-pdf` 也已 403。只有在你需要某一篇 RSC 时，才现场登录一次并立刻取 PDF。JSTOR 这类走 CARSI / 机构登录的站点同理，登录后拿到的是 **session cookie**，浏览器一关就失效。做法：

```powershell
# 1) 人在浏览器里完成一次机构登录（见 docs/SETUP.md）
# 2) 立刻把 cookie 存下来
python tools\session_snapshot.py save --port 9327 --out sessions\rsc.json --domain pubs.rsc.org --domain rsc.org
# 3) 以后每次跑批前注入回去
python tools\session_snapshot.py restore --port 9327 --in sessions\rsc.json
```

`save` 会打印其中哪些是 session cookie。`sessions/` 已在 `.gitignore` 里——**不要把登录态提交到仓库**。

## 文档

| 文档 | 读它的人 | 内容 |
|---|---|---|
| [`docs/TUTORIAL.md`](docs/TUTORIAL.md) | 人 | 从 clone 到抓下第一篇 PDF 的逐步命令与期望输出 |
| [`docs/SETUP.md`](docs/SETUP.md) | 人 | 网卡选型、门户登录、跃点与计划任务清单 |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | AI | 每日流程：预热（出口+浏览器）→ 门禁 → 跑渠道 → 证据 → 收尾 |
| [`docs/CHANNELS.md`](docs/CHANNELS.md) | AI / 人 | 渠道矩阵、APS 刊代码映射、失败码表 |
| [`docs/FAILURES.md`](docs/FAILURES.md) | AI | 失败码映射、超时处理和主文校验 |
| [`docs/ROTATION.md`](docs/ROTATION.md) | AI | 18 家五层分组（车道稳定/车道部分/云防护 8 家/学校后端订阅层/人工层）、`next_channel` 轮换游标、候选筛选规则 |
| [`examples/CODEX-PROMPT-daily-10.md`](examples/CODEX-PROMPT-daily-10.md) | AI | 每日 10 篇双引擎版提示词（门禁、18 家轮换、归档） |

## 配置项

配置集中在 `scripts/config.ps1`，全部可用环境变量覆盖（`LIT_CAMPUS_ADAPTER`、`LIT_CAMPUS_SSID`、`LIT_CAMPUS_SUBNET`、`LIT_CAMPUS_IP`、`LIT_CAMPUS_ASN`、`LIT_PYTHON`、`LIT_EGRESS_PORT`）。默认值即 `tjuwlan` / `172.18.*` / `202.113.` / `AS4538` / `8898`。

## 使用边界

- 只抓**你所在机构确实订阅/授权**的内容；遵守各出版商的使用条款与速率限制。
- 遇人机验证/滑块/Cloudflare 挑战**停手记录**，不做验证码破解或指纹伪装。
- 不要把校园门户账号密码写进仓库；本仓库不含任何凭据。
- 大文件不要走 base64 回传，统一走本地 sink。

## 仓库结构

```
tools/      campus_egress.py · pdf_sink.mjs · cdp_fetch_pdf.mjs · channel_probe{,3}.mjs
scripts/    config.ps1 · start-campus-egress.ps1 · campus-egress-on/off.ps1 · lit-warmup(.ps1|-silent.vbs)
docs/       TUTORIAL.md · SETUP.md · RUNBOOK.md · CHANNELS.md
examples/   channels.json（样本表） · prompt.md（给模型的可粘贴提示词）
```

## License

MIT



## 桌面客户端（可选）

`client/server.py` + `client/index.html` 是一个本地网页客户端，用来手动挑论文、逐个确认后再下载。

```powershell
python client\server.py --port 8897
# 浏览器打开 http://127.0.0.1:8897
```

- 20 个渠道逐个「获取」：用 Crossref 检索候选（可填关键词），每条候选在托管 Edge（9326/9327/9328）里开一个标签页；
- 「置顶」把对应标签页提到前台，「筛掉」关闭该页并从列表移除；
- 勾选后「下载选中」，或直接「批量下载全部」；完成后列表直接显示 ok 与字节数；
- 顶部胶囊显示校园出口（要求 `202.113.*` 且 `AS4538`），不通过时禁用下载，可一键「重连校园网」；
- 列表保存在 `tmp/client/state.json`，重开客户端仍能看到历史条目；标签页已关闭的条目会标为「标签打开失败」，用「重开标签」恢复。


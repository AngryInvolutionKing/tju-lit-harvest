# TJU 校园网文献抓取工具（Campus-IP Literature Harvester）

把「GPT / Codex / 任意自动化」变成能**用学校订阅身份下 PDF** 的助手：一个绑定校园网源地址的本地代理，加一套「浏览器取字节 → 本地 sink 落盘 → 逐渠道证据」的流水线。

> Campus-IP pinned egress proxy + browser-driven PDF capture for IP-authenticated institutional access.
> Built for Tianjin University (TJU) `tjuwlan`, adaptable to any university that authorizes by campus IP.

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

## 组件

| 文件 | 作用 |
|---|---|
| `tools/campus_egress.py` | 本地 HTTP/HTTPS 代理，把上游 socket 钉到指定网卡+源地址；支持 CONNECT 与明文 HTTP（用于校园门户登录页） |
| `tools/pdf_sink.mjs` | 本地落盘服务 `:8899`，浏览器 POST 字节，校验 `%PDF-` 后写文件 |
| `tools/cdp_fetch_pdf.mjs` | 预热落地页 → 页面内 fetch 指定 PDF URL → 走 sink；自带 Cloudflare 挑战等待 |
| `tools/channel_probe.mjs` | 逐渠道探测：落地页 → `citation_pdf_url` / PDF 锚点 → fetch → sink，输出 JSON 证据 |
| `tools/channel_probe3.mjs` | 同上但更宽容：先预热再取 DOM 里的真实 PDF 链接（适用于无静态链接的站点） |
| `scripts/config.ps1` | 配置（全部可被环境变量覆盖） |
| `scripts/start-campus-egress.ps1` | 只绑定、不碰 Wi-Fi 开关（可安全地每 10 分钟跑一次） |
| `scripts/campus-egress-on.ps1` | 按需连校园 SSID + 绑定 + 记录是否抢了默认路由 |
| `scripts/campus-egress-off.ps1` | 停代理；仅在 `connected-by-run` 时断开校园网 |
| `scripts/lit-warmup.ps1` / `-silent.vbs` | 跑批前的预热（建议 02:55 计划任务） |

## 快速开始

**前置**：Windows 10/11、Python 3.10+、Node 20+、Microsoft Edge。

- 第一次用，从 **[docs/TUTORIAL.md](docs/TUTORIAL.md)** 开始（从 clone 到抓下第一篇 PDF，含逐步命令与期望输出）
- 网卡选型、门户登录步骤、跃点与计划任务的完整清单见 **[docs/SETUP.md](docs/SETUP.md)**

```powershell
git clone <this-repo> tju-lit-harvest
cd tju-lit-harvest

# 1) 配置（可跳过，默认值即 tjuwlan / 172.18.* / 202.113. / AS4538）
$env:LIT_CAMPUS_ADAPTER = 'WLAN 6'   # 连校园网的那块网卡

# 2) 拉起浏览器（三车道）与 sink
Start-Process msedge -ArgumentList '--remote-debugging-port=9326','--user-data-dir=%TEMP%\lit-9326','--proxy-server=http://127.0.0.1:8898'
node tools\pdf_sink.mjs 8899 .\out

# 3) 连校园网 + 绑定代理
powershell -File scripts\campus-egress-on.ps1
#   campus=172.18.x.x
#   egress={"ip":"202.113.x.x",...,"org":"AS4538 ..."}   <- 门禁通过
```

**首次使用新网卡**：新 MAC 在校园网里没有授权记录，需要用浏览器打开校园门户登录一次（`http://202.113.9.18/index_19.html?sip=<你的172.18地址>`）。代理已支持明文 HTTP，Edge 加 `--proxy-server=127.0.0.1:8898` 即可打开门户；若门户被浏览器强制升级到 HTTPS，再加 `--ignore-certificate-errors --disable-features=HttpsUpgrades`。

**跑一轮渠道复测**：

```powershell
node tools\channel_probe.mjs --port 9326 --in examples\channels.json --outdir .\out
# 输出 JSON 每行一个渠道：{"site":"Nature","status":"ok","bytes":194047,...}
```

## 出口门禁（硬规则）

任何抓取动作前，`curl -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json` 必须同时命中 `"ip": "202.113.` 与 `AS4538`。

- 502 / 超时**不是**渠道坏了：先跑 `scripts\campus-egress-on.ps1` 自愈，再复测。
- 仍不通过 → 整轮中止并记 `egress-not-campus`，**不要退回公开镜像/arXiv 顶替订阅渠道**。

## 渠道实测（2026-12-11，天津大学订阅）

| 渠道 | 取法 | 结果 |
|---|---|---|
| arXiv | curl 直取 | ✅ 5,810,238 B |
| SpringerLink | 详情页 `citation_pdf_url` | ✅ 1,857,050 B |
| IOP | `/article/<DOI>/pdf` | ✅ 3,050,240 B |
| Nature | 文章页 `.pdf` | ✅ 194,047 B |
| ACS | 详情页 `article-pdf` | ✅ 770,210 B |
| Emerald | 详情页 `article-pdf` | ✅ 69,644 B |
| CUP | Cambridge Core 页内 PDF | ✅ 3,314,420 B |
| Science | `science.org/doi/pdf/<DOI>` | ✅ 883,758 B |
| ACM | `dl.acm.org/doi/pdf/<DOI>` | ✅ 356,807 B |
| APS | `journals.aps.org/<刊>/pdf/<DOI>`（**不要** `link.aps.org`） | ✅ 470,197 B |
| ASCE | 详情页 `citation_pdf_url` | ✅ 1,316,056 B |
| RSS | `roboticsproceedings.org/rss<NN>/p<NN>.pdf` | ✅ 35,586,264 B |

**取不到字节的（页面能开、按钮后面没静态 PDF）**：IEEE、ScienceDirect、JSTOR、OUP、T&F、ASME、De Gruyter、Thieme、Wolters Kluwer、SPIE；**WAF 直接拦**：Wiley、RSC、AIP；**站点验证码**：Optica；**镜像跳转**：SAGE。失败码见 `docs/CHANNELS.md`。

## 配置项

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `LIT_CAMPUS_ADAPTER` | `WLAN` | 连校园网的网卡名（本机是 `WLAN 6`） |
| `LIT_CAMPUS_SSID` | `tjuwlan` | 校园 SSID |
| `LIT_CAMPUS_SUBNET` | `172.18.*` | 校园网段 |
| `LIT_CAMPUS_IP` | `202.113.` | 校园出口 IP 前缀（门禁） |
| `LIT_CAMPUS_ASN` | `AS4538` | 校园 ASN（门禁） |
| `LIT_PYTHON` | `python` | Python 解释器路径 |
| `LIT_EGRESS_PORT` | `8898` | 本地代理端口 |

## 定时跑批（可选）

```powershell
# 02:55 预热：连校园网 + 绑定 8898
schtasks /create /tn LitWarmup /tr "wscript.exe //B \"%CD%\scripts\lit-warmup-silent.vbs\"" /sc daily /st 02:55 /f
```

跑完调用 `scripts\campus-egress-off.ps1`：`coexist`（默认路由仍在热点）状态下只停代理，不会断 Wi-Fi。

## 使用边界

- 只抓**你所在机构确实订阅/授权**的内容；遵守各出版商的使用条款与速率限制。
- 遇人机验证/滑块/Cloudflare 挑战**停手记录**，不做验证码破解或指纹伪装。
- 不要把校园门户账号密码写进仓库；本仓库不含任何凭据。
- 大文件不要走 base64 回传，统一走本地 sink。

## 仓库结构

```
tools/      campus_egress.py · pdf_sink.mjs · cdp_fetch_pdf.mjs · channel_probe{,3}.mjs
scripts/    config.ps1 · start-campus-egress.ps1 · campus-egress-on/off.ps1 · lit-warmup(.ps1|-silent.vbs)
docs/       TUTORIAL.md（从零到第一篇 PDF） · SETUP.md（网卡选型/门户登录/前置配置） · CHANNELS.md（渠道矩阵与失败码） · RUNBOOK.md（每日流程）
examples/   channels.json（样本表） · prompt.md（给模型的可粘贴提示词）
```

## License

MIT

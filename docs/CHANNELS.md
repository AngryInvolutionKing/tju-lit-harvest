# 渠道矩阵与取法（2026-12-13 定稿）

统一前提：所有请求经 `127.0.0.1:8898` 出校园网；浏览器为托管 Edge（各自 `--proxy-server=http://127.0.0.1:8898`），由 Playwright 通过 `connect_over_cdp` 接管。
`ok` 仅指**完整字节 + `%PDF-` + `%%EOF`** 三样齐全。

判定 PDF 的可靠方式：**导航到 PDF URL 后在页面里 `fetch(location.href)` 取 ArrayBuffer**。不要依赖 `page.on('response')` 监听——Edge 内置阅读器会吞掉或改写该响应。

---

## 2026-12-13 定稿：两种取法与 33 家渠道总账

> 下面是取法的当前结论。旧版「车道基线」表保留在下方，作为 2026-12-11 的实测明细与失败码依据。

### 每日 18 家的自动分流

分类以 `tools/pick_candidates.py` 的 `ROUTES` 与 `STATUS` 为准。

| 路线 | 渠道 | 批量行为 |
|---|---|---|
| school | Nature、ACS、Science、APS、ASCE、AIAA、ASME、AIP、Wiley | 日常直接提交学校后端，每篇单独判定。仅原路线为 school 且状态为 verified 或 partial 的渠道在测试性 lane 请求失败后可回退一次，失败码须为 `egress_blocked`、`cloudflare`、`landing_blocked`、`browser-http-403`、`http-403` 或 `403`。 |
| lane | SpringerLink、IOP、Emerald、ACM、Karger、IEEE、ScienceDirect | 走车道，按实际失败码记录。 |
| manual | CUP、De Gruyter | 走一次车道，失败交人工。 |

车道出现人工验证或登录时停手。学校后端沿用已配置的验证行为，报告 `challenge_manual_wait` 或 `needs-login` 时列入待人工。有明确自动验证成功记录时写 `captcha_solved`。普通 HTTP 403 保留真实码，分流规则单独决定是否回退。

2026-12-13 验收：混合批中 ACS、Nature 走 school，SpringerLink、IOP 走 lane，合计 4/4。强制 ACS 的 `10.1021/acsami.6c18603` 走 9328 时，车道返回 `browser-http-403`，第二次实际执行 school（`20261213-183826-46e259`），返回 `browser_operation_timeout`，单篇归 `timeout`，未取得 PDF。同一 DOI 在混合批直接走 school 时取得 3,754,634 字节。

### A. 两种取法（先选路线，再谈渠道）

拿订阅全文有两条互不替代的路线，本仓库都支持：

| 维度 | 路线 1：Playwright 车道直取 | 路线 2：PaperSearch 学校后端 |
|---|---|---|
| 入口 | `tools/pw_harvest.py` / `tools/tju_batch.py`，托管 Edge（`--proxy-server=http://127.0.0.1:8898`），CDP 接管 | `paper-search run download_batch --json-args @args.json`，Patchright 驱动 Chrome，CARSI 机构会话 |
| 身份 | 校园源地址（`172.18.*`，出口 `202.113.*` / AS4538） | 学校已登录会话 + 同一条校园出口（`school/config.json` 里 `network_proxy`） |
| 适合 | 无 Cloudflare / 页面锚点清晰的渠道（SpringerLink、IOP、IEEE、ACM、Karger、ScienceDirect 等） | 带 Cloudflare 5 秒盾的出版社（ACS、Science、ASCE、AIAA、AIP、APS、Wiley、ASME）、需要机构登录态或订阅判定的渠道 |
| 并发 | 3 条车道（9326/9327/9328），每车道一条 Edge | 进程内并行窗口池，上限 `MAX_BROWSER_CONCURRENCY=4`，按「不同出版社 4 家 + 同出版社 1 篇」调度 |
| 验证码 | 遇 `challenge` 停手留给人 | `captcha_service`（YesCaptcha）只在页面真的弹出验证码时接管；`captcha_max_per_run` 默认 20、超时 90 s |

PaperSearch 参数（`args.json`，学校后端）：

```json
{
  "items": [{"doi": "10.1021/acs.nanolett.6c03434", "title": "...", "source": "ACS"}],
  "savePath": "C:\\Users\\zhang\\Documents\\dsh-workspace\\tmp\\cf-lanes\\lanes",
  "folderName": "cf-40",
  "useEntitledAccess": true,
  "useSciHub": false,
  "mode": "entitled_only"
}
```

跑批与复盘：`paper-search run download_batch --json-args '@...args.json'`；进度看桌面胶囊或 `paper-search-school progress`；失败分类用 `paper-search failures --format text` / `paper-search runs`。中断后想续跑，同一批 args 里加 `"resume": "latest"`。仓库里的 `tools/ps_fetch.py` 就是这段的封装（候选来自 `pick_candidates.py --route school`，用法见 [`RUNBOOK.md`](RUNBOOK.md) 4.5 的「学校后端引擎」小节）。

**同一出口、同一天的对照（关键证据）**：2026-12-13 上午，3 条 Edge 车道打 8 家云防护站全部在 1 秒内 403（ACS 844 ms、Science 625 ms、ASCE 281 ms、AIAA 750 ms、AIP 484 ms、APS 640 ms、Wiley 438 ms、ASME 891 ms）；同一时刻 PaperSearch 的 Chrome 新 profile 用同一出口 `202.113.185.104` 并行 40 篇过了 36 篇，每站 4–5 篇、单篇 37–82 秒。**不是 IP 被拉黑，是浏览器指纹与 profile 状态**——车道被 Cloudflare 挂住时，换到路线 2，不必等 IP 冷却。

### B. 33 家渠道总账（25 已验证 / 5 未证 / 3 未通）

渠道总表 = 轮换池 22 家（`tools/pick_candidates.py` 的 `CHANNELS`）+ PaperSearch 28 渠道测试里额外 11 家（Oxford、Thieme、Optica、World Scientific、RSC、AMS、AHA、JAMA、BMJ、SAGE、NEJM）。arXiv / RSS 是开放来源，不计入。

#### 已验证能取订阅独占全文（25 家）

| 渠道 | 取法 | 样本（字节 / DOI） |
|---|---|---|
| ACS | 学校后端，Cloudflare 5 秒盾自动过（约 15 s） | 5/5；5,647,293 B，`10.1021/acsami.6c20460` |
| Science | 学校后端；或车道 `/doi/pdf/<DOI>?download=true` | 5/5；1,881,076 B，`10.1126/science.aeg6262` |
| ASCE | 学校后端，`citation_pdf_url` | 5/5；8,183,884 B，`10.1061/jcemd4.coeng-18147` |
| AIAA | 学校后端，`/doi/pdf/<DOI>?download=true` | 5/5；1,044,079 B，`10.2514/1.j062019` |
| AIP | 学校后端，`citation_pdf_url`；浏览器旧了会掉到 3/5，**重启 Chrome 后 5/5** | 5/5，单篇约 15 s |
| APS | 学校后端；车道走 `journals.aps.org/<刊>/pdf/<DOI>`（**禁用 link.aps.org**） | 5/5；4,253,829 B，`10.1103/1kvc-gt84` |
| Wiley | 学校后端，`/doi/pdfdirect/<DOI>` | 5/5；2,414,403 B，`10.1002/adma.202400342` |
| ASME | 学校后端，`citation_pdf_url` → `/article-pdf/...`；超时串行重试即过 | 5/5 |
| SpringerLink | 车道，`citation_pdf_url` → `/content/pdf/<DOI>.pdf` | 1,857,050 B |
| IOP | 车道，`/article/<DOI>/pdf`，页内 fetch | 3,050,240 B |
| IEEE | 车道，详情页 PDF 控件 → `stampPDF/getPDF.jsp?tp=&arnumber=<N>&ref=` | 6,187,721 B |
| ACM | 车道，`/doi/pdf/<DOI>` 页内 fetch（直接导航 403） | 356,807 B |
| Karger | 车道，`a[href*="article-pdf"]`（**不是** `/doi/pdf/`） | 1,321,471 B |
| ScienceDirect (Elsevier) | 学校后端；车道 `pdfft?md5=…&pid=…` → 302 签名 S3 → 页内 fetch | 18.9 MB 级样本 |
| Oxford (OUP) | 学校后端（`institution_pdf_entitlement` 判定通过） | 2/2 ok，`10.1093/...` |
| Thieme | 学校后端 | 1/1 ok |
| Optica | 学校后端 + YesCaptcha 图片英数字识别 | 2/2 ok，`10.1364/ao.58.008713` 3,339,346 B |
| World Scientific | 学校后端 | 2/2 ok |
| RSC | 学校后端；车道 `needs-login`（会话约 25 分钟失效，已剔除无人值守） | 1/1 ok，`10.1039/d5cc04406d` |
| AMS | 学校后端 | 1/1 ok |
| LWW (Wolters Kluwer) | 学校后端 | 1/1 ok |
| Neurology (AAN) | 学校后端 | 1/1 ok |
| Annual Reviews | 学校后端；车道对该站 403（Cloudflare） | 1/1 ok |
| Emerald | 车道，`article-pdf` | 69,644 B |
| Nature | 学校后端，文章页 `.pdf`，机构会话 `session line: Tianjin University` | 1,661,826 B，`10.1038/s41586-024-07146-0` |

#### 未证（5 家，只有 OA 样本或登录墙）

| 渠道 | 卡点 | 证据 |
|---|---|---|
| CUP | 学校后端进机构登录墙，120 s 超时；车道有 3,314,420 B 的样本但那是 OA 篇 | `10.1017/jfm.2024.827` 登录墙；`10.1017/s1355771826101770` 超时 |
| De Gruyter | 学校登录后仍受限，`学校可能没有订阅这部分内容` | `10.1515/cclm-2026-1794`、`10.1515/ajle-2026-0048` |
| JAMA | 学校后端取不到可用 PDF（`unexplained`） | `10.1001/jama.2024.6542`、`10.1001/jama.2026.24067` |
| BMJ | 出版社机构列表里没有天大（`出版社没开通本校`） | `10.1136/bmj-2026-101732` |
| AHA | 同上 | `10.1161/circulationaha.126.083265` |

#### 未通（3 家）

| 渠道 | 原因 | 备注 |
|---|---|---|
| Taylor & Francis | 取法本身可用：`/doi/pdf/<DOI>?needAccess=true&download=true`（缺 `needAccess=true` 会 403）；页面显示 `Content unavailable within Tianjin University` 是**该篇没订**，记 `subscription-unavailable`，不算取法失败 | 9326 车道对该站是 Cloudflare，换 9327/9328 |
| SAGE | 被重写到 `sage.cnpereading.com`（国内合作镜像），无 PDF 入口；学校后端报 `publisher_unreachable` | 需要单独适配镜像站 |
| NEJM | 学校后端报 `institution_pdf_entitlement_missing`，学校未订全文 | 不属于取法问题 |

### C. 云防护组的专门结论（2026-12-13）

- **过盾方式**：PaperSearch Chrome 新 profile 打开页面后，换页到 Cloudflare 的 `Performing security verification` 中间页，**等约 15 s 自动放行**；不需要人点，也不用 YesCaptcha。40 篇里 36 篇一次过。
- **不稳定的两种形态**：① 单篇 `browser_operation_timeout`（Wiley 76 s、ASME 65 s、AIP 60 s）——串行重试 4/4 过；② 浏览器 profile 用旧后 AIP 成批掉成 3/5——重启 Chrome 即恢复 5/5。遇到整站成批失败先怀疑 profile，不要先怀疑 IP。
- **YesCaptcha 的定位**：只在页面真弹验证码时用。实测唯一触发是 Optica 的图片英数字（`10.1364/...`，2/2，余额 20,400 → 20,398 点，一次 `ImageToTextTaskOcrBase` 扣 2 点）。Cloudflare 5 秒盾不扣点、也不会触发它。
- **并发口径**：4 路是「不同出版社并发、同出版社串行」；`batch_parallel=true`、`batch_parallel_publishers=4`、`batch_parallel_per_publisher=1`。上限由 `engine/batch_common.py` 的 `MAX_BROWSER_CONCURRENCY=4` 硬控，再大需要改代码验证。
- **证据 run**：`20261213-112454-7bf76b`（40 篇云防护）、`20261213-110644-9002fa`（Optica YesCaptcha 2/2）、`20261213-115819-27b861` 与 `20261213-120356-0e4882`（补测 6 家）。

### D. 新增或复核一个渠道的流程

1. **挑候选**：`tools/pick_candidates.py`（Crossref → 排除告示类 → 页跨度 ≥4 → OpenAlex `is_oa=false` → 去重），或用 OpenAlex 按 ISSN 现查。
2. **走路线 2 取全文**：`entitled_only` + `useSciHub:false`，落盘后看 `article_index.csv` 的 `ok`/失败类。
3. **验字节**：文件头 `%PDF-`、文件尾 `%%EOF`、字节数合理（>50 KB，正文 PDF 通常数 MB）。
4. **验正文**：用 `pdfread`/`pdfinfo` 取首页文本，必须能匹配标题前 40 字符或 DOI；命中 `Supplementary`/`Supporting Information` 而正文标题缺失 → 不算 `ok`（见 `docs/FAILURES.md`「正文校验」）。
5. **记证据**：run id、DOI、字节数、失败码；同一渠道至少 2 篇不同文章再标「已验证」。

## 能拿到完整字节（20/29，2026-12-11 车道基线）

| 渠道 | 入口 | 取法 | 实测字节 |
|---|---|---|---:|
| arXiv | `arxiv.org/pdf/<id>` | curl 直取 | 5,810,238 |
| RSS | `roboticsproceedings.org/rss<NN>/p<NN>.pdf` | curl 直取；CGP 跳转 10 s 无响应记 `timeout` | 35,586,264 |
| SpringerLink | `link.springer.com/article/<DOI>` | `citation_pdf_url` → `/content/pdf/<DOI>.pdf` | 1,857,050 |
| IOP | `iopscience.iop.org/article/<DOI>` | `/article/<DOI>/pdf`，页内 fetch | 3,050,240 |
| Nature | `nature.com/articles/<id>` | 文章页 `.pdf` | 194,047 |
| ACS | `pubs.acs.org/doi/<DOI>` | 详情页 `article-pdf` | 770,210 |
| Emerald | `emerald.com/insight/content/doi/<DOI>` | 详情页 `article-pdf` | 69,644 |
| CUP | `cambridge.org/core/...` | Core 文章页 PDF 链接 | 3,314,420 |
| Science | `science.org/doi/<DOI>` | `/doi/pdf/<DOI>?download=true`，先预热落地页 | 883,753 |
| ACM | `dl.acm.org/doi/<DOI>` | `/doi/pdf/<DOI>`，页内 fetch（直接导航会 403） | 356,807 |
| APS | `journals.aps.org/<刊代码>/abstract/<DOI>` | 页内 `a[href*="/pdf/"]` → `journals.aps.org/<刊>/pdf/<DOI>` | 470,197 |
| ASCE | `ascelibrary.org/doi/<DOI>` | `citation_pdf_url` | 1,316,056 |
| AIAA | `arc.aiaa.org/doi/<DOI>` | `/doi/pdf/<DOI>?download=true` | 2,720,386 |
| ASME | `asmedigitalcollection.asme.org/.../article/...` | 文章页 `citation_pdf_url` → `/article-pdf/...` | 3,861,278 |
| De Gruyter | `degruyterbrill.com/document/doi/<DOI>` | `/document/doi/<DOI>/pdf` | 2,214,710 |
| AIP | `pubs.aip.org/<刊>/article/<...>` | 详情页 `citation_pdf_url` → `/aip/<刊>/article-pdf/doi/<DOI>/<id>/<file>.pdf` | 3,459,490 |
| Wiley | `onlinelibrary.wiley.com/doi/<DOI>` | `/doi/pdfdirect/<DOI>` 或 `/doi/pdf/<DOI>?download=true` | 629,759 |
| Karger | `karger.com/<刊>/article/<...>/<slug>` | `a[href*="article-pdf"]`（**不是** `/doi/pdf/`，那个 404） | 1,321,471 |
| IEEE | `ieeexplore.ieee.org/document/<N>` | 详情页 PDF 控件 → `stampPDF/getPDF.jsp?tp=&arnumber=<N>&ref=`，页内 fetch | 6,187,721 |
| ScienceDirect | `sciencedirect.com/science/article/pii/<PII>` | 文章页 `pdfft?md5=…&pid=…` → 302 签名 S3 → **页内 `fetch(location.href)`** | 3,868,470 |

**APS 刊代码映射**：`PhysRevLett→prl`、`PhysRevD→prd`、`PhysRevB→prb`、`PhysRevC→prc`、`PhysRevE→pre`、`PhysRevResearch→prresearch`、`PhysRevApplied→prapplied`、`PRX→prx`、`PRXQuantum→prxquantum`、`PhysRevMaterials→prmaterials`、`PhysRevFluids→prfluids`、`PhysRevAccelBeams→prab`。**禁用 `link.aps.org`**（Cloudflare 挑战域）。

## 仍拿不到（9/29）

| 渠道 | 失败码 | 证据 |
|---|---|---|
| RSC | `needs-login` | **2026-12-11 起从无人值守清单剔除**（用户决定）。会话是 session cookie 且**服务端约 25 分钟即失效**：cookie 还在（`RSCJ_SessionId` / `.AspNet.Cookies`，`expires=-1`），但 `article-pdf` 已 403、文章页不再生成 `silverchair-cdn` 签名链接。需要时由人现场登录（`pubs.rsc.org/institutional-login` → 精确选 `Tianjin University` → `idp.tju.edu.cn`） |
| Optica | `captcha` | 落地页 302 到 `opg.optica.org/captcha/<id>`，站点自建字符验证码 |
| OUP | `captcha` | Cloudflare `Just a moment...`，等 90 s 不放行 |
| Taylor & Francis | `ok`（2026-12-13） | 正确地址是 `/doi/pdf/<DOI>?needAccess=true&download=true`（缺 `needAccess=true` 会 403/空响应）；`/doi/epdf/` 是阅读器不是 PDF。页面出现 `Content unavailable within Tianjin University` 说明**该校未订阅这篇**，记 `subscription-unavailable`，不要记成取法失败。9326 车道对该站是 Cloudflare `Just a moment`，用 9327/9328。实测 379,055 B 与 649,614 B 两篇，`%PDF-`+`%%EOF` 齐全 |
| Thieme | `blocked-unverified` | 三个 PDF URL（http/https、带不带 `www`）都返回 `<!doctype html>` |
| Wolters Kluwer | `ui-only` | 全文页无 PDF 锚点，`expect_download` 30 s 超时 |
| SPIE | `blocked-unverified` | `/doi/pdf/<DOI>` 返回 HTML（Imperva 形态） |
| SAGE | `mirror` | 被重写到 `sage.cnpereading.com`（国内合作镜像），无 PDF 入口 |
| JSTOR | `needs-login` | `/stable/<id>` → `/tc/accept`；点 `OK, proceed` 后 PDF 仍为空 body |

## 2026-12-11 轮换复测（Codex 三轮，最终 18/18）

同一份文档交给 Codex 跑 18 站轮换，三轮分别是 **5/18 → 6/18 → 15/18**，最后 3 个失败码全部关闭：

| 轮次 | 结果 | 归因 |
|---|---|---|
| 第一轮 | 5/18 | 浏览器没走 `8898`，或用 curl/requests 抓落地页；只有不查身份的站成功 |
| 第二轮 | 6/18 | 双层门禁都通过仍失败；实为 `wait_ready()` 把「导航后立即读 DOM」的瞬时异常记成 `landing-blocked`，每站 4–5 秒判死 |
| 第三轮 | 15/18 | 修掉等待 bug 后 `ok=9/12` 累计 15/18；剩 ACM/Karger `captcha`、IEEE `viewer-only` |
| 复核 | 18/18 | 本机用同一套工具复现：ACM 356,807 B / 18.6 s；Karger 1,321,471 B / 44.6 s；IEEE 6,187,718 B / 30.2 s |

三个失败码的关闭证据：

- **Karger `captcha`**：不是拿不到，是挑战要 44–45 秒；`pw_harvest.py` 落地页默认等待已抬到 **90 秒**（`--wait` 可调）。
- **ACM `captcha`**：同一时刻 18.6 秒就过，属于挑战被挂住的**重试**，不是渠道失败。
- **IEEE `viewer-only`**：点 PDF 控件只得到 Edge 内置阅读器；正确路径是导航 `https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=<编号>&ref=` 后抓 Document body（`pw_patterns.py` 的 IEEE 模式）。

### 落盘前的正文校验（2026-12-11）

字节数、`%PDF-`、`%%EOF` 全过也可能是**补充材料**（Codex 本轮在 Science 上踩到过）。落盘后、登记前：

1. 用 `pdfread` 或 `pdfinfo` 取首页文本，必须能匹配文章标题（至少前 40 字符）或 DOI；
2. 首页出现 `Supplementary` / `Supporting Information` / `Supplemental` 而正文标题缺失 → 换下一个候选，不要记 `ok`；
3. 补充材料确实需要时，文件名加 `-suppl` 单独登记，不与主文混算。

## 失败码

| 码 | 含义 | 下一步 |
|---|---|---|
| `ok` | 完整字节 + `%PDF-` + `%%EOF` | 记录字节数与取法 |
| `captcha` | 站点验证码 / 挑战页未过 | 停手，留给人 |
| `needs-login` | 需要机构 SSO / 个人账号 | 先用 CARSI 或站点登录一次，再复用会话 |
| `blocked-unverified` | 返回 HTML 或 WAF 拦截，未能证明渠道可用 | 换取法或确认订阅 |
| `mirror` | 被重写到合作镜像站 | 以镜像站为准，另记 |
| `ui-only` | 只有 UI 按钮，无稳定 URL | 用 Playwright 点击 + `expect_download` |
| `no-bytes` | 请求成功但拿不到 PDF 字节 | 先核对订阅，再换入口 |
| `404` / `timeout` | 路径错 / 超时 | 修正路径或跳过 |
| `egress-not-campus` | 出口不是校园网 | 先修出口，整轮中止 |

## 工具链

- `tools/pw_harvest.py`：三车道批量探测（`--port`、`--in`、`--outdir`），每渠道独立 page，落地页 `wait_until='commit'` 后自等就绪；2026-12-13 起落地页被 Cloudflare 挡时记 `egress_blocked` 并给「换 9327/9328 或走学校后端」提示，`--retries` 可对非挑战的 blocked 页重试。
- `tools/pw_patterns.py`：显式 PDF URL 模板（T&F 的 `needAccess=true&download=true`、APS、IEEE 等；Karger 的 `/doi/pdf/` 已删，改走文内 `article-pdf`）。
- `tools/pw_interact.py`：需要交互的站点（接受条款、等 Cloudflare、`expect_download`）。
- `tools/pw_retry.py`：单站定向重试（Karger 的 `article-pdf` 等）。
- `tools/pick_candidates.py`：33 家渠道候选（Crossref 60 条 → 标题黑名单 → 页跨度 ≥4 → OpenAlex `is_oa=false` → 去重）；`--route school|lane|manual` 按取法过滤，输出条目带 `route` 与 `status`。
- `tools/failure_map.py`：失败码 → 五类映射；`egress_blocked`、`institution_pdf_entitlement_missing`、`browser_operation_timeout`、`landing-blocked` 等已对齐 2026-12-13 实测，键名大小写/下划线不敏感。

## 每日精选执行口径

2026-12-11 计划更新。每日目标是 10 篇通过完整性校验且跨期去重的论文。下表沿用上方实测结论，本次仅更新调度规则。

| 渠道 | 结果 | 字节 | 失败码 | 证据 URL |
|---|---|---:|---|---|
| arXiv | 历史实测成功，每日禁用 | 5,810,238 | — | https://arxiv.org/pdf/ |
| RSS | 历史实测成功，每日禁用 | 35,586,264 | — | https://www.roboticsproceedings.org/ |
| RSC | 排除出每日任务 | — | `needs-login`（历史实测） | https://pubs.rsc.org/institutional-login |

轮换顺序为 SpringerLink、IOP、Nature、ACS、Emerald、CUP、Science、ACM、APS、ASCE、AIAA、ASME、De Gruyter、AIP、Wiley、Karger、IEEE、ScienceDirect。首次接续 ASCE。各站每期优先贡献一篇，满 10 篇停止，下期从最后尝试站的下一站继续。未满时最多走完一轮，按实收记录。arXiv、RSS、RSC 与其他池外来源不补位。

门禁要求代理返回 HTTP 200，且 IP 以 `202.113.` 开头、ASN 为 `AS4538`。MCP 的 `ok` 为辅助字段，缺 HTTP 状态时用代理 curl 核验。首检失败时，以进程内 `LIT_CAMPUS_ADAPTER=WLAN 6` 设置运行一次 `scripts/campus-egress-on.ps1`，然后复验。复验失败则报 `egress-not-campus` 并中止整轮。

每天用新候选和独立输出目录。主路径优先 tju-lit 的 `fetch_pdf`，或用支持 `--in` 的 `tools/pw_harvest.py`。当前 `pw_patterns.py` 与 `pw_interact.py` 带内置历史样本，不能直接作为动态名单的兜底；逐篇核对官方 PDF 入口或正常下载控件。遇验证或登录墙停止该路径，保留失败码、证据 URL 和阻断步骤，并在对话说明。PDF 文件头与末尾需分别通过 `%PDF-` 和 `%%EOF` 校验。


## 2026-12-13 边角料复测：5/11，真因是候选不是权限

用 PaperSearch 引擎（`download_batch`，`entitled_only`、`useSciHub:false`）对 6 家「拿到边角料」的渠道重测，11 条候选：

| 渠道 | 结果 | 字节 | 证据 |
|---|---:|---:|---|
| ACS | 2/2 ok | 5,647,293 / 3,754,634 | `acsami.6c20460`（13 页）、`acsami.6c18603`（10 页） |
| Karger | 1/1 ok | 1,365,460 | `esr/actag009`，Eur Surg Res 2026;67:171–183 |
| Science | 2/2 ok | 1,511,263 / 1,881,076 | `science.aej1866`、`science.aeg6262`，首页均为 `RESEARCH ARTICLES` |
| Annual Reviews | 0/2 | — | 页面可读，未找到 PDF 入口 |
| LWW | 0/2 | — | 页面可读，未找到 PDF 入口 |
| Neurology | 0/2 | — | 一篇停在等待机构登录被跳过，一篇学校无权限 |

失败原因不是权限，而是**候选本身不是研究论文**：命中了 correction、Reply、CONTRIBUTORS、News、Introduction、会议摘要。因此新增两道关：

1. 候选过滤：`tools/pick_candidates.py`（Crossref 60 条 → 排除告示类标题 → 页跨度 ≥4 → OpenAlex `is_oa=false` → 去重）；
2. 正文校验：见 [`docs/FAILURES.md`](FAILURES.md) 的「正文校验」。

### Cloudflare 组再确认（2026-12-13，`egress_blocked`）

复测 6 个此前由 PaperSearch 报 error 的 DOI，全部落在 Cloudflare 的 `Just a moment...` 403 上（`text/html`、约 5.5 KB），不是订阅问题：

| 渠道 | DOI | 落地页 | PDF 端点 |
|---|---|---|---|
| Annual Reviews | `10.1146/annurev-control-041025-020524` | 403 | `/doi/pdf/...` 403 |
| Annual Reviews | `10.1146/annurev-control-022724-013959` | 403 | 同上 |
| Neurology (AAN) | `10.1212/WNL.0000000000218919` | 200 | `/doi/pdf/` 与 `/doi/pdfdirect/` 均 403 |
| Neurology (AAN) | `10.1212/WNL.0000000000218865` | 200 | 同上 |
| LWW (Wolters Kluwer) | `10.1097/PHH.0000000000002307` | 200 | PDF 403 |
| LWW (Wolters Kluwer) | `10.1097/IAE.0000000000005024` | 200 | PDF 403 |

判定口径：这 6 条记 **`egress_blocked`**（`external`），不记 `no_access`、不算渠道不可用。当前出口 `202.113.185.104 / AS4538`；重拨 `WLAN 6` 拿回同一 IP（DHCP 保留租约），说明靠断开重连换 IP 不可行。遇到这一组时：换时段重试或整组跳过，别在同一 IP 上反复撞。

# 渠道矩阵与取法（2026-12-11 全量实测）

统一前提：所有请求经 `127.0.0.1:8898` 出校园网；浏览器为托管 Edge（各自 `--proxy-server=http://127.0.0.1:8898`），由 Playwright 通过 `connect_over_cdp` 接管。
`ok` 仅指**完整字节 + `%PDF-` + `%%EOF`** 三样齐全。

判定 PDF 的可靠方式：**导航到 PDF URL 后在页面里 `fetch(location.href)` 取 ArrayBuffer**。不要依赖 `page.on('response')` 监听——Edge 内置阅读器会吞掉或改写该响应。

## 能拿到完整字节（21/29）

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
| RSC | `pubs.rsc.org/.../articlelanding/...` | **跑批前人工登录**（`pubs.rsc.org/institutional-login` → 精确选 `Tianjin University` → `idp.tju.edu.cn`）；登录后文章页的 PDF 链接指向 `rscj.silverchair-cdn.com/.../d5qo01181g.pdf?Expires=...&Signature=...` 签名 URL，取该签名 URL 即可。登录态是 session cookie（`expires=-1`），且**服务端约 25 分钟即失效**（2026-12-11 实测：cookie 还在但 `article-pdf` 已 403、无签名链接）——`session_snapshot` 只能救浏览器重启，救不了过期，故 RSC 不算无人值守渠道 | 1,812,378 |
| IEEE | `ieeexplore.ieee.org/document/<N>` | 详情页 PDF 控件 → `stampPDF/getPDF.jsp?tp=&arnumber=<N>&ref=`，页内 fetch | 6,187,721 |
| ScienceDirect | `sciencedirect.com/science/article/pii/<PII>` | 文章页 `pdfft?md5=…&pid=…` → 302 签名 S3 → **页内 `fetch(location.href)`** | 3,868,470 |

**APS 刊代码映射**：`PhysRevLett→prl`、`PhysRevD→prd`、`PhysRevB→prb`、`PhysRevC→prc`、`PhysRevE→pre`、`PhysRevResearch→prresearch`、`PhysRevApplied→prapplied`、`PRX→prx`、`PRXQuantum→prxquantum`、`PhysRevMaterials→prmaterials`、`PhysRevFluids→prfluids`、`PhysRevAccelBeams→prab`。**禁用 `link.aps.org`**（Cloudflare 挑战域）。

## 仍拿不到（8/29）

| 渠道 | 失败码 | 证据 |
|---|---|---|
| Optica | `captcha` | 落地页 302 到 `opg.optica.org/captcha/<id>`，站点自建字符验证码 |

| OUP | `captcha` | Cloudflare `Just a moment...`，等 90 s 不放行 |
| Taylor & Francis | `no-bytes` | `/doi/pdf/<DOI>?download=true` 返回空响应；全文页无可点击下载控件 |
| Thieme | `blocked-unverified` | 三个 PDF URL（http/https、带不带 `www`）都返回 `<!doctype html>` |
| Wolters Kluwer | `ui-only` | 全文页无 PDF 锚点，`expect_download` 30 s 超时 |
| SPIE | `blocked-unverified` | `/doi/pdf/<DOI>` 返回 HTML（Imperva 形态） |
| SAGE | `mirror` | 被重写到 `sage.cnpereading.com`（国内合作镜像），无 PDF 入口 |
| JSTOR | `needs-login` | `/stable/<id>` → `/tc/accept`；点 `OK, proceed` 后 PDF 仍为空 body |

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

- `scripts/pw_harvest.py`：三车道批量探测（`--port`、`--in`、`--outdir`），每渠道独立 page，落地页 `wait_until='commit'` 后自等就绪。
- `scripts/pw_patterns.py`：显式 PDF URL 模板（解决「落地页无锚点」的站点）。
- `scripts/pw_interact.py`：需要交互的站点（接受条款、等 Cloudflare、`expect_download`）。
- `scripts/pw_retry.py`：单站定向重试（Karger 的 `article-pdf`、RSC 的下载参数）。


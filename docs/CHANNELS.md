# 渠道矩阵与取法（2026-12-11 实测）

统一前提：所有请求经 `127.0.0.1:8898` 出校园网；浏览器为托管 Edge（各自 `--proxy-server=http://127.0.0.1:8898`）。
`ok` 仅指**完整字节 + `%PDF-` + `%%EOF`** 三样齐全。

## 能拿到完整字节

| 渠道 | 入口 | 取法 | 备注 |
|---|---|---|---|
| arXiv | `arxiv.org/pdf/<id>` | curl 直取 | 开放获取 |
| SpringerLink | `link.springer.com/article/<DOI>` | `citation_pdf_url` → `/content/pdf/<DOI>.pdf` | 开放/订阅均可 |
| IOP | `iopscience.iop.org/article/<DOI>` | `/article/<DOI>/pdf` | 页内 fetch |
| Nature | `nature.com/articles/<id>` | 文章页 `.pdf` 链接 | 订阅按刊核对 |
| ACS | `pubs.acs.org/doi/<DOI>` | 详情页 `article-pdf` | 大文件走流式 |
| Emerald | `emerald.com/insight/content/doi/<DOI>/full/html` | `citation_pdf_url`（`article-pdf` 路径） | |
| CUP | `cambridge.org/core/product/<id>` | Core 文章页 PDF 链接 | |
| Science | `science.org/doi/<DOI>` | `/doi/pdf/<DOI>`（页内 fetch，需预热） | 直连 403 时先预热落地页 |
| ACM | `dl.acm.org/doi/<DOI>` | `/doi/pdf/<DOI>`（页内 fetch） | 直接导航 PDF 会 403 |
| APS | `journals.aps.org/<刊代码>/abstract/<DOI>` | 页内 `a[href*="/pdf/"]` → `journals.aps.org/<刊>/pdf/<DOI>` | **禁用 `link.aps.org`**（Cloudflare 挑战域） |
| ASCE | `ascelibrary.org/doi/<DOI>` | `citation_pdf_url` | |
| Karger | `karger.com/<刊>/article/<...>` | `a[href*="article-pdf"]` | 落地页 `readyState` 常停 `interactive`，别等 `complete` |
| RSS | `roboticsproceedings.org/rss<NN>/p<NN>.pdf` | curl 直取 | CGP 跳转 10 s 无响应就记 `timeout` |

**APS 刊代码映射**：`PhysRevLett→prl`、`PhysRevD→prd`、`PhysRevB→prb`、`PhysRevC→prc`、`PhysRevE→pre`、`PhysRevResearch→prresearch`、`PhysRevApplied→prapplied`、`PRX→prx`、`PRXQuantum→prxquantum`、`PhysRevMaterials→prmaterials`、`PhysRevFluids→prfluids`、`PhysRevAccelBeams→prab`。

## 页面能开、拿不到字节

| 卡点 | 渠道 | 证据形态 |
|---|---|---|
| PDF 在 iframe / JS 控件后 | IEEE、Optica（另有验证码）、SPIE | 详情页 200、无静态 PDF 锚点；点击后无 PDF 响应 |
| 签名 URL + bot token | ScienceDirect | `/pdfft?md5=…` → 302 到 `pdf.sciencedirectassets.com`（5 分钟签名），带 cookie 取回仍 HTML |
| 条款页前置 | JSTOR | `/stable/<id>` → `/tc/accept?origin=…`，仅有 cookie 按钮 |
| 站点验证码 | Optica | 302 到 `opg.optica.org/captcha/...` |
| 明文镜像跳转 | SAGE | 被重写到 `sage.cnpereading.com`，无 PDF 入口 |
| WAF 拦页内 fetch | ACM、Science（部分时段）、Wiley | 页内 fetch 返回 403 或 HTML |
| Cloudflare 挑战不放行 | RSC | 标题停留 `Just a moment...` |
| CORS/跳转丢字节 | AIP | 重定向到 `watermark02.silverchair.com/...token=...` |
| 专利/学位论文 UI | PQDT、知网 | 必须走站内检索 + 按钮，不适用 DOI 直取 |

## 失败码

`captcha` · `browser-http-403` · `http-202` · `viewer-only` · `needs-login` · `subscription-unavailable` · `404` · `timeout` · `no-pdf-entry` · `no-candidate` · `egress-not-campus`

判定纪律：

- curl 403 / 202 / HTML 只代表**这条请求**的结果，不写成「渠道不可用」。
- 浏览器实际取字节也 403 才记 `browser-http-403` 并停止该样本。
- 出口不通过（非 `202.113.` / 非 `AS4538`）时任何失败都不算渠道结论。

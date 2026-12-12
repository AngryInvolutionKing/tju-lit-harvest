# 机构优先取用规则（贴给 Codex / GPT 的提示词片段）

> 目标：**能用天大机构权限拿到的，一篇都不要放过；拿不到的要如实记录、单列待人工，不许拿开放获取版本凑数。**

## 1. 取用优先级（硬性）

1. **A 级 · 机构授权正式版**：经校园出口（`202.113.*` / `AS4538`，`127.0.0.1:8898`）在出版社官方页面取到的正式 PDF。
2. **B 级 · 出版社自己的开放获取版**：同一篇论文在该出版社站点的 OA 正式版（有 DOI、有正式 PDF URL）。
3. **C 级 · 预印本/机构库/第三方镜像**：默认**不用**。只有当我明确说「这篇允许预印本」时才用，且必须标明版本差异。

规则：**A 级能拿到就必须用 A 级**；A 级失败先按第 3 节修，修不好就进「待人工」清单，**不许降级到 C 级补位，也不许用 B 级顶替 A 级**（B 级只在 A 级明确无权限时使用，并在交付里注明「OA 版，非机构授权」）。

## 2. 什么算「拿到」

- 完整字节：`%PDF-` 开头、去掉尾部空白后以 `%%EOF` 结尾；
- `pdfread` 读首页：题名（规范化后前 40 字符连续匹配）或本文 DOI 对得上；
- 首页身份不是 `Supplementary Materials` / `Supporting Information` / `Supplemental` —— 补充材料即使带同一题名与 DOI 也**不算主文**。

三项任一不满足 → 记失败，不进 10 篇，不写入 Obsidian。

## 3. 按渠道的取法（失败时先照这个修，再判定）

| 渠道 | 正规入口 | 取 PDF 的方式 | 常见卡点 |
|---|---|---|---|
| ScienceDirect | `sciencedirect.com/science/article/pii/<PII>` | 点页面上的 **View PDF / Download PDF**（按钮或链接），等导航到 `/pdfft?md5=…` 或 `pdf.sciencedirectassets.com/…/main.pdf?X-Amz-…`（签名 URL，**300 秒过期**），在该 PDF 页执行 `fetch(location.href)` 取字节 | ① 页面**没有静态 PDF 链接**，只按锚点扫描必然得 `no-pdf-entry`；② 直接猜 `/doi/pdf/` 会 403；③ 用 `ctx.request` 会走热点出口（AS38019），必须用页面内 fetch |
| IEEE | `ieeexplore.ieee.org/document/<arnumber>` | 从正式条目核实 arnumber → 导航 `https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=<编号>&ref=` → 读该导航的 PDF 响应体 | 页面只显示阅读器不算成功 |
| APS | `journals.aps.org/<刊>/abstract/<DOI>` | 页内 `citation_pdf_url` 或 `a[href*="/pdf/"]` | 不要用 `link.aps.org`（Cloudflare 403） |
| Wiley | `onlinelibrary.wiley.com/doi/<DOI>` | `pdfdirect` 或页面 PDF 链接 | `/doi/pdf/` 可能返回 HTML |
| Karger | `karger.com/<刊>/article/<卷>/<期>/<页>/<id>` | 页内 `article-pdf` 链接 | `/doi/pdf/` 对 Karger 是 404；落地页 `readyState` 常停在 `interactive`，别等 `complete` |
| ACM / Science | `dl.acm.org/doi/<DOI>` / `science.org/doi/<DOI>` | 先落地页等挑战过（≤90 s），再页内 fetch `/doi/pdf/<DOI>?download=true` | 过早请求会 403 |
| AIP | `pubs.aip.org/…/article-pdf/…` | 跟随 `watermark02.silverchair.com/...token=...` 后页内 fetch | token 短时有效 |

统一原则：**落地页用 `--wait 90`**；导航初期的「Execution context was destroyed」「空标题」要等稳定后重读，不能拿早到的 403 当结论。

## 4. 失败码与停止条件

| 码 | 含义 | 之后做什么 |
|---|---|---|
| `captcha` | 明确验证码 / 人机验证 | 立即停，记 URL + 截图，交人工；**不重试** |
| `needs-login` | 机构登录态缺失 | 记下，交人工过一次 CARSI / 校园门户 |
| `subscription-unavailable` | 天大无该刊权限 | 记下，换同主题其他论文 |
| `no-pdf-entry` | 解析不到入口 | **先按第 3 节的手动点击流试一次**，仍无才记此码 |
| `viewer-only` | 只有阅读器/预览 | 换官方直链；仍不行记此码 |
| `browser-http-403` | 浏览器取字节被拒 | 记 HTTP 状态与内容类型，同一 URL 不重试超过 1 次 |
| `timeout` | 超时 | 单站最多 2 次，第二次仍超时即放弃该站 |

每站最多 2 次尝试；失败必须留下：最终 URL、HTTP 状态、`content-type`、页面可见文字前 200 字、耗时。

## 5. 交付时的「待人工」清单

失败论文**不静默丢弃**，在交付里单列一张表：

```
| 论文（DOI / 题名） | 渠道 | 卡在哪一步 | 需要的动作 |
| 10.1016/j.robot.2026.104xxx | ScienceDirect | 点 View PDF 后 403（浏览器直取） | 我用校园门户登录后重跑 |
```

我会手动登录校园网/CARSI 后让你重跑这一条，**不要自己想办法绕过**（不改 UA、不试镜像、不试 Sci-Hub、不用 VPN）。

## 6. 门禁（每次跑批开头，必做）

```powershell
curl.exe -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json
# 必须 HTTP 200 且 ip 以 202.113. 开头、org 含 AS4538
```

不通过 → `powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\zhang\Documents\dsh-workspace\scripts\campus-egress-on.ps1` 后复测一次；仍不通过 → **整期中止**，结论写 `egress-not-campus`，不许改走热点、公网直连、镜像或 OA 站点补位。

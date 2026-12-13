# 失败码与判定纪律

每个渠道的失败都必须落到一个 code 上，并记录 DOI、渠道、尝试序号、停在哪一步、HTTP 状态或页面提示、证据 URL。
细码保留，同时映射到粗类，便于按类聚合。等待超时单独归为 `timeout`。

## 细码 → 粗类

| code | 触发条件 | 粗类 |
|---|---|---|
| `captcha` | 页面出现 CAPTCHA / 滑块 / 明确人机验证 | 要你处理 |
| `needs-login` | 要求个人账号、校园门户、机构 SSO | 要你处理 |
| `egress-not-campus` | 两层门禁不通过 | 外部原因 |
| `egress-blocked` / `cf_challenge` | Cloudflare 403 + `Just a moment` / `Checking your browser` | 外部原因 |
| `publisher_unreachable` | `chrome-error://chromewebdata/`、连接被重置 | 外部原因 |
| `subscription-unavailable` | 页面明确写「Content unavailable within <学校>」「not available within」 | 没权限 |
| `entitlement_missing` | 有权限入口但下载阶段 403/404（非 Cloudflare） | 没权限 |
| `no-pdf-entry` / `no-pdf-link` | 落地页可读，但页面没有 PDF 入口 | 待适配 |
| `viewer-only` | 只有阅读器，拿不到完整字节 | 待适配 |
| `http-404` | PDF 地址 404，落地页正常 | 待适配 |
| `timeout` | 等待窗口内没就绪（默认 90 s） | 等待超时 |
| `browser_operation_timeout` / `download_timeout` / `page_not_saved` | PaperSearch 页面处理、下载等待超时或页面未保存 | 等待超时 |
| `fetch-error` / `error` | 页内 fetch 抛错，原因不明 | 原因不明 |

## 判定纪律

PaperSearch 的上述原始码保留在尝试记录里。待人工表说明，可在下载窗口调大「其他页面等待时间」后使用「接着下」重试，遵守该期的尝试上限。

1. **缺 PDF、超时、报错都不能反推为「没权限」**——只有页面自己写明没权限，才算 `no_access`。
2. 同一渠道在两个出口下结果不同时，只记录差异并注明出口，不把「非校园出口的 403」写成渠道不可用。
3. 站点验证码记 `captcha` 后**停手**，不重试、不绕过。
4. 每站每期最多两次尝试；`captcha` 与 `needs-login` 不计入重试次数。
5. 出口不合格（门禁失败）时整轮中止，只记 `egress-not-campus`，不逐站记失败。
6. 不重试同一 URL 超过一次；换入口（例如 APS 从 `link.aps.org` 改为 `journals.aps.org`）算新的尝试。

## 正文校验（落盘前）

拿到字节不等于拿到主文。以下任一情况**不算 ok**：

- 首页文本既不含规范化题名前 40 字符，也不含本文 DOI；
- 首页身份是 `Supplementary` / `Supporting Information` / `Supplemental`，或明显是补充材料；
- 首页是 correction / erratum / Reply / Comment / CONTRIBUTORS / News / Introduction / book review / 会议摘要；
- 页数 < 2，或首页为空白 / 纯插图。

补充材料可以另存为 `<name>-suppl.pdf`，但不得计入当日成功数。

## 代码版

`tools/failure_map.py` 是本文的代码版本（`classify(code)` / `label(cls)` / `counts_by_class(items)`），
`tools/tju_batch.py` 写台账时直接调它；改映射只改这一处，文档与代码不再各写一份。

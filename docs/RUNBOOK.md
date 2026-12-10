# 每日流程（RUNBOOK）

## 0. 一次性准备

- 一块能连校园网的网卡（`LIT_CAMPUS_ADAPTER`），以及一个能上网的默认出口（手机 USB 共享 / 热点）。
- 该网卡首次接校园网时，新 MAC 需要在校园门户登录一次（见 README「首次使用新网卡」）。
- Python 3.10+、Node 20+、Edge。

## 1. 跑批前（02:55 预热）

```powershell
schtasks /run /tn LitWarmup          # 或手动：powershell -File scripts\lit-warmup.ps1
Get-Content tmp\lit-warmup.log -Tail 3
```

日志出现 `warmup OK` + `202.113.x` 即可。

## 2. 门禁（每次跑批都做）

```powershell
netsh wlan show interfaces                                  # SSID = tjuwlan, State = connected
curl -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json
# 必须同时出现 "ip": "202.113. 与 AS4538
```

不通过 → `powershell -File scripts\campus-egress-on.ps1`，再复测；仍不通过 → **中止**，记录 `egress-not-campus`，不许换公开来源顶替。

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
| 大文件很慢 | 不要 base64 回传，统一 sink |

## 机构登录态（RSC / CARSI）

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

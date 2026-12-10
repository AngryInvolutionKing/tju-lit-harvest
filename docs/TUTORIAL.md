# 使用教程：从下载到抓下第一篇 PDF

面向第一次拿到这个仓库的人。全程复制粘贴即可，预计 20–30 分钟（首次要过一次校园门户）。
只想要「最快跑通」的，直接看第 6 节。

---

## 0. 你需要

| 项 | 要求 |
|---|---|
| 系统 | Windows 10 / 11（脚本是 PowerShell + Edge CDP） |
| 网络 | 一块能连校园 Wi-Fi（如 `tjuwlan`）的无线网卡；另有一个能上网的默认出口（手机 USB 共享 / 热点均可） |
| 软件 | Python 3.10+、Node.js 20+、Microsoft Edge（系统自带） |
| 权限 | 普通用户即可；只有改接口跃点需要一次管理员 |

> 只有一块网卡也能跑：把默认出口换成手机热点时，校园网就断了。本文假设你有第二块网卡（内置 Wi-Fi 连热点 + USB 网卡连校园网），这也是推荐姿势。

## 1. 下载

```powershell
git clone https://github.com/AngryInvolutionKing/tju-lit-harvest.git
cd tju-lit-harvest
```

没有 git 就点仓库页 **Code → Download ZIP**，解压后进目录。

确认目录结构：

```powershell
Get-ChildItem -Name
# tools  scripts  docs  examples  README.md  LICENSE
```

## 2. 检查环境

```powershell
python --version     # 3.10+
node --version       # v20+
```

没有的话：`winget install Python.Python.3.12`、`winget install OpenJS.NodeJS.LTS`，装完重开终端。

本项目**没有 npm 依赖**，不需要 `npm install`；Python 只用标准库。

## 3. 连上校园 Wi-Fi

先看清网卡名：

```powershell
Get-NetAdapter | Where-Object Status -eq 'Up' | Select-Object Name,InterfaceIndex,LinkSpeed
```

假设连校园网的那块叫 `WLAN 6`，把它写进环境变量（只对当前用户生效）：

```powershell
setx LIT_CAMPUS_ADAPTER "WLAN 6"
setx LIT_PYTHON "C:\Program Files\Python312\python.exe"
```

> 网卡名在换 USB 口、禁用/启用后可能变成 `WLAN 7`，届时改这两行即可，脚本不用动。

如果你的机器上还没有 `tjuwlan` 的配置，从一台能连的机器导出再导入：

```powershell
# 能连的机器上
netsh wlan export profile name=tjuwlan folder=.\tmp key=clear
# 本机
netsh wlan add profile filename=".\tmp\WLAN-tjuwlan.xml" interface="WLAN 6" user=current
netsh wlan connect name=tjuwlan interface="WLAN 6"
```

连上后确认拿到校园地址：

```powershell
Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias "WLAN 6" | Select-Object IPAddress,PrefixLength
# 期望 IPAddress 形如 172.18.x.x
```

## 4. 过一次校园门户（每块新网卡只需一次）

新网卡的 MAC 在校园网里没有授权记录，此时访问外网会被劫持到门户。

先起代理（门户页面也要经它出去）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\campus-egress-on.ps1
```

期望输出类似：

```
campus=172.18.31.32
started egress if=29 source=172.18.31.32 port=8898
default_via=以太网 5 state=coexist
egress={"ip": "202.113.9.18", ...}
```

> 如果这里 `egress` 显示的是门户地址或 502，说明还没认证——正常，继续下一步。

用浏览器打开门户（把 `<你的172.18地址>` 换成上一步的 `campus=`）：

```powershell
Start-Process msedge -ArgumentList `
  '--remote-debugging-port=9331',
  '--user-data-dir=%LOCALAPPDATA%\Codex\PortalBrowser',
  '--proxy-server=http://127.0.0.1:8898',
  '--ignore-certificate-errors',
  '--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable',
  'http://202.113.9.18/index_19.html?sip=<你的172.18地址>&theme=tju'
```

页面标题应为「登录 | 天津大学 - 校园网用户认证系统」，输入**学号 + 密码**，勾「记住我的登录信息」。

验证认证生效：

```powershell
curl.exe -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json
# 必须同时出现 "ip": "202.113. 与 AS4538
```

> 报 `schannel: SEC_E_UNTRUSTED_ROOT` = 还没认证，回门户；
> Edge 报「不支持安全连接」= 门户是自签证书且浏览器强制 HTTPS，确认上面两个参数都带上了。

**这一步成功后，后面的抓取才能拿到订阅全文。**

## 5. 起 sink 和抓取浏览器

```powershell
# 落盘服务（保持这个窗口）
node tools\pdf_sink.mjs 8899 .\out
# 另开窗口验证
curl.exe -s http://127.0.0.1:8899/ping    # pong
```

起一个抓取用的 Edge：

```powershell
Start-Process msedge -ArgumentList `
  '--remote-debugging-port=9326',
  '--user-data-dir=%TEMP%\lit-9326',
  '--proxy-server=http://127.0.0.1:8898'
curl.exe -s http://127.0.0.1:9326/json/version   # 返回 Browser/...
```

## 6. 抓第一篇（最快跑通）

用 Nature 当样本：

```powershell
node tools\channel_probe.mjs --port 9326 --in examples\channels.json --outdir .\out
```

每行一个渠道的 JSON。看到这样的行就是成功：

```json
{"site":"Nature","status":"ok","stage":"sink","bytes":194047,"pdfUrl":"https://www.nature.com/articles/...pdf"}
```

检查文件：

```powershell
Get-ChildItem .\out\*.pdf | Select-Object Name,Length
# 或者
$b=[IO.File]::ReadAllBytes('.\out\Nature.pdf'); [Text.Encoding]::ASCII.GetString($b[0..4])   # %PDF-
```

> `status` 不是 `ok` 时看第 8 节的失败码；最常见的是 `no-pdf-link`（换 `channel_probe3.mjs` 重试）与 `captcha`（出口 IP 变了，重跑第 4 节的验证）。

## 7. 跑一批渠道

`examples/channels.json` 是样本表，可自己改。一条命令串行跑完：

```powershell
node tools\channel_probe.mjs --port 9326 --in examples\channels.json --outdir .\out
```

想快就开三条车道（三个 Edge，端口 9326/9327/9328，各自 `--proxy-server` 相同）：

```powershell
# 把样本表按 i%3 拆成三份后
node tools\channel_probe.mjs --port 9326 --in lanes\lane1.json --outdir .\out
node tools\channel_probe.mjs --port 9327 --in lanes\lane2.json --outdir .\out
node tools\channel_probe.mjs --port 9328 --in lanes\lane3.json --outdir .\out
```

对「页面能开但没有静态 PDF 链接」的站点，用更宽容的探测：

```powershell
node tools\channel_probe3.mjs --port 9326 --in examples\channels.json --outdir .\out
```

## 8. 看懂结果

| `status` | 含义 | 下一步 |
|---|---|---|
| `ok` | 完整 PDF 已落盘 | 核对 `%PDF-` 与文件大小 |
| `no-pdf-link` / `no-pdf-entry` | 页面没有可解析的 PDF 链接 | 换 `channel_probe3.mjs`；仍不行记 `no-pdf-entry` |
| `captcha` | 站点验证码或 Cloudflare 挑战 | 停手；先确认校园出口，再重试一次 |
| `browser-http-403` | 浏览器取字节被拒 | 记录 URL 与状态码，不反复重试 |
| `http-202` | 站点要求验证/排队（如 IEEE） | 记 `http-202` |
| `viewer-only` | 只有在线阅读器，没有完整文件 | 记 `viewer-only` |
| `timeout` | 落地页或 PDF 超时 | 检查出口与网络，重试一次 |
| `egress-not-campus` | 出口不是 `202.113.` / `AS4538` | 回第 4 节 |

**判定纪律**：curl 的 403/202/HTML 只代表那一条请求，不等于「渠道不可用」；只有完整字节 + `%PDF-` + `%%EOF` 才算 `ok`。

## 9. 每天自动跑（可选）

```powershell
# 02:55 预热：连校园网 + 绑 8898（无窗口）
schtasks /create /tn LitWarmup /tr "wscript.exe //B \"%CD%\scripts\lit-warmup-silent.vbs\"" /sc daily /st 02:55 /f

# 每 10 分钟自愈：只绑定，不碰 Wi-Fi 开关
schtasks /create /tn CampusEgress /tr "powershell -NoProfile -WindowStyle Hidden -File \"%CD%\scripts\start-campus-egress.ps1\"" /sc minute /mo 10 /f

# 跑完收尾（coexist 状态下只停 8898，不断 Wi-Fi）
powershell -File scripts\campus-egress-off.ps1
```

要接 AI 客户端，用 `examples/prompt.md` 里那段提示词，把「门禁 → 取法 → 证据格式 → 收尾」交给模型执行。

## 10. 故障速查

| 现象 | 原因 | 处置 |
|---|---|---|
| `NO_CAMPUS_ADDRESS` | 网卡没连上 / 名字不对 | `netsh wlan connect`；确认 `LIT_CAMPUS_ADAPTER` |
| 8898 起不来 | 端口被占 | `Get-NetTCPConnection -LocalPort 8898`，结束占用进程 |
| 502 Bad Gateway | 校园网掉线或 IP 变了 | 重跑 `campus-egress-on.ps1` |
| 所有站点都 `captcha` | 出口不是校园 IP | 回到第 4 节验证 |
| `fetch failed` / CORS | 页内 fetch 被跨域拦 | 改用「先预热落地页再取」的 `channel_probe3.mjs` |
| PDF 很大很慢 | base64 回传 | 确认走的是 sink（8899）而不是回传 |
| 重启后全失效 | 环境变量只在旧终端生效 | 开新终端，或重设 `setx` |

## 11. 清理

```powershell
powershell -File scripts\campus-egress-off.ps1   # 停 8898
# 停 sink：Ctrl+C
# 删计划任务：
schtasks /delete /tn LitWarmup /f
schtasks /delete /tn CampusEgress /f
```

`out/` 与 `tmp/` 已在 `.gitignore` 里，不会进仓库。

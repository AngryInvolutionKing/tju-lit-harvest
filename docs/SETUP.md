# 部署与使用：网卡选型 · 门户登录 · 前置配置

> 第二块网卡**不是必须的**。三种做法：单网卡 + 手机 USB 共享（默认出口在 USB，Wi-Fi 留给 `tjuwlan`）、第二块网卡（本文档主场景）、或直接把校园网当默认出口（接受慢与限流）。差异见 README「你先要做的三件事」表格。

面向「一台笔记本 + 手机热点作默认出口 + 第二块无线网卡专连校园网」的场景。
本机实测环境：ThinkPad + Intel Wi-Fi 7 BE213（内置，连热点）+ Realtek RTL8811CU USB 网卡（`WLAN 6`，连 `tjuwlan`）。

---

## 一、网卡怎么买

### 结论

| 档位 | 型号/芯片 | 参考价 | 适用 |
|---|---|---|---|
| **首选** | Type-C 双频 AC650（RTL8821CU / RTL8811CU，免驱） | ¥29–37 | 只要给 `8898` 当出口，**完全够用** |
| 进阶 | USB-A AX3000（RTL8832AU / RTL8852AU）+ C→A 转接头 | ¥149 + ¥10 | 想跑满本地 Wi-Fi，但校园网出口仍是瓶颈 |
| 备件 | 同款再买一个 | ¥30 | 放包里备用；**换网卡 = 换 MAC，要重新过门户** |

### 为什么 AC650 就够

- 校园网对单机出口本来就只有 1–6 MB/s，AC650 的 433 Mbps 远高于这个数；
- 这个网卡只承载「文献抓取的代理出口」，不跑视频、不跑下载队列；
- `RTL8821CU` 在 Windows 11 免驱，支持 WPA2-Enterprise（`tjuwlan` 用的就是 PEAP），实测连续跑批不掉线。

### 避坑清单

- **别买 RTL8188 单频 2.4G（¥9.9 那类）**：连 802.1X 的 `tjuwlan` 容易掉线，且 2.4G 在宿舍拥挤。
- **别买「免插卡随身WiFi / 月享 1500G」**：那是插 SIM 卡的 4G 上网卡，不是无线网卡，插上电脑也连不了 `tjuwlan`。
- 标题要同时出现「**无线网卡 / WiFi 适配器 / 免驱**」和「**Type-C 接口**」；图片是「USB 插头 + 小天线」的才是对的。
- 宿舍墙体多、信号弱时，选**带外置天线**的款，或用 USB 延长线把网卡架高；别插在拓展坞/Hub 后面（供电与干扰都差）。

### 淘宝检索词

```
Type-C 无线网卡 双频 免驱        # 原生 C 口，AC650 迷你款
USB 无线网卡 AX3000 免驱        # 要 AX3000 时用这个，注意是 USB-A
```

---

## 二、门户登录流程（新网卡第一次必做）

> **拔插/重连要不要重登？** 一般不用。2026-12-11 实测：断开重连、甚至 `ipconfig /release "WLAN 6"` 之后，网关仍按 MAC 把同一个地址（`172.18.31.32`）发回来，8898 出口仍是 `202.113.185.35 / AS4538`。需要重登的只有：分到的地址不在 `172.18.*`、租约被换网段、或页面又跳回 `202.113.9.18`。判断方法很简单——跑一次 `powershell -File scripts\campus-egress-on.ps1`，它打印的出口不是 `202.113.*` 就要登录。

校园网按 **IP + MAC** 授权。换一块新网卡 = 新 MAC，即使 `tjuwlan` 显示已连接、也拿到了 `172.18.x`，网关仍会把你判为未认证：

```
https://ipinfo.io  →  被劫持到 http://202.113.9.18/index_19.html?sip=<你的172.18地址>
                    →  302 /srun_portal_pc?ac_id=19&sip=...&theme=tju
```

### 步骤

1. **连上校园 SSID**（此时还没认证，属于正常）

   ```powershell
   netsh wlan connect name=tjuwlan interface="WLAN 6"
   # 确认拿到 172.18.x
   Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias "WLAN 6"
   ```

2. **拉起绑定校园网的代理**（门户页面也要经它出去）

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\campus-egress-on.ps1
   ```

3. **用托管 Edge 打开门户**（必须带代理参数；若浏览器强制升级 HTTPS，再加两个参数）

   ```powershell
   Start-Process msedge -ArgumentList `
     '--remote-debugging-port=9331',
     '--user-data-dir=%LOCALAPPDATA%\Codex\PortalBrowser',
     '--proxy-server=http://127.0.0.1:8898',
     '--ignore-certificate-errors',
     '--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable',
     'http://202.113.9.18/index_19.html?sip=<你的172.18地址>&theme=tju'
   ```

   页面标题应为「登录 | 天津大学 - 校园网用户认证系统」，有「用户名 / 密码 / 用户登录 / 记住我的登录信息」。

4. **填学号与密码登录**，勾选「记住我的登录信息」（下次同 MAC 通常免登录）。

5. **验证认证是否生效**

   ```powershell
   curl.exe -s -m 10 -x http://127.0.0.1:8898 https://ipinfo.io/json
   # 必须同时出现 "ip": "202.113. 与 AS4538
   ```

### 常见报错

| 现象 | 原因 | 处置 |
|---|---|---|
| `schannel: SEC_E_UNTRUSTED_ROOT` | 请求被劫持到门户的 HTTPS 页 | 说明未认证，按上面流程过门户 |
| Edge 显示「不支持安全连接」 | 门户证书自签名 + 浏览器强制 HTTPS | 加 `--ignore-certificate-errors` 与 `--disable-features=HttpsUpgrades` |
| 登录后仍 502 / 仍非校园 IP | 代理还绑着上一段网的旧 IP | 重跑 `campus-egress-on.ps1`（会重读 172.18.x） |
| 隔天又要求登录 | MAC 授权过期或换了网段 | 重新过一次门户；固定用同一块网卡可减少次数 |

---

## 三、要提前做好的配置

### 1. 固定网卡名，写进环境变量

```powershell
Get-NetAdapter | Where-Object Status -eq 'Up' | Select-Object Name,InterfaceIndex,LinkSpeed
setx LIT_CAMPUS_ADAPTER "WLAN 6"
setx LIT_PYTHON "C:\Program Files\Python312\python.exe"
```

> 网卡名在「禁用/启用」「换 USB 口」后可能变成 `WLAN 7` 之类，改环境变量即可，不用改脚本。

### 2. 保存校园 Wi-Fi 配置（换机器/重装后免手动）

```powershell
# 在已能连 tjuwlan 的机器上导出（含密码）
netsh wlan export profile name=tjuwlan folder=.\tmp key=clear

# 在新机器/新网卡上导入并连接
netsh wlan add profile filename=".\tmp\WLAN-tjuwlan.xml" interface="WLAN 6" user=current
netsh wlan connect name=tjuwlan interface="WLAN 6"
```

### 3. 接口跃点：让热点保持默认出口

管理员权限一次（`net-campus.ps1 hotspot` 等价操作）：

```powershell
# USB 共享 / 热点网卡 -> 5，校园网卡 -> 55
Set-NetIPInterface -InterfaceAlias "以太网 5" -InterfaceMetric 5
Set-NetIPInterface -InterfaceAlias "WLAN 6"  -InterfaceMetric 55
```

如果不改：校园网卡默认跃点更低时会抢走默认路由，GPT 流量也会走校园网。

### 4. 计划任务

```powershell
# 02:55 预热（连校园网 + 绑 8898）
schtasks /create /tn LitWarmup /tr "wscript.exe //B \"%CD%\scripts\lit-warmup-silent.vbs\"" /sc daily /st 02:55 /f

# 每 10 分钟自愈（只绑定，不碰 Wi-Fi 开关）
schtasks /create /tn CampusEgress /tr "powershell -NoProfile -WindowStyle Hidden -File \"%CD%\scripts\start-campus-egress.ps1\"" /sc minute /mo 10 /f
```

### 5. 浏览器与端口

```powershell
# 三个抓取车道
9326 / 9327 / 9328   各一个 Edge 实例，--proxy-server=http://127.0.0.1:8898
9331                  门户专用实例（额外加 --ignore-certificate-errors）
8898                  校园出口代理（campus_egress.py）
8899                  落盘 sink（pdf_sink.mjs）
```

检查占用：

```powershell
Get-NetTCPConnection -LocalPort 8898,8899,9326,9327,9328 -State Listen -ErrorAction SilentlyContinue |
  Select-Object LocalPort,OwningProcess
```

### 6. 一次性确认

- [ ] `curl -x http://127.0.0.1:8898 https://ipinfo.io/json` 返回 `202.113.` + `AS4538`
- [ ] 同一个 curl 不加代理（直连）返回运营商 IP（说明默认路由没被抢）
- [ ] `curl http://127.0.0.1:8899/ping` 返回 `pong`
- [ ] 三个 CDP 端口都能打开 `http://127.0.0.1:9326/json/version`
- [ ] 跑一个样本渠道（如 Nature）能落出一个 `%PDF-` 文件

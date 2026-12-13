# 渠道分层与轮换

每天只用 18 家渠道，按固定顺序轮换，避免同一批站点反复取、也避免把时间花在当轮注定失败的站点上。这 18 家是**车道轮换基线**；云防护 8 家与订阅层走 PaperSearch 学校后端，不占车道轮换位（见下「五层」表与 `docs/CHANNELS.md`）。

## 18 家渠道（固定顺序）

SpringerLink → IOP → Nature → ACS → Emerald → CUP → Science → ACM → APS → ASCE → AIAA → ASME → De Gruyter → AIP → Wiley → Karger → IEEE → ScienceDirect

arXiv、RSS、RSC **不参与轮换**（前两个是开放渠道，RSC 需要人工登录且会话约 25 分钟失效）。

## 按当轮通过率分五层（2026-12-13 更新）

| 层 | 渠道 | 策略 |
|---|---|---|
| 车道稳定层 | SpringerLink、IOP、ScienceDirect、ACM、IEEE、Karger、Emerald | 车道直取（`pw_harvest.py`），优先取满，当天主力 |
| 车道部分层 | T&F（按篇订阅）、CUP（未证）、De Gruyter（未证）、Nature（付费篇改学校后端） | 车道先试；`Content unavailable within Tianjin University` 记 `subscription-unavailable`，不算取法失败 |
| 云防护 8 家 | ACS、Science、APS、ASCE、AIAA、ASME、AIP、Wiley | **不要走车道**：同一出口下车道 1 秒内 403；改用 PaperSearch 学校后端（`pick_candidates.py --route school` → `download_batch`，`entitled_only`） |
| 学校后端正片层 | Nature、Oxford、Thieme、Optica、World Scientific、RSC、AMS、LWW、Neurology、Annual Reviews | 与云防护同一条 `args.json` 流水线；Optica 只在这条路上需要 YesCaptcha 图片码 |
| 人工层 | CUP、De Gruyter、JAMA、BMJ、AHA（未证）、SAGE（跳镜像）、NEJM（学校未订） | 直接记失败码并留给人工，不重试 |

2026-12-13 实测依据：车道对云防护 8 家全部 <1 s 403（`egress_blocked`），同一出口 PaperSearch 新 Chrome profile 并行 40 篇过 36 篇。所以云防护层**不再做车道探针**，直接切学校后端；车道只负责稳定层与部分层。

`pick_candidates.py` 的 `--route school|lane|manual` 就是这五层在候选端的对应过滤，输出条目带 `route` 与 `status` 字段。

## 轮换游标

状态文件放在库外，默认：

```
C:\Users\zhang\AppData\Local\TJU-Literature\workflow\workflow-state.json
```

```json
{
  "next_channel": "Science",
  "last_run": "2026-12-13",
  "recent": [
    { "date": "2026-12-13", "tried": ["SpringerLink", "IOP", "Nature"], "ok": 3, "failed": [] }
  ]
}
```

规则：

1. 每期从 `next_channel` 开始，按固定顺序往后走；
2. 单站当期目标 1 篇，凑满 10 篇立即停止；
3. 轮完一圈仍不足 10 篇，按实际数量归档并在对话里说明；
4. 下期从「本期最后实际尝试的站点」的下一站开始；
5. 只记录尝试过的站点，跳过（探针判定整组失败）的站点也写进 `tried`；
6. `recent` 只保留最近 8 期，避免状态文件无限增长。

## 候选筛选（比「取到字节」更早的一关）

今天 6 家「边角料」渠道翻车的真因不是权限，而是候选本身不是研究论文：

- 命中 correction / erratum / Reply / Comment / CONTRIBUTORS / News / Introduction / book review；
- 命中会议摘要或 supplement；
- 用前缀猜 DOI 时命中同刊的告示类条目。

筛选顺序：

1. Crossref 取 60 条，`filter=type:journal-article`，按 `published` 倒序；
2. 排除标题黑名单：`correction|erratum|retraction|reply|comment|contributors|in this issue|front matter|book review|news|introduction to the special|editorial`；
3. 优先 `page` 跨度 ≥ 4 页的条目（Crossref 的 `page` 字段，形如 `171-183`）；
4. 用 OpenAlex 查 `is_oa`，只要 `false`（付费文献）；
5. 排除已尝试过的 DOI（含历史复测样本）；
6. 每个渠道最多保留 2 条候选。

`tools/pick_candidates.py` 实现了这套过滤，见该脚本头部说明。

# 落库到 Zotero（可选）

`tools/tju_batch.py --zotero` 会把每篇**拿到 PDF 的**论文直接存进本地 Zotero：建条目、附 PDF、按需放进一个分类。用的是 PaperSearch 的 `zotero_save` 工具，不经过云端，也不需要 Zotero 插件。

## 一、一次性准备

1. **Zotero 10 或更高**并正在运行（本地 API 默认 `http://127.0.0.1:23119`）。
2. Zotero 里开两个开关：
   - 设置 → 高级 → 勾上「允许此计算机上的其他应用程序与 Zotero 通讯」（读取）；
   - 首次写入时 Zotero 会弹窗，选 **「始终允许」**（只选「允许」只管一次，下次还要弹）。
3. 让 PaperSearch 拿到写入授权：

```powershell
paper-search zotero allow
paper-search zotero --format text
```

期望输出（本机 2026-12-13 实测）：

```
Zotero 10.0.10 正在运行
读取：可以
写入：可以（已授权）
我的文库：1072 条，3 个分类
```

`write` 不是 `allowed` 时，先解决这一层再跑批量——否则每篇都会记 `zotero.write_denied`。

## 二、跑批量时落库

```powershell
# 只演练：不写条目，返回「Would save N paper(s)…」
python tools\tju_batch.py --in items.json --out tmp\batch --zotero --zotero-dry

# 真写：建条目 + 附 PDF
python tools\tju_batch.py --in items.json --out tmp\batch --zotero

# 真写并放进指定分类（不存在会自动新建）
python tools\tju_batch.py --in items.json --out tmp\batch --zotero --zotero-collection "每日文献精选"
```

## 三、它到底怎么落

每一篇成功下载后，`tju_batch.py` 调一次：

```
paper-search run zotero_save --json-args '{"papers":[{"doi":"<DOI>","pdf":"<pdfs 目录里的文件>"}],"collection":"<可选>"}'
```

- **一条命令同时建条目和附 PDF**：传的是 `papers[].pdf`，不是只传 `dois`；只传 DOI 时条目会没有附件（本机踩过，`pdf:false`）。
- 去重按 DOI：库里已有该 DOI 时返回 `in_library`，不会建重复条目；已有条目但没 PDF 时记 `add_pdf` 并补附件。
- 只对 `status=ok` 的篇目调用；下载失败、跳过的不落库。

结果写在两处：

| 位置 | 字段 |
|---|---|
| `run.json` → `items[i].zotero` | `{ok, message, counts:{new,add_pdf,has_pdf,add_files,in_library,not_downloaded,papers}}` |
| `run.json` → `zotero` | `{saved, failed}` 汇总 |
| `index.jsonl` 行 | 同样带 `zotero` 汇总 |

**Zotero 出问题不会影响下载结果**：`zotero_save()` 吞掉所有异常，只把 `ok:false` 与 `code` 写进该篇记录，`tju_batch` 的退出码仍由 PDF 下载决定。

## 四、错误码

| code | 含义 / 处理 |
|---|---|
| `zotero_not_running` | Zotero 没开 → 先启动 Zotero |
| `zotero_read_off` | 高级里没勾「允许其他应用程序通讯」 |
| `zotero_too_old` | Zotero < 7，读接口都没有 |
| `zotero_write_needs_10` | 写库要 Zotero 10+ |
| `zotero_write_denied` | 授权被拒或授权过期 → 重跑 `paper-search zotero allow` |
| `zotero_write_once` | 上次只点了「允许」（一次有效）→ 下次会再弹窗 |
| `zotero_write_busy` | Zotero 正在写别的 → 稍后重试 |
| `zotero_no_answer` | Zotero 没响应（卡住/弹窗未处理） |
| `zotero_collection_unknown` | `--zotero-collection` 给的分类路径不对 |
| `cli-missing` | 找不到 `paper-search`：装 PATH 或设 `PAPER_SEARCH_CLI='["node","<repo>\\dist\\cli.js"]'` |

## 五、不要这么做

- **不要传下载目录给 `zotero_save`**（`{"folder": ...}`）：它只认 PaperSearch 自己 `download_batch` 的目录（要有 `_run/` 记录），我们的扁平 `pdfs/` 目录会直接报 `has no download records (_run/)`。
- 不要把 key 或 Zotero 授权文件写进仓库；它们在本机配置文件里（`%USERPROFILE%\.config\paper-search-cli\`）。
- 不要在没跑 `--zotero-dry` 的情况下第一次就往大库里写；先演练看清 `new / in_library` 数量。

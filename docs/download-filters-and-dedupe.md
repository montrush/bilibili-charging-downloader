# 下载筛选、去重与文件名改动说明

> 基于 master 修改
> 实测环境：一个订阅中的充电 UP 主（205 个投稿，其中 90 个充电专属），隔离 venv + 独立配置目录

## 1. 只下载充电专属视频（新增选框）

**问题**：原来的界面没有"只下充电视频"的开关，勾选合集/投稿时会把普通投稿一起排队。

**做法**
- 列表新增「充电」列，逐条标出 `充电专属` / `普通`；列表标题显示「充电专属 N」。
- 下载设置新增复选框「仅下载充电专属视频」：勾上后列表只留充电视频并自动全选，下载按钮数量同步变化。
- 充电标记来源（不额外消耗请求）：
  - 空间投稿列表 `x/space/wbi/arc/search` 每条自带 `is_charging_arc` + `elec_arc_badge="充电专属"` → 整个投稿列表筛选 0 额外请求。
  - 单视频 `x/web-interface/view` 的 `is_upower_exclusive`。
  - 合集/空间合集接口**没有**这个字段 → 勾上开关时按需调 `POST /api/parse/charging` 批量补查（并发 4 + 进程内缓存）。
  - 查不到的视为"未知"，在"仅充电视图"里不下载（宁可少下，不误下普通视频）。
- 后端二次兜底：任务带 `only_charging=True` 时，worker 对每个待下视频再判一次，非充电记入 `skipped(reason=not_charging)`，进度条不会卡住。

## 2. 自动去重（新增选框）

**问题**：同一个合集重复点时会把已下过的视频再下一遍。

**做法**
- 下载设置新增复选框「跳过已下载 (去重)」（默认开启）。worker 下载前先看目标文件夹：
  1. 目录索引清单 `.bili_dl_index.json`（aid → BBDown 真实落盘文件名，下载成功后按"目录差异"学习，不靠猜）；
  2. 文件名解析：新命名 `日期_标题` 与旧的 `标题_日期` 都能拆出（日期, 标题），两边都对上才算同一个；
  3. 长标题截断兜底：归一化标题互为前缀（≥8 字）且日期相同也算。
- 只认 `mp4/mkv/flv/m4v/mov/webm/ts` 且大小 > 0；BBDown 中断留下的 `.part/.tmp/.m4s`、0 字节文件**不算**已下载。
- 命中就记 `skipped(reason=exists, file=...)`，不发下载、不动文件；任务面板显示「跳过 N」。

## 3. 文件名时间在前

- BBDown 文件模板从 `<videoTitle>_<videoDate>` 改为 `<videoDate>_<videoTitle>`：
  `2026-01-28_18-10-58_视频标题.mp4`
- 资源管理器按名称排序即发布顺序；旧文件（标题在前）不影响去重判断（第 2 条兼容两种顺序）。

## 涉及文件

| 文件 | 改动 |
|---|---|
| `server/services/bili_dl.py` | 文件名模板；`is_charging` 字段；`fetch_charging_flags()` 批量查充电（带缓存/限流退避） |
| `server/services/dedupe.py` | **新增**：文件名解析、索引清单、去重匹配 |
| `server/task_manager.py` | 任务带 `only_charging/skip_existing/meta/skipped`；worker 两道闸；跳过计入进度；同目录不同选项不合并 |
| `server/routers/download.py` | 请求新增 `only_charging/skip_existing/meta` |
| `server/routers/parse.py` | 新增 `POST /api/parse/charging` |
| `web/src/pages/DownloadPage.tsx` | 两个复选框、充电列、充电筛选、meta 传递 |
| `web/src/components/TaskDrawer.tsx` | 任务卡片显示「仅充电」「跳过 N」 |

## 测试

```bash
python tests/test_dedupe.py      # 10 项: 命名解析/去重匹配/清单学习
python tests/test_charging.py    # 5 项: 充电标记映射/缓存/零请求识别
python tests/test_task_queue.py  # 11 项: 新增 去重跳过/仅充电跳过/选项不合并
```

真实环境实测（隔离 venv + 独立配置目录，下载到自建的测试目录）：

| 场景 | 结果 |
|---|---|
| 解析 UP 空间 | 205 个投稿，90 个充电专属，0 额外请求 |
| 仅充电模式下下 2 条充电视频 | 成功，文件名 `<发布日期>_<标题>.mp4`，时长与视频页一致（完整版，非 5 分钟试看） |
| 同样两条再下一次 | 1.1s 完成，`跳过 2`（reason=exists），目录文件未被改动 |
| 仅充电模式下点普通视频 | `跳过 1`（reason=not_charging），未落盘 |

## 运行方式

源码运行（隔离环境，不装到系统 Python）：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r server\requirements.txt
cd web; npm install; npm run build; cd ..
$env:BILI_WEB_DIST="$PWD\web\dist"; .venv\Scripts\python -m uvicorn server.main:app --port 8000
```

打包成免安装 exe（需 `vendor/` 下放 BBDown.exe + ffmpeg.exe + ffprobe.exe）：

```powershell
pip install pyinstaller
pyinstaller packaging/bili_downloader.spec --noconfirm
```

---

# 跳过与失败的显示 + 失败原因

## 背景

加了去重和充电筛选后，跳过记在 `skipped`、失败记在 `failed`，但界面显示还不够清楚：

- 任务卡里只显示"跳过 N"（灰色小字）+ 进度条按"有失败"染红，容易被读成"这些都失败了"；
- 失败原因只有一句 `exit=1`，不知道是网络、权限还是文件问题；
- BBDown 偶发 `exit=1`（CDN 抖动 / 分片校验失败），一次失败就让视频永久进失败列表。

## 改动

### 1. 跳过 ≠ 失败（前端 `TaskDrawer.tsx`）
- 跳过显示为绿色 **「已跳过 N」**，鼠标悬停看分类：`目录里已有同一个视频: X` / `不是充电专属视频: Y`；
- 进度条只有 **真失败** 才变红（`status=exception`），只有跳过时是绿色完成态；
- 失败项悬停显示前 5 条 aid + 原因，并提示"再点一次下载只会补失败的"。

### 2. 失败原因带上 BBDown 日志尾巴（`bili_dl.download_one`）
以前 `stdout/stderr` 直接丢进 DEVNULL，失败只剩 `exit=1`。现在输出写临时日志，失败时取末尾 4 行拼进 `error`（UTF-8/GBK 自动识别）：

```
1: [2026-12-12 10:07:15] - 获取视频信息... | Arg_KeyNotFound | 请尝试升级到最新版本后重试!
```
（格式为 `<退出码或原因>: <BBDown 日志末4行>`）

### 3. 失败自动重试一次（`attempts=2`）
第一次 `exit!=0` 等 3 秒再跑一次；用户点了暂停（`should_abort`）则不重试，避免"暂停了还在下"。

### 4. 完成提示区分
`失败>0` 时用警告色并提示"再点一次「下载」只会补失败的，已下载的自动跳过"。

## 测试

```bash
python tests/test_download_retry.py   # 7 项: 日志尾巴(UTF-8/GBK)/重试/暂停不重试/失败原因
```

全量 33 项单测通过（dedupe 10 + charging 5 + task_queue 11 + download_retry 7）。
真实环境：用一个不存在的 `aid` 造必失败任务，error 字段能拿到 BBDown 原始报错；纯跳过的任务显示绿色「已跳过 N」且进度条为完成态。

# 李宁数据源更新 & 安全修复 — 工作笔记（2026-12-06）

## 用户诉求
1. 确认项目能否启动、数据源是否来自李宁官网爬取。
2. 用 /kimi-webbridge 更新一次数据源。
3. `.env` 不再泄露；密钥被扫导致额度耗尽。
用户决策：webbridge 通道（扩展已装好，id bnlffdbcfnanfbknnlaflhlhkocccckg，v2.0.40）；
数据规模 **SKU 扩展到 3K**；密钥处理 **清理+钩子+重写 git 历史并 force push**；bug 处理 **做启动/数据链路体检并修明显 bug**。

## 安全（已确认的泄露点）
- 仓库 `https://github.com/trytryYio/aagent-ccat` = **public**。
- 真实 key 写死在 `docs/大模型配置指南.md:64`：`LLM_API_KEY=sk-4af6****（已打码，原值见本地 .env / 控制台）`（DashScope 格式）。
- 该 key 在初始提交 `526fb44`（git log -S 命中），公开 history 中仅此一处；本地仅 3 个提交，只有 `main` 分支，remote 只有 `origin/main`。
- 当前 `.gitignore` 含 `.env`（`backend/.env` 已被忽略），未跟踪任何 .env；`aagent-ccat_knowledge/current/configs/backend.env.example` 是脱敏占位符。
- 需做：改文档为占位符、加 `.env.*` 规则、加 pre-commit 密钥扫描钩子、`git filter-branch` 重写 3 个提交后 force push；提醒用户立即在 DashScope 控制台轮换/禁用旧 key。

## 数据源确认
- 数据来自李宁官方商城：前端 `https://store.lining.com`，后端 API `https://api.store.lining.com`。
- 爬虫：`rag/scripts/scrapers/lining_scraper_v3.py`（Playwright 拦截列表/详情 API、stealth、腾讯滑块）。
- **已实测**：`PYTHONPATH=D:\Project\aagent-ccat python -m rag.scripts.scrapers.lining_scraper_v3 --limit 3 --skip-detail` 可跑通，抓到真实数据。
- **Bug**：同文件 `_RAG_DIR = os.path.dirname(_SCRIPT_DIR)`（第55行）少向上一层，产物写到 `rag/scripts/data/`（实测生成了 `products.csv` 6 行 + images），而后端静态图与 ingest 默认读 `rag/data/`。修复：`_RAG_DIR = os.path.dirname(os.path.dirname(_SCRIPT_DIR))`。
- 当前 `rag/data/` 不存在（被 .gitignore 忽略且本地缺失）。

## 列表 API（已在页面上下文验证，pageSize 实际返回仍是 25/页）
POST `https://api.store.lining.com/goodsg/v1/goods-jh-query/search/lining/list/page`
Headers: `device-type: pc`、`Content-Type: application/json;charset=utf-8`、`auth-token: `（空，游客态）
Body（男鞋第2页原样）：
```json
{"source":"4","saasId":"8324992625302181585","pageNum":2,"pageSize":25,"field":"","sortBy":1,"query":"","filter":{"tagsInfo":{"customTag":[{"tagName":"firstCategory","tagValue":["运动鞋"]},{"tagName":"secondCategory","tagValue":["男鞋"]}]}}}
```
响应：`data.totalCount / data.pageNum / data.dataList`；item 字段：`saasId,spuId,skuId,categoryId,title,primaryImage,spuPrice,spuPromotionInfo,spuPreSaleInfoVO,spuVOList,cbaActivity,bpinActivityVO,specialSaleActivityVO,goodsChannel,outerId,categoryPath,jijianActivityFlag,badge`。
- 分类页翻页 UI `.pc-lining-pagination`（男鞋共 22 页 ≈ 550 SKU）。
- 直接 curl 该 API 返回 SYSTEM_ERROR，必须带页面侧 headers（上面这套）或走页面 fetch。
- 详情页 URL：`https://store.lining.com/goods/detail/{spuId}`；详情 API 前缀 `goods-jh-query/search/lining/detail` 等（未验证）。

## webbridge 会话
- daemon: `127.0.0.1:10086`，已 start（pid 起于 15:33），扩展已连接。
- session=`lining-data-refresh`，tab 已开在男鞋列表页；分组名「李宁数据源更新」。
- 请求体必须写临时文件再用 `curl.exe --data-binary @file`（中文不能走内联参数）。

## 环境
- `backend/.venv` 不存在；web/node_modules 不存在；系统 Python 3.13.14，已装 fastapi/uvicorn/playwright 1.62（ms-playwright 有 chromium-1248）；torch 未装。
- `uv venv` 已建到 `backend/.venv`，但 `uv pip install -r requirements.txt` 因 torch 120MB 下载超时失败（UV_HTTP_TIMEOUT=30）。需用 `UV_HTTP_TIMEOUT=300` 重试。
- 后端无 .env 也能起（config 全有默认值，Qdrant/LLM 探活失败只告警）。

## 进度（截至 16:20）
- **安全已完成**：
  - `docs/大模型配置指南.md:64` 的真实 key 已改为 `sk-your-dashscope-key`。
  - `.gitignore` 已加 `.env.* / !.env.example / *.pem / *.key`。
  - 新增 `scripts/check_secrets.py` + `.githooks/pre-commit`，已执行 `git config core.hooksPath .githooks`。
  - Git 历史已重写：旧 root 526fb44 → 新 root 6cd62df（key 已替换），随后 rebase 出 7ee2ce8、13b3405；本地 main 头部为 025f44f。
  - 已 `git push --force origin main`（233d49a...025f44f forced update），远端 main = 025f44f。
  - 新增提交：5a33f12 security（.gitignore + 钩子 + 文档 key 清理）、025f44f fix(scraper 路径)。
  - 仍需用户在 DashScope 控制台轮换/禁用旧 key。
- **数据抓取**：列表 API 恢复可用；总量 运动鞋 1125 / 运动服 4260 / 运动配件 798 / 运动装备 305。
  - 抓取计划：运动鞋 45 页 + 运动服 60 页 + 运动配件 12 页 + 运动装备 3 页 = 120 页 = 3000 SKU。
  - 生成器 `scripts/wb_gen_requests.py`（写 25 个 batch 到 `%TEMP%\wb_batches`），执行器 `scripts/wb_run_batches.ps1`（结果写 `%TEMP%\wb_resp\resp-XXX.json`），已完成生成，后台任务 pwsh-92dde541fac7418b 正在跑。
- 期间域名 WAF 曾触发腾讯滑块（快速直连 fetch 约 20 次后），页面报「商品服务异常」；静置约 5 分钟后恢复，改为每页 2–3.2s 随机间隔 + 失败重试 3 次。
- venv 安装在后台任务 pwsh-9fabe4f333764ec7（`uv pip install`，UV_HTTP_TIMEOUT=300）。

## 计划（进行中）
1. 用页面内 fetch 循环拉全类目列表（目标 ~3000 SKU），分块回传写盘。
2. 修 scraper 路径 bug；数据用新数据源重建 `rag/data/products.csv`（+ images）。
3. 安全：清理文档 key、加钩子、重写历史 force push、提醒轮换。
4. 体检：装 venv、启动后端并 curl health，列 bug 清单。

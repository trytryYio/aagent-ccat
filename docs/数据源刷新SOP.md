# 李宁数据源刷新 SOP（webbridge 版）

> 目标：不依赖 Playwright 反检测、不触发滑块的前提下，把李宁官网在售商品刷新进 `rag/data/products.csv`。
> 思路沿用仓库里已有的 `rag/scripts/scrapers/lining-extension-v2/`（浏览器扩展 hook 列表/详情 API、复用真实会话、自动翻页），只是把「扩展」换成了 kimi-webbridge 直接驱动真实浏览器。

## 0. 前置条件

- Kimi 浏览器扩展已安装并连接：`& "$env:USERPROFILE\.kimi-webbridge\bin\kimi-webbridge.exe" status` 里 `extension_connected=true`。
- daemon 地址默认 `http://127.0.0.1:10086`。
- Windows 下所有请求体必须落成临时 JSON 文件再 `curl.exe --data-binary @file`（中文内联会变 `?`）。

## 1. 打开真实页面（会话固定）

```powershell
# session 名固定 lining-data-refresh，第一个 navigate 给 group_title
# body 写临时文件 webbridge-req-nav.json
{"action":"navigate","args":{"url":"https://store.lining.com/goods/list","newTab":true,"group_title":"李宁数据源更新"},"session":"lining-data-refresh"}
```

## 2. 列表 API（已实测）

- `POST https://api.store.lining.com/goodsg/v1/goods-jh-query/search/lining/list/page`
- headers：`device-type: pc`、`Content-Type: application/json;charset=utf-8`、`auth-token: `（游客态为空）
- body：

```json
{"source":"4","saasId":"8324992625302181585","pageNum":1,"pageSize":25,
 "field":"","sortBy":1,"query":"",
 "filter":{"tagsInfo":{"customTag":[{"tagName":"firstCategory","tagValue":["运动鞋"]}]}}}
```

- 返回 `data.totalCount` + `data.dataList`（固定 25 条/页，pageSize 传 100 也只会给 25）。
- 一级类目与总量（2026-12-06 实测）：运动鞋 1125、运动服 4260、运动配件 798、运动装备 305。
- 类目名可叠加：`firstCategory=运动鞋` + `secondCategory=男鞋`；类目字符串从导航链接的 `?category=运动鞋_男鞋_跑步鞋` 解析。
- **不要直接 curl 这个域名**：会返回 `SYSTEM_ERROR`，必须在页面上下文 `fetch(..., {credentials:'include'})` 或带上述 headers 从页面发起。

## 3. 分页抓取（防封）

- 每页间隔 **2–3.2s 随机**，失败重试 2 次（5s/10s 退避）。
- 一次 `evaluate` 跑 5 页（约 15s），结果累积在 `window.__pull.items`。
- 实测：快速直连约 20 次会触发腾讯滑块，页面报「商品服务异常」；**静置约 5 分钟自动恢复**，恢复后降速继续即可。
- 抓取与导出脚本：
  - `scripts/wb_gen_requests.py`：生成分页请求（默认 运动鞋 45 页 + 运动服 60 页 + 运动配件 12 页 + 运动装备 3 页 = 120 页 = 3000 SKU）
  - `scripts/wb_run_batches.ps1`：顺序执行，结果落 `%TEMP%\wb_resp\`
  - `scripts/wb_gen_dump.py`：把 `window.__pull.items` 分 400 条一块导出到 `%TEMP%\wb_dump\`
  - `scripts/build_products_csv.py`：读 `%TEMP%\wb_dump\` → `rag/data/lining_raw_items.json` + `rag/data/products.csv`

## 4. 详情补全

- 详情 API：`POST https://api.store.lining.com/goodsg/v1/goods-jh-query/spu/getSpuInfos`
  - 必须带 `saasId`（缺了报 `saasId不能为空`），否则 `REQUEST_ERROR`。
  - 解析字段参考 `lining-extension-v2/content/content.js` 的 `handleDetailApi`：`basicInfo/goodsBasicInfo/attrs` → basic_info；`introduction/description/goodsDesc` → introduction；`images/goodsImages/imageList/spuImages` → detail_images。
- 合并规则：`description = basic_info + "\n" + introduction`，`detail_images` 用 `|` 连接。

## 5. CSV 字段（ingest 脚本要求）

`product_id, name, description, category, price, image_url, gender, series, spu_id, detail_images, basic_info, introduction, source_url`

- `product_id = lining_{spuId}`；`price` 单位元（接口给的是分，除以 100）；
- `image_url` 直接用腾讯云 CDN 原图 URL（不落地图片，避免 3000 张图占盘；embedding 时会按 URL 下载）。

## 6. 灌库

```powershell
$env:PYTHONPATH = "D:\Project\aagent-ccat"
python -m rag.scripts.pipeline.ingest_data_enhanced --csv rag/data/products.csv --recreate
```

前提：`backend/.env` 或环境变量里有 `QDRANT_URL` + `QDRANT_API_KEY`，且首次运行要能下载 CLIP / BGE-M3。

## 7. 注意

- `rag/data/` 被 `.gitignore` 忽略：3000 SKU 的数据只在本地，换机器要重抓或单独归档。
- 抓取产物不要提交到公开仓库；`.env` 与任何 key 也不允许入库（pre-commit 钩子会拦截）。

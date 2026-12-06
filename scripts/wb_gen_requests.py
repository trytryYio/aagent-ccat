"""生成 webbridge 批量抓取请求文件（每个 batch 一个 JSON 请求体）。

任务：李宁官网列表 API 分页抓取，目标 ~3000 SKU。
分批原因：单次 evaluate 跑太久容易超时/掉连接，每批 5 页（约 13-18 秒）。
"""

import json
import os

TEMP = os.environ.get("TEMP", "/tmp")
OUT_DIR = os.path.join(TEMP, "wb_batches")
os.makedirs(OUT_DIR, exist_ok=True)

BATCH_SIZE = 5
SESSION = "lining-data-refresh"

JOB_CODE = r'''(async (cat, from, to) => {
  const H = {'device-type':'pc','Content-Type':'application/json;charset=utf-8','auth-token':''};
  const U = 'https://api.store.lining.com/goodsg/v1/goods-jh-query/search/lining/list/page';
  window.__pull = window.__pull || {items: [], pages: 0, fail: 0};
  const trim = (it) => ({
    s: it.spuId, k: it.skuId, t: it.title, i: it.primaryImage,
    p: it.spuPrice ? it.spuPrice.minSalePrice : null,
    mk: it.spuPrice ? it.spuPrice.maxMarketPrice : null,
    c: (it.categoryPath || []).map(x => x.categoryName),
    o: it.outerId,
    f: it.firstOnShelfTime || null,
    v: (it.spuVOList || []).map(x => x.outerId)
  });
  for (let pg = from; pg <= to; pg++) {
    let ok = false;
    for (let attempt = 0; attempt < 3 && !ok; attempt++) {
      try {
        const body = {source:'4', saasId:'8324992625302181585', pageNum: pg, pageSize: 25,
          field:'', sortBy: 1, query:'',
          filter: {tagsInfo: {customTag: [{tagName:'firstCategory', tagValue:[cat]}]}}};
        const r = await fetch(U, {method:'POST', headers:H, body: JSON.stringify(body), credentials:'include'});
        const j = await r.json();
        if (j.code === 'Success' && j.data && j.data.dataList) {
          (j.data.dataList || []).forEach(it => window.__pull.items.push(trim(it)));
          window.__pull.pages += 1;
          ok = true;
        } else {
          window.__pull.fail += 1;
        }
      } catch (e) {
        window.__pull.fail += 1;
      }
      if (!ok) await new Promise(r => setTimeout(r, 5000 + attempt * 5000));
    }
    if (!ok) return JSON.stringify({error: 'page_failed', page: pg, total: window.__pull.items.length});
    await new Promise(r => setTimeout(r, 2000 + Math.random() * 1200));
  }
  return JSON.stringify({cat: cat, lastPage: to, total: window.__pull.items.length, pages: window.__pull.pages, fail: window.__pull.fail});
})(%s, %d, %d)'''

JOBS = [
    ("运动鞋", 45),
    ("运动服", 60),
    ("运动配件", 12),
    ("运动装备", 3),
]

manifest = []
idx = 0
for cat, last in JOBS:
    for start in range(1, last + 1, BATCH_SIZE):
        end = min(start + BATCH_SIZE - 1, last)
        idx += 1
        code = JOB_CODE % (json.dumps(cat, ensure_ascii=False), start, end)
        body = {"action": "evaluate", "args": {"code": code}, "session": SESSION}
        name = f"wb-req-{idx:03d}.json"
        with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False)
        manifest.append({"idx": idx, "file": name, "cat": cat, "from": start, "to": end})

with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as f:
    json.dump(manifest, f, ensure_ascii=False, indent=1)

print(f"generated {idx} batches -> {OUT_DIR}")

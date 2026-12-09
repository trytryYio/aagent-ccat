"""批量补全鞋类 SKU 的详情图（detail_images）。

来源：models/shoe_details/{spuId}.json（CDN 静态详情接口缓存，字段与旧浏览器扩展
lining-extension-v2 的 handleDetailApi 一致：spuImageList 为多角度商品图，
spuDesc 是被序列化成字符串的 JSON 数组，存详情长图）。

逻辑对齐旧扩展：
  - spuImageList / images / imageList → 商品多角度图
  - spuDesc → 详情长图（营销图）
合并去重后按 "|" 连接（前端 CandidateDetail 支持 |、, 和 JSON 数组三种格式）。

产物：
  - models/shoes_sku.csv 新增 detail_images 列
  - Qdrant products 集合 payload 补 detail_images（set_payload，不动向量）
"""

import csv
import glob
import io
import json
import os
import sys
import time
import uuid
from collections import Counter

PROJECT_ROOT = r"D:\Project\aagent-ccat"
CSV_PATH = os.path.join(PROJECT_ROOT, "models", "shoes_sku.csv")
DETAIL_DIR = os.path.join(PROJECT_ROOT, "models", "shoe_details")
COLLECTION = "products"
MAX_IMAGES = 12

sys.path.insert(0, PROJECT_ROOT)

from rag.db_client import get_qdrant_client  # noqa: E402

IMAGE_KEYS = ("spuImageList", "images", "imageList", "spuImages", "mainImages")


def urls_from(value):
    """把各种形态的图片字段统一成 URL 列表。"""
    out = []
    if not value:
        return out
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return out
        if s.startswith("["):
            try:
                return urls_from(json.loads(s))
            except Exception:
                return out
        return [s] if s.startswith("http") else out
    if isinstance(value, dict):
        for k in ("url", "imageUrl", "primaryImage", "src", "image"):
            if isinstance(value.get(k), str) and value[k].startswith("http"):
                return [value[k]]
        return out
    if isinstance(value, list):
        for item in value:
            out.extend(urls_from(item))
    return out


def detail_images_for(spu: str):
    path = os.path.join(DETAIL_DIR, f"{spu}.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return []
    urls = []
    for key in IMAGE_KEYS:
        urls.extend(urls_from(d.get(key)))
        if urls:
            break
    urls.extend(urls_from(d.get("spuDesc")))
    urls.extend(urls_from(d.get("shareImage")))
    # 去重保序
    seen, uniq = set(), []
    for u in urls:
        base = u.split("?")[0]
        if base in seen:
            continue
        seen.add(base)
        uniq.append(base)
    return uniq[:MAX_IMAGES]


def main() -> None:
    with io.open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    print(f"rows={len(rows)}", flush=True)

    fields = list(rows[0].keys())
    if "detail_images" not in fields:
        idx = fields.index("image_url") + 1
        fields.insert(idx, "detail_images")

    per_spu = {}
    spus = {str(r["spu_id"]) for r in rows}
    for i, spu in enumerate(sorted(spus), 1):
        per_spu[spu] = detail_images_for(spu)
        if i % 200 == 0:
            print(f"  scan {i}/{len(spus)}", flush=True)

    stats = Counter()
    out_rows = []
    for r in rows:
        imgs = per_spu.get(str(r["spu_id"]), [])
        r["detail_images"] = "|".join(imgs)
        if len(imgs) >= 3:
            stats["rich"] += 1
        elif imgs:
            stats["few"] += 1
        else:
            stats["none"] += 1
        out_rows.append(r)

    with io.open(CSV_PATH, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(out_rows)
    print(f"CSV 写回完成: detail_images 覆盖 rich(>=3)={stats['rich']} few={stats['few']} none={stats['none']}", flush=True)

    # 更新 Qdrant payload（只改 detail_images，不碰向量）
    # 按 SPU 分组：同一双鞋的所有 SKU 共享同一组详情图，一个 SPU 一次请求（约 1121 次）
    client = get_qdrant_client()
    by_spu_ids = {}
    for r in rows:
        by_spu_ids.setdefault(str(r["spu_id"]), []).append(
            str(uuid.uuid5(uuid.NAMESPACE_DNS, r["product_id"]))
        )
    started = time.time()
    done = 0
    for spu, ids in by_spu_ids.items():
        imgs = per_spu.get(spu) or []
        client.set_payload(
            collection_name=COLLECTION,
            payload={"detail_images": "|".join(imgs)},
            points=ids,
        )
        done += 1
        if done % 100 == 0:
            print(f"  payload {done}/{len(by_spu_ids)} spus, {sum(len(v) for v in list(by_spu_ids.values())[:done])} points, "
                  f"{time.time()-started:.0f}s", flush=True)
    print(f"Qdrant payload 更新完成: {len(by_spu_ids)} 个 SPU / {len(rows)} 个 SKU，"
          f"{time.time()-started:.0f}s", flush=True)

    n_spu_with = sum(1 for v in per_spu.values() if v)
    print(f"SPU 覆盖: {n_spu_with}/{len(spus)} 有详情图", flush=True)


if __name__ == "__main__":
    main()
"""给 products 集合里的每个鞋 SKU 补 image 向量（CLIP ViT-B/32，512d）。

流程：
1. 读 models/shoes_sku.csv，(spu_id -> image_url) 去重（约 1114 张图）
2. 并发下载图片到 models/shoe_images/{spu_id}.jpg（跳过已存在）
3. 用 rag.embedding.embed_image 算 CLIP 向量，缓存到 models/shoe_images/vectors.json
4. 按 product_id 的 uuid5 匹配 Qdrant point id，走 update_vectors 只补 image 字段
   （不能用 upsert：会覆盖已灌好的 text 向量）

用法：
  PYTHONPATH=<项目根> backend\\.venv\\Scripts\\python.exe models/_ingest_image_vectors.py
"""

import csv
import io
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

PROJECT_ROOT = r"D:\Project\aagent-ccat"
CSV_PATH = os.path.join(PROJECT_ROOT, "models", "shoes_sku.csv")
IMG_DIR = os.path.join(PROJECT_ROOT, "models", "shoe_images")
VEC_CACHE = os.path.join(IMG_DIR, "vectors.json")
COLLECTION = "products"

sys.path.insert(0, PROJECT_ROOT)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import torch  # noqa: E402
torch.set_num_threads(min(16, os.cpu_count() or 8))

from qdrant_client.models import PointVectors  # noqa: E402

from rag.db_client import get_qdrant_client  # noqa: E402
from rag.embedding import embed_image  # noqa: E402

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "https://store.lining.com/",
}


def load_rows():
    with io.open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def spu_images(rows):
    """spu_id -> 主图 URL（去掉 imageMogr2 处理参数，拿原图）。"""
    m = {}
    for r in rows:
        spu = str(r.get("spu_id") or "").strip()
        url = str(r.get("image_url") or "").strip()
        if not spu or not url:
            continue
        if spu not in m:
            m[spu] = url.split("?")[0]
    return m


def fetch_one(item):
    spu, url = item
    out = os.path.join(IMG_DIR, f"{spu}.jpg")
    if os.path.exists(out) and os.path.getsize(out) > 1024:
        return spu, "skip"
    for attempt in range(1, 4):
        try:
            r = requests.get(url, headers=UA, timeout=25)
            if r.status_code == 200 and len(r.content) > 1024:
                with open(out, "wb") as f:
                    f.write(r.content)
                return spu, "ok"
        except Exception:
            time.sleep(1 + attempt)
    return spu, "fail"


def download_images(images):
    os.makedirs(IMG_DIR, exist_ok=True)
    ok = skip = fail = 0
    started = time.time()
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch_one, kv) for kv in images.items()]
        for i, fut in enumerate(as_completed(futs), 1):
            _, status = fut.result()
            if status == "ok":
                ok += 1
            elif status == "skip":
                skip += 1
            else:
                fail += 1
            if i % 200 == 0:
                print(f"  download {i}/{len(images)} ok={ok} skip={skip} fail={fail} "
                      f"{time.time()-started:.0f}s", flush=True)
    print(f"images done: ok={ok} skip={skip} fail={fail}", flush=True)


def compute_vectors(images):
    cache = {}
    if os.path.exists(VEC_CACHE):
        with open(VEC_CACHE, encoding="utf-8") as f:
            cache = json.load(f)
    todo = [spu for spu in images if spu not in cache]
    print(f"vectors cached={len(cache)} todo={len(todo)}", flush=True)
    started = time.time()
    for i, spu in enumerate(todo, 1):
        path = os.path.join(IMG_DIR, f"{spu}.jpg")
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            vec = embed_image(f.read())
        if vec:
            cache[spu] = vec
        if i % 100 == 0:
            print(f"  embed {i}/{len(todo)} ok={len(cache)} {time.time()-started:.0f}s", flush=True)
            with open(VEC_CACHE, "w", encoding="utf-8") as f:
                json.dump(cache, f)
    with open(VEC_CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f)
    print(f"vectors ready: {len(cache)}", flush=True)
    return cache


def update_points(rows, cache):
    client = get_qdrant_client()
    batch = []
    sent = 0
    missing = 0
    for r in rows:
        spu = str(r.get("spu_id") or "")
        vec = cache.get(spu)
        if not vec:
            missing += 1
            continue
        batch.append(
            PointVectors(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, r["product_id"])),
                vector={"image": vec},
            )
        )
        if len(batch) >= 256:
            client.update_vectors(collection_name=COLLECTION, points=batch)
            sent += len(batch)
            print(f"  updated {sent}/{len(rows)}", flush=True)
            batch = []
    if batch:
        client.update_vectors(collection_name=COLLECTION, points=batch)
        sent += len(batch)
    print(f"image vectors updated: {sent}, missing={missing}", flush=True)


def main() -> None:
    rows = load_rows()
    images = spu_images(rows)
    print(f"rows={len(rows)} spus_with_image={len(images)}", flush=True)
    download_images(images)
    cache = compute_vectors(images)
    update_points(rows, cache)
    client = get_qdrant_client()
    info = client.get_collection(COLLECTION)
    print(f"collection points={info.points_count}", flush=True)


if __name__ == "__main__":
    main()
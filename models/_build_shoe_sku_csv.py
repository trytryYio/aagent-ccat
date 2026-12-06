"""构建鞋类 SKU 级数据集：商品 SPU -> CDN 静态详情 -> skuList（颜色/尺码/库存）。

输出 models/shoes_sku.csv，供本地 BGE 灌库（只保留鞋类，SKU 级）。
用法：PYTHONPATH=项目根 backend\.venv\Scripts\python.exe models\_build_shoe_sku_csv.py
"""
import csv
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

PROJECT = r"D:\Project\aagent-ccat"
CSV_IN = os.path.join(PROJECT, "rag", "data", "products.csv")
CSV_OUT = os.path.join(PROJECT, "models", "shoes_sku.csv")
DETAIL_DIR = os.path.join(PROJECT, "models", "shoe_details")
SAAS = "8324992625302181585"
URL = (
    "https://cdns.lining.com/goodsg/v1/goods-jh-query/spu/static/"
    f"{SAAS}/4/{{spu}}/detail?source=4&saasId={SAAS}"
)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://store.lining.com/",
}
MAX_SKUS = 10000


def fetch(spu: str) -> dict:
    out = os.path.join(DETAIL_DIR, f"{spu}.json")
    if os.path.exists(out):
        try:
            return json.load(io.open(out, encoding="utf-8"))
        except Exception:
            pass
    url = URL.format(spu=spu)
    for _ in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=25)
            if r.status_code == 200:
                j = r.json().get("data") or {}
                with io.open(out, "w", encoding="utf-8") as f:
                    json.dump(j, f, ensure_ascii=False)
                return j
            time.sleep(1)
        except Exception:
            time.sleep(1)
    return {}


def clean(s) -> str:
    s = str(s or "")
    return re.sub(r"\s+", " ", s).strip()


def main() -> None:
    os.makedirs(DETAIL_DIR, exist_ok=True)
    rows = list(csv.DictReader(io.open(CSV_IN, encoding="utf-8-sig", newline="")))
    shoes = [r for r in rows if "鞋" in (r.get("category") or "")]
    print("shoe spu rows:", len(shoes), flush=True)

    results = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch, r["product_id"].replace("lining_", "")): r for r in shoes}
        done = 0
        for fut in as_completed(futs):
            row = futs[fut]
            spu = row["product_id"].replace("lining_", "")
            results[spu] = (row, fut.result())
            done += 1
            if done % 100 == 0:
                print(f"detail fetched {done}/{len(shoes)}", flush=True)

    sku_rows = []
    spu_count = 0
    for spu, (row, detail) in sorted(results.items()):
        if not detail or not detail.get("skuList"):
            continue
        spu_count += 1
        title = clean(detail.get("title") or row.get("name"))
        color = clean(detail.get("color"))
        base_info = detail.get("basicInfoMap") or {}
        category = clean(row.get("category"))
        gender = clean(base_info.get("性别") or row.get("gender"))
        series = clean(base_info.get("产品系列") or row.get("series"))
        intro = clean(detail.get("intro"))[:300]
        image = clean(detail.get("primaryImage") or row.get("image_url"))
        price = detail.get("salePrice") or ""
        try:
            price_val = f"{int(price)/100:.2f}" if price else (row.get("price") or "0")
        except Exception:
            price_val = row.get("price") or "0"
        source_url = f"https://store.lining.com/goods/detail/{spu}"
        basic_info = " | ".join(f"{k}: {v}" for k, v in base_info.items())
        for sku in detail["skuList"]:
            size = clean(sku.get("specValue"))
            sku_rows.append({
                "product_id": f"lining_{spu}_{sku.get('skuId')}",
                "spu_id": spu,
                "sku_id": clean(sku.get("skuId")),
                "sku_outer_id": clean(sku.get("outerId")),
                "size": size,
                "color": color,
                "stock": clean(sku.get("stock")),
                "name": title,
                "price": price_val,
                "category": category,
                "gender": gender,
                "series": series,
                "image_url": image,
                "basic_info": basic_info,
                "introduction": intro,
                "source_url": source_url,
            })
    print("spu with skuList:", spu_count, "total sku rows:", len(sku_rows), flush=True)

    # 目标 10,000 SKU：优先有库存的，再按商品顺序补齐
    in_stock = [r for r in sku_rows if int(float(r["stock"] or 0)) > 0]
    zero = [r for r in sku_rows if int(float(r["stock"] or 0)) <= 0]
    ordered = in_stock + zero
    selected = ordered[:MAX_SKUS]
    print("in_stock:", len(in_stock), "selected:", len(selected), flush=True)

    with io.open(CSV_OUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(selected[0].keys()))
        w.writeheader()
        w.writerows(selected)
    print("written:", CSV_OUT, flush=True)


if __name__ == "__main__":
    main()

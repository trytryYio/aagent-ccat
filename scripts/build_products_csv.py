"""把 webbridge 批量抓取的响应汇总成 rag/data/products.csv。

输入：%TEMP%\\wb_resp\\resp-*.json（每个是 webbridge 的 {"ok":..,"data":{"value":"<json>"}} 信封）
输出：
  rag/data/lining_raw_items.json   去重后的原始条目
  rag/data/products.csv            符合 ingest 脚本字段要求的 CSV
"""

from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys
from collections import Counter

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT, "rag", "data")
DUMP_DIR = os.path.join(os.environ.get("TEMP", "/tmp"), "wb_dump")

CSV_FIELDS = [
    "product_id", "name", "description", "category", "price", "image_url",
    "gender", "series", "spu_id", "detail_images", "basic_info", "introduction", "source_url",
]

SERIES_KEYWORDS = [
    "飞电", "赤兔", "绝影", "超轻", "烈骏", "韦德之道", "全城", "闪击", "音速",
    "驭帅", "利刃", "反伍", "伽马", "风刃", "风洞", "疾风", "音爆", "突袭",
]


def load_items() -> list[dict]:
    items: list[dict] = []
    bad = 0
    files = sorted(glob.glob(os.path.join(DUMP_DIR, "*.resp.json")))
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                env = json.load(f)
            payload = env["data"]["value"]
            obj = json.loads(payload)
        except Exception:
            bad += 1
            continue
        chunk = obj.get("items", [])
        items.extend(chunk)
        print(f"[info] {os.path.basename(path)}: total={obj.get('total')} chunk={len(chunk)}")
    print(f"[info] 读取分块 {len(files)} 个，坏包 {bad}，原始条目 {len(items)}")
    return items


def dedupe(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for it in items:
        spu = str(it.get("s") or "")
        if not spu or spu in seen:
            continue
        seen.add(spu)
        out.append(it)
    return out


def yuan(cents) -> str:
    try:
        v = int(cents) / 100
        return f"{v:.2f}".rstrip("0").rstrip(".")
    except Exception:
        return ""


def pick_gender(cats: list[str]) -> str:
    for c in cats:
        if c in ("男鞋", "女鞋", "男童鞋", "女童鞋"):
            return c.replace("童鞋", "童").replace("鞋", "鞋")
        if c in ("男装", "女装", "男童装", "女童装"):
            return c.replace("装", "").replace("童", "童")
    return ""


def pick_series(title: str) -> str:
    for kw in SERIES_KEYWORDS:
        if kw in title:
            return kw
    return ""


def build(rows: list[dict]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "products.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for it in rows:
            cats = it.get("c") or []
            title = (it.get("t") or "").strip()
            spu = str(it.get("s") or "")
            cat1 = cats[0] if cats else ""
            cat_leaf = cats[-1] if cats else ""
            price = yuan(it.get("p"))
            w.writerow({
                "product_id": f"lining_{spu}",
                "name": title,
                "description": "",
                "category": cat1,
                "price": price,
                "image_url": it.get("i") or "",
                "gender": pick_gender(cats),
                "series": pick_series(title),
                "spu_id": spu,
                "detail_images": "",
                "basic_info": "分类: " + "/".join(cats) if cats else "",
                "introduction": "",
                "source_url": f"https://store.lining.com/goods/detail/{spu}",
            })


def main() -> int:
    if not os.path.isdir(DUMP_DIR):
        print("分块目录不存在:", DUMP_DIR, file=sys.stderr)
        return 1
    items = load_items()
    rows = dedupe(items)
    with open(os.path.join(DATA_DIR, "lining_raw_items.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    build(rows)
    c1 = Counter((r.get("c") or [""])[0] for r in rows)
    c2 = Counter(" > ".join((r.get("c") or [])[:2]) for r in rows)
    print(f"[done] 去重后 {len(rows)} SKU -> rag/data/products.csv")
    print("[stats] 一级类目:", dict(c1))
    print("[stats] 二级类目 Top15:", dict(c2.most_common(15)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

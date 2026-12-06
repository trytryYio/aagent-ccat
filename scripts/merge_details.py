"""把详情抓取结果合并回 rag/data/products.csv，并生成 rag/data/lining_details.json。

输入（按优先级合并，重复 spuId 后者覆盖前者）：
  1. %TEMP%/wb_detail_dump/*.resp.json  —— webbridge 分块导出（{"ok":..,"data":{"value":"<json>"}}）
     其中 value 是 {spuId: {basic_info, introduction, detail_images, source_url}} 或 数组
  2. %TEMP%/wb_detail_dump/*.jsonl —— 逐条 JSONL（DOM 抓取脚本产出）
  3. rag/data/lining_details.json —— 已有结果（会被重新合并）

输出：
  rag/data/lining_details.json
  rag/data/products.csv（3000 行，字段不变，补 basic_info/introduction/detail_images/description）

用法:
  python scripts/merge_details.py [--dry-run]
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
from collections import Counter

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT, "rag", "data")
TEMP = os.environ.get("TEMP", "/tmp")
DUMP_DIR = os.path.join(TEMP, "wb_detail_dump")
CSV_PATH = os.path.join(DATA_DIR, "products.csv")
DETAIL_JSON = os.path.join(DATA_DIR, "lining_details.json")

CSV_FIELDS = [
    "product_id", "name", "description", "category", "price", "image_url",
    "gender", "series", "spu_id", "detail_images", "basic_info", "introduction", "source_url",
]


def _norm(rec: dict) -> dict:
    imgs = rec.get("detail_images") or rec.get("images") or []
    if isinstance(imgs, str):
        imgs = [x for x in imgs.split("|") if x]
    imgs = [u for u in imgs if isinstance(u, str) and u.strip()]
    return {
        "basic_info": (rec.get("basic_info") or "").strip(),
        "introduction": (rec.get("introduction") or "").strip(),
        "detail_images": imgs,
        "source_url": rec.get("source_url") or "",
        "fetched_at": rec.get("fetched_at") or "",
    }


def load_all() -> dict:
    details: dict[str, dict] = {}

    # 1. 已有 json
    if os.path.isfile(DETAIL_JSON):
        try:
            with open(DETAIL_JSON, encoding="utf-8") as f:
                old = json.load(f)
            if isinstance(old, dict):
                for k, v in old.items():
                    details[str(k)] = _norm(v if isinstance(v, dict) else {})
            print(f"[info] 已有 lining_details.json: {len(details)} 条")
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 读旧 lining_details.json 失败: {e}")

    # 2. webbridge 分块
    n_chunk = 0
    for path in sorted(glob.glob(os.path.join(DUMP_DIR, "*.resp.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                env = json.load(f)
            payload = env.get("data", {}).get("value") if isinstance(env, dict) else None
            obj = json.loads(payload) if isinstance(payload, str) else env
        except Exception:  # noqa: BLE001
            print(f"[warn] 跳过坏包 {os.path.basename(path)}")
            continue
        items = obj.items() if isinstance(obj, dict) else enumerate(obj)
        for k, v in items:
            if not isinstance(v, dict):
                continue
            spu = str(v.get("spuId") or v.get("spu_id") or k)
            if not spu.isdigit():
                continue
            details[spu] = _norm(v)
        n_chunk += 1
    if n_chunk:
        print(f"[info] webbridge 分块 {n_chunk} 个")

    # 3. JSONL 逐条
    n_jsonl = 0
    for path in sorted(glob.glob(os.path.join(DUMP_DIR, "*.jsonl"))):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:  # noqa: BLE001
                        continue
                    spu = str(rec.get("spu_id") or rec.get("spuId") or "")
                    if not spu.isdigit():
                        continue
                    details[spu] = _norm(rec)
                    n_jsonl += 1
        except Exception:  # noqa: BLE001
            print(f"[warn] 读 {path} 失败")
    if n_jsonl:
        print(f"[info] JSONL 记录 {n_jsonl} 条")
    return details


def dedup_lines(text: str) -> str:
    seen: list[str] = []
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if ln and ln not in seen:
            seen.append(ln)
    return "\n".join(seen)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    details = load_all()
    if not details:
        print("[error] 没有任何详情数据", file=sys.stderr)
        return 1

    if not args.dry_run:
        with open(DETAIL_JSON, "w", encoding="utf-8") as f:
            json.dump(details, f, ensure_ascii=False, indent=1)
        print(f"[done] 写入 {DETAIL_JSON}: {len(details)} 条")

    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    before = len(rows)

    stats = Counter()
    for row in rows:
        spu = str(row.get("spu_id") or "").strip()
        det = details.get(spu)
        # 保留 CSV 里原有的类目信息前缀
        base_orig = (row.get("basic_info") or "").strip()
        base_cat = base_orig if base_orig.startswith("分类:") else ""
        if not det:
            stats["no_detail"] += 1
            if not row.get("description"):
                row["description"] = row.get("basic_info") or ""
            continue

        bi = dedup_lines(det["basic_info"])
        intro = dedup_lines(det["introduction"])
        combined = base_cat
        if bi:
            combined = (combined + " | " + bi).strip(" |") if combined else bi
        row["basic_info"] = combined
        row["introduction"] = intro
        desc_parts = [p for p in (row["basic_info"], intro) if p]
        row["description"] = "\n".join(desc_parts)
        row["detail_images"] = "|".join(det["detail_images"])
        if not row.get("source_url"):
            row["source_url"] = det["source_url"]

        stats["with_detail"] += 1
        if bi:
            stats["basic_info"] += 1
        if intro:
            stats["introduction"] += 1
        if det["detail_images"]:
            stats["images"] += 1

    if not args.dry_run:
        with open(CSV_PATH, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            w.writeheader()
            for row in rows:
                w.writerow({k: row.get(k, "") for k in CSV_FIELDS})

    total = len(rows)
    print(f"[stats] CSV 行数 {before} -> {total}")
    print(f"[stats] 命中详情 {stats['with_detail']} / 无详情 {stats['no_detail']}")
    for k in ("basic_info", "introduction", "images"):
        n = stats[k]
        pct = (n / total * 100) if total else 0
        print(f"[stats] {k:13s}: {n:5d}  ({pct:.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

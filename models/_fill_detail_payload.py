"""把 detail_images 灌进 Qdrant payload（并行 + wait=false）。

CSV 已由 _fill_detail_images.py 补好 detail_images 列，这里只做 payload 同步。
按 SPU 分组：同一双鞋的所有 SKU 共享同一组详情图，一个 SPU 一次请求。
实测 wait=true 时每个请求约 2s（1121 个 SPU 要 38 分钟）；改 wait=false + 8 线程约 1–2 分钟。
"""

import csv
import io
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

PROJECT_ROOT = r"D:\Project\aagent-ccat"
CSV_PATH = PROJECT_ROOT + r"\models\shoes_sku.csv"
COLLECTION = "products"
WORKERS = 8

sys.path.insert(0, PROJECT_ROOT)

from rag.db_client import get_qdrant_client  # noqa: E402


def main() -> None:
    with io.open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    print(f"rows={len(rows)}", flush=True)

    groups = {}
    for r in rows:
        spu = str(r["spu_id"])
        groups.setdefault(spu, {"ids": [], "imgs": r.get("detail_images") or ""})["ids"].append(
            str(uuid.uuid5(uuid.NAMESPACE_DNS, r["product_id"]))
        )
    print(f"spus={len(groups)}", flush=True)

    client = get_qdrant_client()
    started = time.time()
    done = 0
    failed = 0

    def push(item):
        spu, payload = item
        client.set_payload(
            collection_name=COLLECTION,
            payload={"detail_images": payload["imgs"]},
            points=payload["ids"],
            wait=False,
        )
        return spu

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(push, kv) for kv in groups.items()]
        for fut in as_completed(futs):
            try:
                fut.result()
                done += 1
            except Exception as e:
                failed += 1
                if failed <= 5:
                    print(f"  fail: {type(e).__name__}: {str(e)[:120]}", flush=True)
            if done % 200 == 0 and done:
                print(f"  payload {done}/{len(groups)} spus, {time.time()-started:.0f}s", flush=True)

    print(f"DONE spus={done} failed={failed} in {time.time()-started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
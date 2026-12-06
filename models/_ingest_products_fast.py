"""本地 BGE-large-zh 文本向量灌库（快速版，无 API Key 时使用）。

比 models/_ingest_products_local.py 快 5-10 倍：
- 文本截断到 300 字符（保留 name/category/gender/series + 描述前 200 字）
- batch=64，并显式设置 torch 线程数
- 每 200 条打印一次进度，断点可重跑（uuid5 幂等）
"""

import csv
import io
import os
import sys
import time
import uuid

PROJECT_ROOT = r"D:\Project\aagent-ccat"
CSV_PATH = os.path.join(PROJECT_ROOT, "rag", "data", "products.csv")
COLLECTION = "products"
BATCH = 64

sys.path.insert(0, PROJECT_ROOT)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import torch  # noqa: E402
torch.set_num_threads(min(16, os.cpu_count() or 8))

from qdrant_client.models import PointStruct  # noqa: E402

from rag.db_client import QdrantManager, get_qdrant_client  # noqa: E402
from rag.embedding import embed_text_batch  # noqa: E402


def build_text(row: dict) -> str:
    parts = [
        row.get("name") or "",
        row.get("category") or "",
        row.get("gender") or "",
        row.get("series") or "",
        (row.get("basic_info") or "")[:60],
        (row.get("introduction") or "")[:60],
    ]
    text = " ".join(p.strip() for p in parts if p and p.strip())
    return text[:160]


def main() -> None:
    client = get_qdrant_client()
    manager = QdrantManager()
    print("init_collection(products) ->", manager.init_collection(COLLECTION), flush=True)

    rows = list(csv.DictReader(io.open(CSV_PATH, encoding="utf-8-sig", newline="")))
    print("rows:", len(rows), flush=True)
    texts = [build_text(r) for r in rows]

    started = time.time()
    total = 0
    for i in range(0, len(rows), BATCH):
        chunk_rows = rows[i : i + BATCH]
        vectors = embed_text_batch(texts[i : i + BATCH], batch_size=BATCH)
        points = []
        for row, vec in zip(chunk_rows, vectors):
            if not vec:
                continue
            payload = {k: (str(v) if v is not None else "") for k, v in row.items()}
            payload["tenant_id"] = "default"
            points.append(
                PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_DNS, row["product_id"])),
                    vector={"text": vec},
                    payload=payload,
                )
            )
        if points:
            client.upsert(collection_name=COLLECTION, points=points)
            total += len(points)
        done = min(i + BATCH, len(rows))
        if done % 200 == 0 or done == len(rows):
            elapsed = time.time() - started
            print(
                f"progress {done}/{len(rows)} points={total} elapsed={elapsed:.1f}s "
                f"({done/elapsed:.1f} rows/s)",
                flush=True,
            )
    print("DONE points:", total, flush=True)
    info = client.get_collection(COLLECTION)
    print("collection points_count:", info.points_count, flush=True)


if __name__ == "__main__":
    main()

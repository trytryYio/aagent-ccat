"""本地 BGE-M3 文本向量灌库脚本（无 DASHSCOPE_API_KEY 时使用）。

用途：把 rag/data/products.csv 的文本向量写入本机 Qdrant 的 products 集合，
供 rag.text_retrieval.search_by_text 做真实向量检索。
运行：PYTHONPATH=D:\Project\aagent-ccat backend\.venv\Scripts\python.exe models\_ingest_products_local.py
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
BATCH = 32

sys.path.insert(0, PROJECT_ROOT)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from qdrant_client.models import PointStruct  # noqa: E402

from rag.db_client import QdrantManager, get_qdrant_client  # noqa: E402
from rag.embedding import embed_text_batch  # noqa: E402


def build_text(row: dict) -> str:
    parts = [
        row.get("name") or "",
        row.get("category") or "",
        row.get("gender") or "",
        row.get("series") or "",
        row.get("description") or "",
        row.get("basic_info") or "",
        row.get("introduction") or "",
    ]
    text = " ".join(p.strip() for p in parts if p and p.strip())
    return text[:600]


def main() -> None:
    client = get_qdrant_client()
    manager = QdrantManager()
    ok = manager.init_collection(COLLECTION)
    print("init_collection(products) ->", ok, flush=True)

    rows = list(csv.DictReader(io.open(CSV_PATH, encoding="utf-8-sig", newline="")))
    print("rows:", len(rows), flush=True)

    texts = [build_text(r) for r in rows]
    started = time.time()
    total_points = 0
    for i in range(0, len(rows), BATCH):
        chunk_rows = rows[i : i + BATCH]
        chunk_texts = texts[i : i + BATCH]
        vectors = embed_text_batch(chunk_texts, batch_size=16)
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
            total_points += len(points)
        done = min(i + BATCH, len(rows))
        elapsed = time.time() - started
        print(
            f"progress {done}/{len(rows)} points={total_points} elapsed={elapsed:.1f}s "
            f"({done/elapsed:.1f} rows/s)",
            flush=True,
        )
    print("DONE points:", total_points, "in %.1fs" % (time.time() - started), flush=True)
    info = client.get_collection(COLLECTION)
    print("collection points_count:", info.points_count, flush=True)


if __name__ == "__main__":
    main()

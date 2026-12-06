"""把 models/shoes_sku.csv（鞋类 SKU 级数据，1 万条）灌入 Qdrant products 集合。

只保留鞋类；集合会先删除重建（shoes-only 基线）。
用法：PYTHONPATH=项目根 EMBED_PROVIDER=local backend\.venv\Scripts\python.exe models\_ingest_shoes_sku.py
"""
import csv
import io
import os
import re
import sys
import time
import uuid

import torch

PROJECT = r"D:\Project\aagent-ccat"
CSV_PATH = os.path.join(PROJECT, "models", "shoes_sku.csv")
COLLECTION = "products"
BATCH = 128

sys.path.insert(0, PROJECT)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("EMBED_PROVIDER", "local")
os.environ.setdefault("LOCAL_TEXT_MAX_LEN", "128")
torch.set_num_threads(min(16, os.cpu_count() or 8))

from qdrant_client.models import PointStruct  # noqa: E402

from rag.db_client import QdrantManager, get_qdrant_client  # noqa: E402
from rag.embedding import embed_text_batch  # noqa: E402


def build_text(row: dict) -> str:
    parts = [
        row.get("name") or "",
        row.get("color") or "",
        "尺码" + (row.get("size") or ""),
        row.get("category") or "",
        row.get("gender") or "",
        row.get("series") or "",
        (row.get("basic_info") or "")[:40],
    ]
    text = re.sub(r"\s+", " ", " ".join(p for p in parts if p and p.strip()))
    return text[:200]


def main() -> None:
    client = get_qdrant_client()
    try:
        client.delete_collection(COLLECTION)
        print("deleted old collection", flush=True)
    except Exception:
        pass
    manager = QdrantManager()
    ok = manager.init_collection(COLLECTION)
    print("init collection:", ok, flush=True)

    rows = list(csv.DictReader(io.open(CSV_PATH, encoding="utf-8-sig", newline="")))
    print("rows:", len(rows), flush=True)
    texts = [build_text(r) for r in rows]

    started = time.time()
    total_points = 0
    for i in range(0, len(rows), BATCH):
        chunk_rows = rows[i : i + BATCH]
        chunk_texts = texts[i : i + BATCH]
        vectors = embed_text_batch(chunk_texts, batch_size=BATCH)
        points = []
        for row, vec in zip(chunk_rows, vectors):
            if not vec:
                continue
            payload = {k: (str(v) if v is not None else "") for k, v in row.items()}
            payload["tenant_id"] = "default"
            payload["data_level"] = "sku"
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
            f"progress {done}/{len(rows)} points={total_points} elapsed={elapsed/60:.1f}min "
            f"({done/elapsed:.1f} rows/s)",
            flush=True,
        )
    info = client.get_collection(COLLECTION)
    print("DONE points:", total_points, "collection points:", info.points_count, flush=True)


if __name__ == "__main__":
    main()

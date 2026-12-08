"""只跑「同款不同图」(spuDesc 实拍图) 测试，验证修复后的 detail_image_for。"""

import json
import os
import random
import sys

sys.path.insert(0, r"D:\Project\aagent-ccat\models")

from _test_image_search_v3 import (  # noqa: E402
    DETAIL_DIR, detail_image_for, load_index, spu_of,
)
from rag.embedding import embed_image  # noqa: E402
from rag.image_search import search_by_image  # noqa: E402

if __name__ == "__main__":
    index = load_index()
    cand = [s for s in index if os.path.exists(os.path.join(DETAIL_DIR, f"{s}.json"))]
    print("candidates", len(cand), flush=True)
    random.seed(20261208)
    picks = random.sample(cand, min(10, len(cand)))
    out = []
    for spu in picks:
        p = detail_image_for(spu)
        if not p:
            print("  skip", spu, "(no detail image)", flush=True)
            continue
        with open(p, "rb") as f:
            vec = embed_image(f.read())
        res = search_by_image(vec, top_k=5)
        spus = [spu_of(r.product_id) for r in res]
        rank = spus.index(spu) + 1 if spu in spus else 0
        out.append({"spu": spu, "leaf": index[spu]["leaf"], "rank": rank,
                    "top1_score": round(res[0].score, 4) if res else 0.0,
                    "top5_leaf": [index.get(s, {}).get("leaf", "") for s in spus]})
        print(f"  {spu} {index[spu]['leaf']:<6} rank={rank} top1={out[-1]['top1_score']:.3f}", flush=True)

    n = len(out)
    summary = {
        "n": n,
        "top1_hit": sum(1 for o in out if o["rank"] == 1),
        "top5_hit": sum(1 for o in out if o["rank"] > 0),
        "avg_top1_score": round(sum(o["top1_score"] for o in out) / n, 4) if n else 0,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    with open(os.path.join(r"D:\Project\aagent-ccat\models", "detail_image_test.json"), "w",
              encoding="utf-8") as f:
        json.dump({"summary": summary, "cases": out}, f, ensure_ascii=False, indent=1)
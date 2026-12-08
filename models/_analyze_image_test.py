"""读 models/image_search_test.json，重算指标 + 阈值标定（不重新跑模型）。"""

import json
import os
import statistics as st

PROJECT_ROOT = r"D:\Project\aagent-ccat"
SRC = os.path.join(PROJECT_ROOT, "models", "image_search_test.json")

with open(SRC, encoding="utf-8") as f:
    rep = json.load(f)

cases = rep["cases"]
print(f"cases={len(cases)}  spus_with_image={rep.get('sample')}")

# ---- 精确原图 ----
exact_hits = [1 if c["exact_top1"]["hit"] else 0 for c in cases]
exact_scores = [c["exact_top1"]["score"] for c in cases]
gaps = [c.get("gap", 0) for c in cases]

# ---- 扰动图 ----
for mode in ("resize", "jpeg", "crop"):
    hits = [1 if c["distorted"][mode]["hit"] else 0 for c in cases]
    scores = [c["distorted"][mode]["score"] for c in cases]
    leaf = [c["distorted"][mode]["same_leaf_in_top5"] for c in cases]
    print(
        f"[{mode:6}] hit={sum(hits)/len(hits):.3f} "
        f"score avg={st.mean(scores):.3f} min={min(scores):.3f} max={max(scores):.3f} "
        f"same_leaf_top5={st.mean(leaf):.2f}/5"
    )

print(
    f"[exact ] hit={sum(exact_hits)/len(exact_hits):.3f} "
    f"score avg={st.mean(exact_scores):.3f} min={min(exact_scores):.3f} max={max(exact_scores):.3f} "
    f"gap avg={st.mean(gaps):.3f}"
)

# ---- 阈值标定：把所有查询（原图 + 3 扰动）当作正样本 ----
queries = []
for c in cases:
    queries.append(("exact", c["exact_top1"]["score"], c["exact_top1"]["hit"]))
    for mode in ("resize", "jpeg", "crop"):
        d = c["distorted"][mode]
        queries.append((mode, d["score"], d["hit"]))

neg = [(n["case"], n["top1_score"]) for n in rep.get("negatives", []) if n["top1_score"] is not None]
print(f"\nnegatives={len(neg)}  scores={[round(x[1],3) for x in neg]}")

print("\n阈值标定（正样本 = 同款图；负样本 = 非鞋图）")
print("  th   覆盖率   正样本精度  负样本误判")
rows = []
for th in (0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90):
    above = [q for q in queries if q[1] >= th]
    cov = len(above) / len(queries)
    prec = (sum(1 for q in above if q[2]) / len(above)) if above else 0.0
    fp = sum(1 for n in neg if n[1] >= th)
    rows.append((th, cov, prec, fp))
    print(f"  {th:.2f}   {cov:.3f}    {prec:.3f}       {fp}/{len(neg)}")

# ---- 推荐阈值：精度 >= 0.9 且覆盖率最大 ----
best = None
for th, cov, prec, fp in rows:
    if prec >= 0.9 and fp == 0:
        if best is None or cov > best[1]:
            best = (th, cov)
print(f"\n推荐 image score_threshold = {best[0] if best else '无满足项（需人工看分数分布）'}")

# ---- 混合检索 ----
print("\nhybrid（RRF，rerank 关闭）:")
for h in rep.get("hybrid", []):
    print(f"  图={h['image_leaf']} 文本={h['query']}")
    for r in h["results"][:3]:
        print(f"    {r['score']:.3f} [{r['src']}] {r['name'][:26]}")
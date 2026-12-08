"""图像检索（拍照识图）完整测试套件 v2。

修正项：
  - 叶子品类从 basic_info 的「款式: xxx」解析（v1 误用「分类:」，导致样本只有 5 个）
  - 分层抽样 6 类 × 5 个 SPU
  - 汇总指标直接从 cases 计算（v1 的 rate() 读错层级，命中率恒为 0）
  - 混合检索按品类配对选图，并检查 top-5 是否 SPU 去重

T1 原图自命中 | T2 扰动（缩放/JPEG/裁剪）| T3 品类纯度 | T4 分数与 gap | T5 负样本 | T6 混合检索
"""

import csv
import io
import json
import os
import random
import sys
import time
from collections import defaultdict

PROJECT_ROOT = r"D:\Project\aagent-ccat"
sys.path.insert(0, PROJECT_ROOT)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("CLIP_MODEL_DIR", os.path.join(PROJECT_ROOT, "models", "clip-ViT-B-32"))
os.environ.setdefault("EMBED_PROVIDER", "local")

from PIL import Image, ImageDraw  # noqa: E402

from rag.embedding import embed_image, embed_text  # noqa: E402
from rag.hybrid_search import hybrid_search  # noqa: E402
from rag.image_search import search_by_image  # noqa: E402

CSV_PATH = os.path.join(PROJECT_ROOT, "models", "shoes_sku.csv")
IMG_DIR = os.path.join(PROJECT_ROOT, "models", "shoe_images")
OUT_JSON = os.path.join(PROJECT_ROOT, "models", "image_search_test_v2.json")

random.seed(20261208)

# 款式关键词 -> 规范品类（越具体越靠前）
LEAF_RULES = [
    ("篮球", "篮球鞋"), ("羽毛球", "羽毛球鞋"), ("乒乓", "乒乓球鞋"), ("网球", "网球鞋"),
    ("足球", "足球鞋"), ("高尔", "高尔夫鞋"), ("徒步", "徒步鞋"), ("户外", "户外鞋"),
    ("滑板", "滑板鞋"), ("板鞋", "板鞋"), ("凉鞋", "凉鞋"), ("拖鞋", "拖鞋"),
    ("跑", "跑步鞋"), ("训练", "训练鞋"), ("休闲", "休闲鞋"),
]


def leaf_of(basic_info: str, name: str) -> str:
    """从 '款式: 羽毛球专业比赛鞋' 提炼规范品类；回退到商品名。"""
    style = ""
    if "款式:" in basic_info:
        style = basic_info.split("款式:", 1)[1].split("|", 1)[0].strip()
    for kw, label in LEAF_RULES:
        if kw in style:
            return label
    for kw, label in LEAF_RULES:
        if kw in (name or ""):
            return label
    return "其他"


def load_index():
    with io.open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    seen = {}
    for r in rows:
        spu = str(r.get("spu_id") or "")
        if not spu or spu in seen:
            continue
        path = os.path.join(IMG_DIR, f"{spu}.jpg")
        if not os.path.exists(path):
            continue
        seen[spu] = {
            "spu": spu,
            "product_id": r.get("product_id", ""),
            "name": r.get("name", ""),
            "leaf": leaf_of(r.get("basic_info", ""), r.get("name", "")),
            "path": path,
        }
    return seen


def distort(path: str, mode: str) -> bytes:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    if mode == "resize":
        scale = 448 / max(w, h)
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    elif mode == "jpeg":
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=60)
        return buf.getvalue()
    elif mode == "crop":
        img = img.crop((int(w * 0.06), int(h * 0.06), int(w * 0.94), int(h * 0.94)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def negative_images():
    out = []

    def solid(c):
        img = Image.new("RGB", (400, 400), c)
        return img

    def noise():
        img = Image.new("RGB", (400, 400))
        img.putdata([(random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))
                     for _ in range(400 * 400)])
        return img

    def grad():
        img = Image.new("RGB", (400, 400))
        img.putdata([((x % 400) * 255 // 400, (x // 400) * 255 // 400, 128) for x in range(400 * 400)])
        return img

    def text_logo():
        img = Image.new("RGB", (400, 400), "white")
        ImageDraw.Draw(img).text((30, 180), "LI-NING SALE 50%", fill=(0, 0, 0))
        return img

    for name, img in [("solid_red", solid((220, 30, 30))), ("solid_white", solid((250, 250, 250))),
                      ("noise", noise()), ("gradient", grad()), ("text_logo", text_logo())]:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90)
        out.append((name, buf.getvalue()))
    return out


def spu_of(pid: str) -> str:
    parts = str(pid).split("_")
    return parts[1] if len(parts) >= 2 else ""


def main() -> None:
    index = load_index()
    by_leaf = defaultdict(list)
    for spu, info in index.items():
        by_leaf[info["leaf"]].append(spu)
    print("index spus=", len(index))
    print("leaf distribution:", {k: len(v) for k, v in sorted(by_leaf.items(), key=lambda kv: -len(kv[1]))})

    picks = []
    for leaf, spus in sorted(by_leaf.items(), key=lambda kv: -len(kv[1]))[:6]:
        picks += random.sample(spus, min(5, len(spus)))
    print(f"sample={len(picks)}", flush=True)

    cases = []
    t0 = time.time()
    for spu in picks:
        info = index[spu]
        with open(info["path"], "rb") as f:
            raw = f.read()
        exact = search_by_image(embed_image(raw), top_k=5, score_threshold=0.0)
        pid_top1 = str(exact[0].product_id) if exact else ""
        case = {
            "spu": spu,
            "name": info["name"][:40],
            "leaf": info["leaf"],
            "exact": {
                "top1_spu": spu_of(pid_top1),
                "hit": spu_of(pid_top1) == spu,
                "score": round(exact[0].score, 4) if exact else 0.0,
                "top5_spu_unique": len({spu_of(r.product_id) for r in exact}),
                "top5": [{"spu": spu_of(r.product_id), "score": round(r.score, 4), "name": r.name[:22]} for r in exact],
            },
            "gap": round(exact[0].score - exact[1].score, 4) if len(exact) >= 2 else 0.0,
            "distorted": {},
        }
        for mode in ("resize", "jpeg", "crop"):
            res = search_by_image(embed_image(distort(info["path"], mode)), top_k=5, score_threshold=0.0)
            top1 = str(res[0].product_id) if res else ""
            same_leaf = 0
            for r in res:
                other = index.get(spu_of(r.product_id))
                if other and other["leaf"] == info["leaf"]:
                    same_leaf += 1
            case["distorted"][mode] = {
                "top1_spu": spu_of(top1),
                "hit": spu_of(top1) == spu,
                "score": round(res[0].score, 4) if res else 0.0,
                "same_leaf_top5": same_leaf,
                "top5_spu_unique": len({spu_of(r.product_id) for r in res}),
            }
        cases.append(case)
        print(f"  {spu} {info['leaf']:<6} exact={case['exact']['score']:.3f} hit={case['exact']['hit']} "
              f"jpeg={case['distorted']['jpeg']['score']:.3f}", flush=True)

    # 负样本
    negatives = []
    for name, raw in negative_images():
        res = search_by_image(embed_image(raw), top_k=3, score_threshold=0.0)
        negatives.append({"case": name, "top1_score": round(res[0].score, 4) if res else None,
                          "top1": res[0].name[:30] if res else None})
    print("negatives:", [(n["case"], n["top1_score"]) for n in negatives], flush=True)

    # 混合检索：按品类配对选图与文本
    hybrid = []
    for leaf, q in [("篮球鞋", "篮球鞋"), ("羽毛球鞋", "羽毛球鞋"), ("跑步鞋", "跑鞋")]:
        if not by_leaf.get(leaf):
            continue
        spu = by_leaf[leaf][0]
        with open(index[spu]["path"], "rb") as f:
            ivec = embed_image(f.read())
        res = hybrid_search(image_embedding=ivec, text_embedding=embed_text(q), query=q,
                            top_k=5, rerank_enabled=False)
        hybrid.append({
            "image_leaf": leaf, "query": q,
            "top5": [{"spu": spu_of(r.product_id), "leaf": index.get(spu_of(r.product_id), {}).get("leaf", ""),
                      "score": round(r.score, 5), "src": r.source, "name": r.name[:26]} for r in res],
            "spu_unique": len({spu_of(r.product_id) for r in res}),
        })

    # ---- 汇总 ----
    def vals(mode, key):
        return [c["exact"][key] if mode == "exact" else c["distorted"][mode][key] for c in cases]

    summary = {
        "sample": len(cases),
        "leaf_distribution": {k: len(v) for k, v in by_leaf.items()},
        "hit_rate": {m: round(sum(1 for v in vals(m, "hit") if v) / len(cases), 4)
                     for m in ("exact", "resize", "jpeg", "crop")},
        "score_avg": {m: round(sum(vals(m, "score")) / len(cases), 4) for m in ("exact", "resize", "jpeg", "crop")},
        "score_min": {m: round(min(vals(m, "score")), 4) for m in ("exact", "resize", "jpeg", "crop")},
        "avg_gap": round(sum(c["gap"] for c in cases) / len(cases), 4),
        "same_leaf_top5_avg": {m: round(sum(vals(m, "same_leaf_top5")) / len(cases), 2)
                               for m in ("resize", "jpeg", "crop")},
        "top5_spu_unique_avg": {m: round(sum(vals(m, "top5_spu_unique")) / len(cases), 2)
                                for m in ("exact", "resize", "jpeg", "crop")},
        "negative_top1": {n["case"]: n["top1_score"] for n in negatives},
        "elapsed_s": round(time.time() - t0, 1),
    }
    rep = {"summary": summary, "cases": cases, "negatives": negatives, "hybrid": hybrid}
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)

    print("\n=== SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("\n=== HYBRID ===")
    for h in hybrid:
        print(f"  图={h['image_leaf']} 文本={h['query']} unique={h['spu_unique']}")
        for r in h["top5"][:3]:
            print(f"    {r['score']:.5f} [{r['src']}] {r['leaf']:<6} {r['name'][:22]}")
    print("\nsaved", OUT_JSON)


if __name__ == "__main__":
    main()
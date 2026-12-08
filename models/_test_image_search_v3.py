"""图像检索测试 v3（在 v2 基础上加了「同款不同图」真实场景测试）。

新增 T7：从 CDN 详情接口的 spuDesc（商品长图，与主图不同角度）取图查询，
验证「用户自己拍的照片」这种真实场景能否命中同款 SPU —— 这比原图自命中更有意义。

同时确认 v2 发现的问题已修复：top-5 未去重时只覆盖 1.1 个 SPU（全是同款不同色/码）。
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

import requests  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from rag.embedding import embed_image, embed_text  # noqa: E402
from rag.hybrid_search import hybrid_search  # noqa: E402
from rag.image_search import search_by_image  # noqa: E402

CSV_PATH = os.path.join(PROJECT_ROOT, "models", "shoes_sku.csv")
IMG_DIR = os.path.join(PROJECT_ROOT, "models", "shoe_images")
DETAIL_DIR = os.path.join(PROJECT_ROOT, "models", "shoe_details")
DETAIL_IMG_DIR = os.path.join(PROJECT_ROOT, "models", "shoe_detail_images")
OUT_JSON = os.path.join(PROJECT_ROOT, "models", "image_search_test_v3.json")

random.seed(20261208)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36",
      "Referer": "https://store.lining.com/"}

LEAF_RULES = [
    ("篮球", "篮球鞋"), ("羽毛球", "羽毛球鞋"), ("乒乓", "乒乓球鞋"), ("网球", "网球鞋"),
    ("足球", "足球鞋"), ("高尔", "高尔夫鞋"), ("徒步", "徒步鞋"), ("户外", "户外鞋"),
    ("滑板", "滑板鞋"), ("板鞋", "板鞋"), ("凉鞋", "凉鞋"), ("拖鞋", "拖鞋"),
    ("跑", "跑步鞋"), ("训练", "训练鞋"), ("休闲", "休闲鞋"),
]


def leaf_of(basic_info: str, name: str) -> str:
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


def spu_of(pid: str) -> str:
    parts = str(pid).split("_")
    return parts[1] if len(parts) >= 2 else ""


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
        seen[spu] = {"spu": spu, "product_id": r.get("product_id", ""),
                     "name": r.get("name", ""), "leaf": leaf_of(r.get("basic_info", ""), r.get("name", "")),
                     "path": path}
    return seen


def distort(path: str, mode: str) -> bytes:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    if mode == "resize":
        s = 448 / max(w, h)
        img = img.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
    elif mode == "jpeg":
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=60)
        return buf.getvalue()
    elif mode == "crop":
        img = img.crop((int(w * .06), int(h * .06), int(w * .94), int(h * .94)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def negative_images():
    def solid(c):
        return Image.new("RGB", (400, 400), c)

    def noise():
        im = Image.new("RGB", (400, 400))
        im.putdata([tuple(random.randint(0, 255) for _ in range(3)) for _ in range(400 * 400)])
        return im

    def grad():
        im = Image.new("RGB", (400, 400))
        im.putdata([((x % 400) * 255 // 400, (x // 400) * 255 // 400, 128) for x in range(400 * 400)])
        return im

    def logo():
        im = Image.new("RGB", (400, 400), "white")
        ImageDraw.Draw(im).text((30, 180), "LI-NING SALE 50%", fill=(0, 0, 0))
        return im

    out = []
    for name, im in [("solid_red", solid((220, 30, 30))), ("solid_white", solid((250, 250, 250))),
                     ("noise", noise()), ("gradient", grad()), ("text_logo", logo())]:
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        out.append((name, buf.getvalue()))
    return out


def detail_image_for(spu: str):
    """从 shoe_details/{spu}.json 取 spuDesc 第一张（同款不同图），下载并缓存。"""
    jp = os.path.join(DETAIL_DIR, f"{spu}.json")
    if not os.path.exists(jp):
        return None
    try:
        with open(jp, encoding="utf-8") as f:
            d = json.load(f)
        urls = d.get("spuDesc") or []
        # CDN 详情里 spuDesc 常常是一个「被序列化成字符串的 JSON 数组」，不是 list
        if isinstance(urls, str):
            s = urls.strip()
            urls = json.loads(s) if s.startswith("[") else [s]
        if not urls:
            return None
        urls = [u for u in urls if isinstance(u, str) and u.startswith("http")]
        if not urls:
            return None
        target = urls[-1] if len(urls) > 3 else urls[0]  # 靠后的图通常更接近实拍
        os.makedirs(DETAIL_IMG_DIR, exist_ok=True)
        out = os.path.join(DETAIL_IMG_DIR, f"{spu}.jpg")
        if os.path.exists(out) and os.path.getsize(out) > 1024:
            return out
        r = requests.get(target, headers=UA, timeout=25)
        if r.status_code == 200 and len(r.content) > 1024:
            with open(out, "wb") as f:
                f.write(r.content)
            return out
    except Exception:
        return None
    return None


def main() -> None:
    index = load_index()
    by_leaf = defaultdict(list)
    for spu, info in index.items():
        by_leaf[info["leaf"]].append(spu)
    picks = []
    for leaf, spus in sorted(by_leaf.items(), key=lambda kv: -len(kv[1]))[:6]:
        picks += random.sample(spus, min(5, len(spus)))
    print("index=", len(index), "sample=", len(picks), flush=True)

    cases, t0 = [], time.time()
    for spu in picks:
        info = index[spu]
        with open(info["path"], "rb") as f:
            raw = f.read()
        exact = search_by_image(embed_image(raw), top_k=5)
        case = {
            "spu": spu, "leaf": info["leaf"], "name": info["name"][:40],
            "exact": {"hit": bool(exact) and spu_of(exact[0].product_id) == spu,
                      "score": round(exact[0].score, 4) if exact else 0.0,
                      "n": len(exact),
                      "top5_spu_unique": len({spu_of(r.product_id) for r in exact}),
                      "top5": [{"spu": spu_of(r.product_id), "score": round(r.score, 4)} for r in exact],
                      },
            "distorted": {},
        }
        for mode in ("resize", "jpeg", "crop"):
            res = search_by_image(embed_image(distort(info["path"], mode)), top_k=5)
            same_leaf = sum(1 for r in res if index.get(spu_of(r.product_id), {}).get("leaf") == info["leaf"])
            case["distorted"][mode] = {
                "hit": bool(res) and spu_of(res[0].product_id) == spu,
                "score": round(res[0].score, 4) if res else 0.0,
                "n": len(res), "same_leaf_top5": same_leaf,
                "top5_spu_unique": len({spu_of(r.product_id) for r in res}),
            }
        cases.append(case)
        print(f"  {spu} {info['leaf']:<6} ex={case['exact']['score']:.3f} "
              f"uniq={case['exact']['top5_spu_unique']}", flush=True)

    # T5 负样本
    negatives = []
    for name, raw in negative_images():
        res = search_by_image(embed_image(raw), top_k=3, score_threshold=0.75)
        negatives.append({"case": name, "hits_at_075": len(res),
                          "top1_raw": round(search_by_image(embed_image(raw), top_k=1,
                                                            score_threshold=0.0)[0].score, 4)})
    print("negatives:", [(n["case"], n["top1_raw"], n["hits_at_075"]) for n in negatives], flush=True)

    # T7 同款不同图（spuDesc 实拍图）
    detail_cases = []
    cand = [s for s in index if os.path.exists(os.path.join(DETAIL_DIR, f"{s}.json"))]
    for spu in random.sample(cand, min(10, len(cand))):
        p = detail_image_for(spu)
        if not p:
            continue
        with open(p, "rb") as f:
            vec = embed_image(f.read())
        res = search_by_image(vec, top_k=5)
        spus = [spu_of(r.product_id) for r in res]
        rank = spus.index(spu) + 1 if spu in spus else 0
        detail_cases.append({
            "spu": spu, "leaf": index[spu]["leaf"],
            "top1_score": round(res[0].score, 4) if res else 0.0,
            "rank_of_true": rank, "hit_top1": rank == 1, "hit_top5": rank > 0,
            "top5": [{"spu": s2, "score": round(r.score, 4),
                      "leaf": index.get(s2, {}).get("leaf", "")} for s2, r in zip(spus, res)],
        })
        print(f"  detail {spu} rank={rank} score={detail_cases[-1]['top1_score']:.3f}", flush=True)

    # T6 混合检索
    hybrid = []
    for leaf, q in [("篮球鞋", "篮球鞋"), ("羽毛球鞋", "羽毛球鞋"), ("跑步鞋", "跑鞋")]:
        if not by_leaf.get(leaf):
            continue
        spu = by_leaf[leaf][0]
        with open(index[spu]["path"], "rb") as f:
            ivec = embed_image(f.read())
        res = hybrid_search(image_embedding=ivec, text_embedding=embed_text(q), query=q,
                            top_k=5, rerank_enabled=False)
        spus = [spu_of(r.product_id) for r in res]
        hybrid.append({"image_leaf": leaf, "query": q,
                       "top5_spu_unique": len(set(spus)),
                       "same_leaf": sum(1 for s in spus if index.get(s, {}).get("leaf") == leaf),
                       "top5": [{"spu": s, "leaf": index.get(s, {}).get("leaf", ""), "score": round(r.score, 5)}
                                for s, r in zip(spus, res)]})

    def rate(node_key, mode=None):
        vals = []
        for c in cases:
            node = c["exact"] if mode is None else c["distorted"][mode]
            vals.append(node[node_key])
        return vals

    summary = {
        "sample": len(cases),
        "hit_rate": {m: round(sum(1 for v in rate("hit", m) if v) / len(cases), 3)
                     for m in (None, "resize", "jpeg", "crop") if m is not None},
        "hit_rate_exact": round(sum(1 for v in rate("hit") if v) / len(cases), 3),
        "score_min": {m: round(min(rate("score", m)), 4) for m in (None, "resize", "jpeg", "crop") if m is not None},
        "top5_spu_unique_avg": round(sum(rate("top5_spu_unique")) / len(cases), 2),
        "top5_spu_unique_avg_jpeg": round(sum(rate("top5_spu_unique", "jpeg")) / len(cases), 2),
        "same_leaf_top5_avg": round(sum(rate("same_leaf_top5", "jpeg")) / len(cases), 2),
        "detail_same_style": {
            "n": len(detail_cases),
            "top1": sum(1 for d in detail_cases if d["hit_top1"]),
            "top5": sum(1 for d in detail_cases if d["hit_top5"]),
            "scores": [d["top1_score"] for d in detail_cases],
        },
        "negative_max_score": max(n["top1_raw"] for n in negatives),
        "negative_hits_at_075": sum(n["hits_at_075"] for n in negatives),
        "elapsed_s": round(time.time() - t0, 1),
    }
    rep = {"summary": summary, "cases": cases, "negatives": negatives,
           "detail_cases": detail_cases, "hybrid": hybrid}
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("\n=== HYBRID ===")
    for h in hybrid:
        print(f"  图={h['image_leaf']} 文本={h['query']} unique={h['top5_spu_unique']} "
              f"same_leaf={h['same_leaf']}/5")
        for r in h["top5"][:3]:
            print(f"    {r['score']:.5f} {r['leaf']:<6} {r['spu']}")
    print("\nsaved", OUT_JSON)


if __name__ == "__main__":
    main()
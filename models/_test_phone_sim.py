"""模拟手机实拍：旋转 + 换背景 + 亮度/对比度 + JPEG 压缩，检验检索是否仍命中。

比 spuDesc 详情长图更接近真实场景（长图是多图层营销图，与白底主图语义差异大，不适合验证）。
"""

import io
import json
import os
import random
import sys

sys.path.insert(0, r"D:\Project\aagent-ccat\models")

from PIL import Image, ImageEnhance  # noqa: E402

from _test_image_search_v3 import load_index, spu_of  # noqa: E402
from rag.embedding import embed_image  # noqa: E402
from rag.image_search import search_by_image  # noqa: E402

random.seed(7)


def phone_sim(path: str) -> bytes:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    # 1. 旋转（模拟手持角度）
    angle = random.choice([-10, -6, 6, 10])
    img = img.rotate(angle, expand=True, resample=Image.BICUBIC, fillcolor=(238, 238, 238))
    # 2. 换背景（手机拍到的桌面/地面）
    bg = random.choice([(235, 235, 232), (200, 205, 210), (245, 240, 230)])
    canvas = Image.new("RGB", (int(img.width * 1.25), int(img.height * 1.25)), bg)
    canvas.paste(img, ((canvas.width - img.width) // 2, (canvas.height - img.height) // 2))
    # 3. 亮度/对比度扰动
    canvas = ImageEnhance.Brightness(canvas).enhance(random.uniform(0.85, 1.15))
    canvas = ImageEnhance.Contrast(canvas).enhance(random.uniform(0.9, 1.1))
    # 4. 缩小 + JPEG 压缩
    s = 512 / max(canvas.size)
    canvas = canvas.resize((int(canvas.width * s), int(canvas.height * s)), Image.LANCZOS)
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=70)
    return buf.getvalue()


if __name__ == "__main__":
    index = load_index()
    spus = random.sample(list(index), 15)
    out = []
    for spu in spus:
        vec = embed_image(phone_sim(index[spu]["path"]))
        res = search_by_image(vec, top_k=5)
        got = [spu_of(r.product_id) for r in res]
        rank = got.index(spu) + 1 if spu in got else 0
        out.append({"spu": spu, "leaf": index[spu]["leaf"], "rank": rank,
                    "top1_score": round(res[0].score, 4) if res else 0.0,
                    "top5_leaf": [index.get(s, {}).get("leaf", "") for s in got]})
        print(f"  {spu} {index[spu]['leaf']:<6} rank={rank} top1={out[-1]['top1_score']:.3f}", flush=True)

    n = len(out)
    summary = {
        "n": n,
        "top1_hit_rate": round(sum(1 for o in out if o["rank"] == 1) / n, 3),
        "top3_hit_rate": round(sum(1 for o in out if 0 < o["rank"] <= 3) / n, 3),
        "top5_hit_rate": round(sum(1 for o in out if o["rank"] > 0) / n, 3),
        "avg_top1_score": round(sum(o["top1_score"] for o in out) / n, 4),
        "miss": [o["spu"] for o in out if o["rank"] == 0],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    with open(r"D:\Project\aagent-ccat\models\phone_sim_test.json", "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "cases": out}, f, ensure_ascii=False, indent=1)
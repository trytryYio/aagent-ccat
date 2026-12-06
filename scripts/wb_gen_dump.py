"""生成导出 window.__pull.items 的 webbridge 请求（分块，避免单次响应过大）。"""

import json
import os

TEMP = os.environ.get("TEMP", "/tmp")
OUT_DIR = os.path.join(TEMP, "wb_dump_req")
os.makedirs(OUT_DIR, exist_ok=True)

CHUNK = 400
TOTAL_EXPECTED = 3000
N = (TOTAL_EXPECTED + CHUNK - 1) // CHUNK

CODE_TMPL = (
    "(() => {{ const a = window.__pull && window.__pull.items ? window.__pull.items : []; "
    "return JSON.stringify({{total: a.length, from: {start}, items: a.slice({start}, {end})}}); }})()"
)

for i in range(N):
    start = i * CHUNK
    end = start + CHUNK
    body = {
        "action": "evaluate",
        "args": {"code": CODE_TMPL.format(start=start, end=end)},
        "session": "lining-data-refresh",
    }
    with open(os.path.join(OUT_DIR, f"wb-dump-{i + 1:02d}.json"), "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False)

print(f"generated {N} dump requests -> {OUT_DIR}")

"""李宁商品详情批量抓取（CDN 静态接口版）。

端点（详情页实际加载的那个，GET 即可、无鉴权、不受 WAF 影响）：
  https://cdns.lining.com/goodsg/v1/goods-jh-query/spu/static/{saasId}/4/{spuId}/detail
      ?source=4&saasId={saasId}

返回 data 里含：title / outerId / color / marketPrice / salePrice / spuImageList /
skuList / displayTechList / otherList / basicInfoMap / spuDesc（详情图 URL 数组）/
intro（商品介绍 HTML）/ categoryPath / spuSizeTable 等。

产出：
  %TEMP%/wb_detail_dump/details.jsonl            逐条追加（断点续跑用）
  %TEMP%/wb_detail_dump/dump-{NNN}.resp.json     每 300 条一个分块（webbridge 信封格式，
                                                 供 scripts/merge_details.py 读取）
  rag/data/lining_details.json                   汇总（由 merge_details.py 生成）

用法：
  python scripts/scrape_lining_details.py [--limit N] [--offset N] [--workers 4]
                                         [--delay 0.15] [--spu-ids 12268485,11978985]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(PROJECT, "rag", "data", "products.csv")
TEMP = os.environ.get("TEMP", "/tmp")
DUMP_DIR = os.path.join(TEMP, "wb_detail_dump")
JSONL_PATH = os.path.join(DUMP_DIR, "details.jsonl")

SAAS_ID = "8324992625302181585"
URL_TMPL = ("https://cdns.lining.com/goodsg/v1/goods-jh-query/spu/static/"
            "{saas}/4/{spu}/detail?source=4&saasId={saas}")
HEADERS = {
    "device-type": "pc",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://store.lining.com/goods/detail",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0"),
}

_print_lock = threading.Lock()


def log(msg: str) -> None:
    with _print_lock:
        print(msg, flush=True)


def strip_html(html: str) -> str:
    if not html:
        return ""
    txt = re.sub(r"<br\s*/?>", "\n", html, flags=re.I)
    txt = re.sub(r"</p>|</div>|</li>", "\n", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = txt.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    lines = [ln.strip() for ln in txt.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


def parse_detail(data: dict) -> dict:
    """把 CDN 详情 JSON 的 data 归一成我们要的四个字段。"""
    basic = data.get("basicInfoMap") or {}
    if isinstance(basic, dict) and basic:
        basic_info = " | ".join(f"{k}: {v}" for k, v in basic.items() if v)
    else:
        basic_info = ""

    intro = strip_html(data.get("intro") or "")
    if not intro:
        intro = strip_html(data.get("spuDescText") or "")

    imgs: list[str] = []
    raw_desc = data.get("spuDesc")
    if isinstance(raw_desc, str) and raw_desc.strip().startswith("["):
        try:
            raw_desc = json.loads(raw_desc)
        except Exception:  # noqa: BLE001
            raw_desc = []
    if isinstance(raw_desc, list):
        for it in raw_desc:
            if isinstance(it, str) and it.startswith("http"):
                imgs.append(it)
            elif isinstance(it, dict):
                u = it.get("url") or it.get("src") or it.get("imageUrl")
                if isinstance(u, str) and u.startswith("http"):
                    imgs.append(u)

    # 没有 spuDesc 时退回图册（去掉缩略图）
    if not imgs:
        for u in data.get("spuImageList") or []:
            if isinstance(u, str) and u.startswith("http"):
                imgs.append(u)

    tech = []
    for t in data.get("displayTechList") or []:
        if isinstance(t, dict) and t.get("labelName"):
            tech.append(t["labelName"])

    return {
        "basic_info": basic_info,
        "introduction": intro,
        "detail_images": imgs,
        "title": data.get("title") or "",
        "outer_id": data.get("outerId") or "",
        "color": data.get("color") or "",
        "tech": tech,
        "sale_price": data.get("salePrice"),
        "market_price": data.get("marketPrice"),
        "on_shelf": data.get("onShelf"),
        "total_stock": data.get("totalStock"),
    }


def fetch_one(spu: str, delay: float, retries: int = 3) -> dict:
    url = URL_TMPL.format(saas=SAAS_ID, spu=spu)
    last_err = ""
    for attempt in range(retries):
        try:
            if delay:
                time.sleep(delay + random.random() * delay)
            r = requests.get(url, headers=HEADERS, timeout=(6, 20))
            if r.status_code != 200:
                last_err = f"http_{r.status_code}"
            else:
                payload = r.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, dict):
                    last_err = "empty_data"
                else:
                    rec = parse_detail(data)
                    rec.update({
                        "spu_id": spu,
                        "source_url": f"https://store.lining.com/goods/detail?spuId={spu}",
                        "fetched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                        "status": "ok",
                    })
                    return rec
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {str(e)[:80]}"
        time.sleep(1.5 * (attempt + 1) + random.random())
    return {
        "spu_id": spu,
        "basic_info": "",
        "introduction": "",
        "detail_images": [],
        "source_url": f"https://store.lining.com/goods/detail?spuId={spu}",
        "fetched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "status": "failed",
        "error": last_err,
    }


def load_done() -> set[str]:
    done: set[str] = set()
    if os.path.isfile(JSONL_PATH):
        with open(JSONL_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                if rec.get("status") == "ok" and (rec.get("basic_info") or rec.get("introduction")):
                    done.add(str(rec.get("spu_id")))
    return done


def read_spu_ids(limit: int, offset: int, only: str) -> list[str]:
    if only:
        return [x.strip() for x in only.split(",") if x.strip()]
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = [str(r.get("spu_id") or "").strip() for r in rows]
    ids = [i for i in ids if i]
    return ids[offset:offset + limit if limit else None]


def write_chunks(records: list[dict], size: int = 300) -> list[str]:
    """把结果按 300 条一块写成 webbridge 信封格式，方便 merge_details.py 读。"""
    os.makedirs(DUMP_DIR, exist_ok=True)
    paths = []
    for seq, start in enumerate(range(0, len(records), size), start=1):
        chunk = records[start:start + size]
        obj = {}
        for rec in chunk:
            obj[rec["spu_id"]] = {
                "spuId": rec["spu_id"],
                "basic_info": rec.get("basic_info") or "",
                "introduction": rec.get("introduction") or "",
                "detail_images": rec.get("detail_images") or [],
                "source_url": rec.get("source_url") or "",
                "fetched_at": rec.get("fetched_at") or "",
            }
        path = os.path.join(DUMP_DIR, f"dump-{seq:03d}.resp.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"ok": True, "data": {"value": json.dumps(obj, ensure_ascii=False)}},
                      f, ensure_ascii=False)
        paths.append(path)
    return paths


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="0 = 全部")
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--delay", type=float, default=0.15, help="每个请求前的基础延迟（秒，另有 jitter）")
    ap.add_argument("--spu-ids", default="", help="逗号分隔，只抓这些 spuId")
    ap.add_argument("--fresh", action="store_true", help="忽略已有 JSONL 的断点")
    ap.add_argument("--chunk-only", action="store_true", help="只重写分块，不抓取")
    args = ap.parse_args()

    os.makedirs(DUMP_DIR, exist_ok=True)
    spu_ids = read_spu_ids(args.limit, args.offset, args.spu_ids)
    log(f"[info] 目标 SKU {len(spu_ids)} 个, workers={args.workers}, delay={args.delay}")

    if args.chunk_only:
        recs = []
        if os.path.isfile(JSONL_PATH):
            with open(JSONL_PATH, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            recs.append(json.loads(line))
                        except Exception:  # noqa: BLE001
                            pass
        paths = write_chunks(recs)
        log(f"[done] 重写分块 {len(paths)} 个 -> {DUMP_DIR}")
        return 0

    done = set() if args.fresh else load_done()
    todo = [s for s in spu_ids if s not in done]
    log(f"[info] 已有可复用 {len(spu_ids) - len(todo)} 条, 本轮待抓 {len(todo)} 条")

    t0 = time.time()
    ok = fail = 0
    new_recs: list[dict] = []
    lock = threading.Lock()

    with open(JSONL_PATH, "a", encoding="utf-8") as fout:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {pool.submit(fetch_one, s, args.delay): s for s in todo}
            for i, fut in enumerate(as_completed(futs), start=1):
                rec = fut.result()
                with lock:
                    fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fout.flush()
                    new_recs.append(rec)
                    if rec.get("status") == "ok" and (rec.get("basic_info") or rec.get("introduction")):
                        ok += 1
                    else:
                        fail += 1
                if i % 100 == 0 or i == len(todo):
                    el = time.time() - t0
                    rate = i / el if el else 0
                    log(f"[progress] {i}/{len(todo)} ok={ok} fail={fail} "
                        f"{rate:.1f} req/s elapsed={el/60:.1f}min")

    el = time.time() - t0
    log(f"[done] 本轮 ok={ok} fail={fail} 用时 {el/60:.1f} 分钟 ({ok/(el or 1):.2f} req/s)")

    # 全量重写分块（含历史）
    all_recs = []
    if os.path.isfile(JSONL_PATH):
        with open(JSONL_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        all_recs.append(json.loads(line))
                    except Exception:  # noqa: BLE001
                        pass
    # 同一 spuId 保留最后一条
    latest: dict[str, dict] = {}
    for rec in all_recs:
        latest[str(rec.get("spu_id"))] = rec
    merged = [latest[k] for k in sorted(latest)]
    paths = write_chunks(merged)
    log(f"[done] 分块 {len(paths)} 个 -> {DUMP_DIR}（共 {len(merged)} 条）")

    if fail:
        failed = [r for r in new_recs if r.get("status") != "ok"]
        for r in failed[:10]:
            log(f"[fail] {r['spu_id']}: {r.get('error')}")
        log(f"[warn] {fail} 条失败，可重跑同一命令（断点续跑会自动跳过成功的）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

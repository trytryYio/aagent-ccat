"""下载 sentence-transformers/clip-ViT-B-32 到 models/clip-ViT-B-32（用于图片向量化）。

hf-mirror 单连接不稳定，用 Range 多线程 + 断点续传拿 605MB 的 0_CLIPModel/pytorch_model.bin。
目录结构按 SentenceTransformer 要求铺平（0_CLIPModel/* -> clip-ViT-B-32/*）。
"""

import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

BASE = "https://hf-mirror.com"
REPO = "sentence-transformers/clip-ViT-B-32"
DEST = r"D:\Project\aagent-ccat\models\clip-ViT-B-32"
WEIGHT = "0_CLIPModel/pytorch_model.bin"
WEIGHT_SIZE = 605266175
CHUNKS = 8
CHUNK_MB = 16

SMALL = [
    "config_sentence_transformers.json",
    "modules.json",
    "0_CLIPModel/config.json",
    "0_CLIPModel/preprocessor_config.json",
    "0_CLIPModel/tokenizer_config.json",
    "0_CLIPModel/special_tokens_map.json",
    "0_CLIPModel/vocab.json",
    "0_CLIPModel/merges.txt",
]


def url_of(name: str) -> str:
    return f"{BASE}/{REPO}/resolve/main/{name}"


def download_range(out_part: str, start: int, end: int, label: str) -> None:
    expected = end - start + 1
    for attempt in range(1, 10):
        done = os.path.getsize(out_part) if os.path.exists(out_part) else 0
        if done >= expected:
            return
        headers = {"Range": f"bytes={start + done}-{end}"}
        try:
            with requests.get(url_of(WEIGHT), headers=headers, stream=True, timeout=(30, 120)) as r:
                if r.status_code not in (206, 200):
                    raise RuntimeError(f"HTTP {r.status_code}")
                mode = "ab" if done else "wb"
                with open(out_part, mode) as f:
                    for chunk in r.iter_content(1024 * 256):
                        if chunk:
                            f.write(chunk)
                            done += len(chunk)
            if os.path.getsize(out_part) >= expected:
                return
        except Exception as e:
            print(f"  {label}: attempt {attempt} fail {type(e).__name__}", flush=True)
            time.sleep(2)
    raise RuntimeError(f"chunk failed: {label}")


def download_small(name: str) -> None:
    out = os.path.join(DEST, name.replace("0_CLIPModel/", ""))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    for _ in range(5):
        try:
            r = requests.get(url_of(name), timeout=60)
            if r.status_code == 200:
                with open(out, "wb") as f:
                    f.write(r.content)
                return
        except Exception:
            time.sleep(2)
    raise RuntimeError(f"small file failed: {name}")


def main() -> None:
    os.makedirs(DEST, exist_ok=True)
    for name in SMALL:
        download_small(name)
        print("ok", name, flush=True)

    weight_out = os.path.join(DEST, "pytorch_model.bin")
    if os.path.exists(weight_out) and os.path.getsize(weight_out) == WEIGHT_SIZE:
        print("weight already complete", flush=True)
    else:
        tmpdir = weight_out + ".chunks"
        os.makedirs(tmpdir, exist_ok=True)
        chunk = CHUNK_MB * 1024 * 1024
        ranges = [(i, min(i + chunk - 1, WEIGHT_SIZE - 1)) for i in range(0, WEIGHT_SIZE, chunk)]
        print(f"parallel weight: {len(ranges)} chunks, {WEIGHT_SIZE/1e6:.0f}MB", flush=True)
        started = time.time()
        with ThreadPoolExecutor(max_workers=CHUNKS) as ex:
            futs = {
                ex.submit(download_range, os.path.join(tmpdir, f"part{i:04d}"), s, e, f"#{i}"): i
                for i, (s, e) in enumerate(ranges)
            }
            for fut in as_completed(futs):
                fut.result()
        print(f"download done in {time.time()-started:.1f}s, merging...", flush=True)
        merging = weight_out + ".merging"
        with open(merging, "wb") as wf:
            for i in range(len(ranges)):
                with open(os.path.join(tmpdir, f"part{i:04d}"), "rb") as rf:
                    wf.write(rf.read())
        got = os.path.getsize(merging)
        if got != WEIGHT_SIZE:
            print(f"SIZE MISMATCH got={got} expected={WEIGHT_SIZE}", flush=True)
            return
        os.replace(merging, weight_out)
        shutil.rmtree(tmpdir, ignore_errors=True)
        print(f"DONE weight {got/1e6:.0f}MB", flush=True)

    print("CLIP READY", flush=True)


if __name__ == "__main__":
    main()
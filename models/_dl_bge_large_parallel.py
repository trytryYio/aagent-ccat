"""并行分块下载 BAAI/bge-large-zh-v1.5 的 pytorch_model.bin（1024d 中文向量模型）。

与 _download_bge_m3_parallel.py 同思路：Range 多线程 + 断点续传 + 失败重试，
但目标换成 1.24GB 的 bge-large-zh-v1.5，体积小一半，CPU 推理也更快。
"""

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

BASE = "https://hf-mirror.com"
URL = f"{BASE}/BAAI/bge-large-zh-v1.5/resolve/main/pytorch_model.bin"
DEST = r"D:\Project\aagent-ccat\models\bge-large-zh-v1.5\pytorch_model.bin"
SIZE = 1302220525
CHUNKS = 8
CHUNK_MB = 16


def download_range(out_part: str, start: int, end: int, label: str) -> None:
    expected = end - start + 1
    for attempt in range(1, 8):
        done = os.path.getsize(out_part) if os.path.exists(out_part) else 0
        if done >= expected:
            return
        headers = {"Range": f"bytes={start + done}-{end}"}
        try:
            with requests.get(URL, headers=headers, stream=True, timeout=(30, 120)) as r:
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


def main() -> None:
    tmpdir = DEST + ".chunks"
    os.makedirs(tmpdir, exist_ok=True)
    chunk = CHUNK_MB * 1024 * 1024
    ranges = [(i, min(i + chunk - 1, SIZE - 1)) for i in range(0, SIZE, chunk)]
    print(f"parallel pytorch_model.bin: {len(ranges)} chunks, {SIZE/1e9:.2f} GB", flush=True)
    started = time.time()
    with ThreadPoolExecutor(max_workers=CHUNKS) as ex:
        futs = {
            ex.submit(download_range, os.path.join(tmpdir, f"part{i:04d}"), s, e, f"#{i}"): i
            for i, (s, e) in enumerate(ranges)
        }
        for fut in as_completed(futs):
            fut.result()
    print(f"download done in {time.time()-started:.1f}s, merging...", flush=True)
    merging = DEST + ".merging"
    with open(merging, "wb") as wf:
        for i in range(len(ranges)):
            with open(os.path.join(tmpdir, f"part{i:04d}"), "rb") as rf:
                wf.write(rf.read())
    got = os.path.getsize(merging)
    if got != SIZE:
        print(f"SIZE MISMATCH got={got} expected={SIZE}", flush=True)
        return
    os.replace(merging, DEST)
    print(f"DONE {got/1e6:.1f}MB", flush=True)
    for f in os.listdir(tmpdir):
        os.remove(os.path.join(tmpdir, f))
    os.rmdir(tmpdir)


if __name__ == "__main__":
    main()

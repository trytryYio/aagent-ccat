"""并行分块下载 BGE-M3 大文件（hf-mirror 单连接偏慢，用 Range 多线程加速）。"""
import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

BASE = "https://hf-mirror.com"
REPO = "BAAI/bge-m3"
DEST = r"D:\Project\aagent-ccat\models\bge-m3"
CHUNKS = 8
CHUNK_MB = 32


def get_siblings():
    meta = requests.get(f"{BASE}/api/models/{REPO}?blobs=true", timeout=30).json()
    return meta.get("siblings", [])


def download_range(url: str, out_part: str, start: int, end: int, size: int, label: str) -> None:
    expected = end - start + 1
    for attempt in range(1, 8):
        if os.path.exists(out_part) and os.path.getsize(out_part) > expected:
            print(f"  {label}: oversize part, remove and restart", flush=True)
            os.remove(out_part)
        done = os.path.getsize(out_part) if os.path.exists(out_part) else 0
        if done >= expected:
            if done == expected:
                return
            os.remove(out_part)
            done = 0
        headers = {"Range": f"bytes={start + done}-{end}"}
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(30, 300)) as r:
                if r.status_code == 416:
                    print(f"  {label}: 416, restart chunk", flush=True)
                    if os.path.exists(out_part):
                        os.remove(out_part)
                    continue
                if r.status_code == 200 and not (start == 0 and end == size - 1 and done == 0):
                    # 服务端忽略 Range 返回整文件：这种情况下 append 会写错内容
                    raise RuntimeError("server ignored Range (HTTP 200)")
                r.raise_for_status()
                mode = "ab" if done else "wb"
                with open(out_part, mode) as f:
                    for chunk in r.iter_content(1024 * 512):
                        if chunk:
                            f.write(chunk)
                            done += len(chunk)
            if os.path.getsize(out_part) > expected:
                print(f"  {label}: part oversize {os.path.getsize(out_part)}/{expected}, restart", flush=True)
                os.remove(out_part)
                continue
            if os.path.getsize(out_part) == expected:
                return
            print(f"  {label}: partial {os.path.getsize(out_part)}/{expected}, retry", flush=True)
        except Exception as e:
            print(f"  {label}: attempt {attempt} fail {type(e).__name__}: {e}", flush=True)
            time.sleep(3)
    raise RuntimeError(f"chunk failed: {label}")


def download_file(fn: str, size: int) -> bool:
    out = os.path.join(DEST, fn.replace("/", "_"))
    if size and os.path.exists(out) and os.path.getsize(out) == size:
        print("skip existing", fn, flush=True)
        return True
    url = f"{BASE}/{REPO}/resolve/main/{fn}?download=true"
    tmpdir = out + ".chunks"
    os.makedirs(tmpdir, exist_ok=True)
    if size < 50 * 1024 * 1024:
        return download_range(url, out, 0, size - 1, size, fn) or _small(out, tmpdir, fn, url, size)
    chunk = 1 << 20
    chunk = CHUNK_MB * chunk
    ranges = [(i, min(i + chunk - 1, size - 1)) for i in range(0, size, chunk)]
    print(f"parallel {fn}: {len(ranges)} chunks, {size/1e9:.2f} GB", flush=True)
    started = time.time()
    try:
        with ThreadPoolExecutor(max_workers=CHUNKS) as ex:
            futs = {
                ex.submit(download_range, url, os.path.join(tmpdir, f"part{i:04d}"), s, e, size, f"{fn}#{i}"): i
                for i, (s, e) in enumerate(ranges)
            }
            for fut in as_completed(futs):
                fut.result()
    except Exception as e:
        print("download error:", e, flush=True)
        return False

    # 合并前逐个校验 chunk 完整性，缺失/不足的回退为串行补下
    for i, (s, e) in enumerate(ranges):
        part = os.path.join(tmpdir, f"part{i:04d}")
        expected = e - s + 1
        if not os.path.exists(part) or os.path.getsize(part) != expected:
            print(f"  repair chunk {i} ({os.path.getsize(part) if os.path.exists(part) else 0}/{expected})", flush=True)
            try:
                download_range(url, part, s, e, size, f"{fn}#repair{i}")
            except Exception as ex:
                print("  repair failed:", ex, flush=True)
                return False

    # 流式合并，避免一次性读入 32MB 块
    with open(out + ".merging", "wb") as wf:
        for i, (s, e) in enumerate(ranges):
            with open(os.path.join(tmpdir, f"part{i:04d}"), "rb") as rf:
                while True:
                    buf = rf.read(1024 * 1024)
                    if not buf:
                        break
                    wf.write(buf)
    os.replace(out + ".merging", out)
    got = os.path.getsize(out)
    print(f"DONE {fn} {got/1e6:.1f}MB / expected {size/1e6:.1f}MB in {time.time()-started:.1f}s", flush=True)
    for f in os.listdir(tmpdir):
        os.remove(os.path.join(tmpdir, f))
    os.rmdir(tmpdir)
    return got == size


def _small(out, tmpdir, fn, url, size):
    return os.path.exists(out) and os.path.getsize(out) == size


def main() -> None:
    os.makedirs(DEST, exist_ok=True)
    keep = []
    for s in get_siblings():
        fn = s.get("rfilename", "")
        low = fn.lower()
        if any(x in low for x in ("onnx", "openvino", "imgs/", "collections/")):
            continue
        if low.endswith((".json", ".txt", ".bin", ".safetensors", ".model")):
            keep.append((fn, s.get("size") or 0))
    for fn, size in keep:
        print("target", fn, size, flush=True)
        if size >= 50 * 1024 * 1024:
            if not download_file(fn, size):
                print("FAILED", fn, flush=True)
                return
        else:
            part = os.path.join(DEST, fn.replace("/", "_"))
            download_range(f"{BASE}/{REPO}/resolve/main/{fn}?download=true", part, 0, size - 1, size, fn)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    main()

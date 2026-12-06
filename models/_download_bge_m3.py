"""从 hf-mirror 断点续传下载 BGE-M3 模型文件（python 进程对 D:\\models 无写权限，落到项目 models/）。"""
import os
import time

import requests

BASE = "https://hf-mirror.com"
REPO = "BAAI/bge-m3"
DEST = r"D:\Project\aagent-ccat\models\bge-m3"
SKIP_PARTS = ("onnx", "openvino", "imgs/", "collections/")


def download(fn: str, size: int) -> bool:
    out = os.path.join(DEST, fn.replace("/", "_"))
    if size and os.path.exists(out) and os.path.getsize(out) == size:
        print("skip existing", fn, flush=True)
        return True
    url = f"{BASE}/{REPO}/resolve/main/{fn}?download=true"
    part = out + ".part"
    for attempt in range(1, 9):
        resume = os.path.getsize(part) if os.path.exists(part) else 0
        if size and resume > size:
            os.remove(part)
            resume = 0
        headers = {"Range": f"bytes={resume}-"} if resume else {}
        try:
            mode = "ab" if resume else "wb"
            with requests.get(url, headers=headers, stream=True, timeout=(30, 600)) as r:
                if r.status_code == 416:
                    print("416 range not satisfiable, restart", fn, flush=True)
                    if os.path.exists(part):
                        os.remove(part)
                    continue
                r.raise_for_status()
                done = resume
                last_print = done
                with open(part, mode) as f:
                    for chunk in r.iter_content(1024 * 1024):
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if done - last_print >= 200 * 1024 * 1024:
                            last_print = done
                            print(f"  {fn}: {done/1e9:.2f}/{size/1e9:.2f} GB (attempt {attempt})", flush=True)
            if size and os.path.getsize(part) != size:
                print(f"  {fn}: partial {os.path.getsize(part)}/{size}, retry", flush=True)
                continue
            os.replace(part, out)
            print(f"DONE {fn} {os.path.getsize(out)/1e6:.1f} MB", flush=True)
            return True
        except Exception as e:
            print(f"  {fn}: attempt {attempt} failed: {type(e).__name__}: {e}", flush=True)
            time.sleep(5)
    print("FAILED", fn, flush=True)
    return False


def main() -> None:
    os.makedirs(DEST, exist_ok=True)
    meta = requests.get(f"{BASE}/api/models/{REPO}?blobs=true", timeout=30).json()
    keep = []
    for s in meta.get("siblings", []):
        fn = s.get("rfilename", "")
        low = fn.lower()
        if any(x in low for x in SKIP_PARTS):
            continue
        if low.endswith((".json", ".txt", ".bin", ".safetensors", ".model")):
            keep.append((fn, s.get("size") or 0))
    print("files:", len(keep), "total GB:", round(sum(z for _, z in keep) / 1e9, 2), flush=True)
    ok_all = True
    for fn, size in keep:
        if not download(fn, size):
            ok_all = False
    print("ALL_OK" if ok_all else "SOME_FAILED", flush=True)


if __name__ == "__main__":
    main()

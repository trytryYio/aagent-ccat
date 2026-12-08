"""只跑图片下载（不等 CLIP 模型）：1114 张鞋主图 -> models/shoe_images/。"""

import sys

sys.path.insert(0, r"D:\Project\aagent-ccat\models")

from _ingest_image_vectors import download_images, load_rows, spu_images  # noqa: E402

if __name__ == "__main__":
    images = spu_images(load_rows())
    print("unique images:", len(images), flush=True)
    download_images(images)
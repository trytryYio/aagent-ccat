import os

# 解决国内下载 Hugging Face 模型慢或失败的问题
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

# 本地 CLIP 模型目录（已离线下载到 D:\project\Agent\models\clip-ViT-B-32）
# 优先用本地路径加载，避免联网拉取模型时失败导致 embed_image 返回空
_LOCAL_CLIP_DIR = os.environ.get(
    "CLIP_MODEL_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "clip-ViT-B-32"),
)

import io
import logging
import requests
from typing import List
from PIL import Image

# 兜底加载 backend/.env（rag 脚本独立运行时也能读到 DASHSCOPE_API_KEY）
try:
    from dotenv import load_dotenv
    _ENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", ".env")
    if os.path.exists(_ENV):
        load_dotenv(_ENV, override=False)
except Exception:
    pass

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DASHSCOPE_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
EMBED_MODEL = os.environ.get("EMBED_MODEL", "text-embedding-v3")
EMBED_DIM = int(os.environ.get("EMBED_DIM", "1024"))

# 文本向量化后端：
# - auto（默认）：有 DASHSCOPE_API_KEY 时走阿里云 text-embedding-v3，否则本地 BGE-M3
# - dashscope：强制云端（无 key 时报错返回空向量）
# - local：强制本地 BGE-M3（1024d，离线可用，无需任何 API Key）
EMBED_PROVIDER = os.environ.get("EMBED_PROVIDER", "auto").strip().lower()
# 本地文本模型目录：默认项目根 models/bge-m3；不存在时回退到 HF 仓库名（走 HF_ENDPOINT 镜像）
_LOCAL_TEXT_DIR = os.environ.get(
    "LOCAL_TEXT_MODEL",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "bge-m3"),
)
_LOCAL_TEXT_NAME = os.environ.get("LOCAL_TEXT_MODEL_NAME", "BAAI/bge-m3")


class EmbeddingEngine:
    """
    文本向量化：阿里云 DashScope text-embedding-v3（云端，用 DASHSCOPE_API_KEY）
    图片向量化：本地 CLIP clip-ViT-B-32（512d，延迟加载）
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self):
        self.device = None  # 延迟到首次加载模型时检测
        self._api_key = os.environ.get("DASHSCOPE_API_KEY", "")
        self.clip_model = None  # CLIP 延迟加载（仅图片向量化时）
        self.text_model = None  # 本地 BGE-M3 延迟加载（无 DashScope key / EMBED_PROVIDER=local 时使用）

    # ---- 文本向量化：云端 DashScope / 本地 BGE-M3 双后端 ----
    def _use_dashscope(self) -> bool:
        if EMBED_PROVIDER == "dashscope":
            return True
        if EMBED_PROVIDER == "local":
            return False
        # auto：有 key 走云端，无 key 自动降级本地 BGE-M3（离线可跑）
        return bool(self._api_key)

    def _ensure_local_text(self):
        """延迟加载本地 BGE-M3（1024d，离线可用，无需 API Key）。"""
        if self.text_model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            if self.device is None:
                self.device = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
            src = _LOCAL_TEXT_DIR if os.path.isdir(_LOCAL_TEXT_DIR) else _LOCAL_TEXT_NAME
            logger.info(f"加载本地文本向量模型: {src} (device={self.device})")
            self.text_model = SentenceTransformer(src, device=self.device)
            # 控制推理序列长度：商品文本普遍很短，序列越短 CPU 编码越快（可用环境变量覆盖）
            max_len = int(os.environ.get("LOCAL_TEXT_MAX_LEN", "256"))
            self.text_model.max_seq_length = max_len
            logger.info(f"本地文本向量模型加载成功 (1024d, max_seq_length={max_len})")
        return self.text_model

    def _embed_text_local(self, texts: List[str], batch_size: int = 16) -> List[List[float]]:
        try:
            model = self._ensure_local_text()
            vectors = model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return [v.tolist() for v in vectors]
        except Exception as e:
            logger.error(f"本地 BGE-M3 向量化失败: {e}")
            return [[] for _ in texts]

    def _embed_text_dashscope(self, texts: List[str], batch_size: int = 10) -> List[List[float]]:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        results = [None] * len(texts)
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            payload = {"model": EMBED_MODEL, "input": batch, "dimensions": EMBED_DIM}
            try:
                resp = requests.post(f"{DASHSCOPE_BASE}/embeddings", headers=headers, json=payload, timeout=30)
                resp.raise_for_status()
                data = resp.json().get("data", [])
                for item in data:
                    idx = item.get("index", 0)
                    if 0 <= idx < len(batch):
                        results[i + idx] = item.get("embedding", [])
            except Exception as e:
                logger.error(f"阿里云向量化失败(批 {i}): {e}")
        return [r if r is not None else [] for r in results]

    def embed_text(self, text: str) -> List[float]:
        out = self.embed_text_batch([text], batch_size=1)
        return out[0] if out else []

    def embed_text_batch(self, texts: List[str], batch_size: int = 10) -> List[List[float]]:
        """批量文本向量化（1024d）：优先云端 text-embedding-v3，否则本地 BGE-M3。"""
        if not texts:
            return []
        if self._use_dashscope():
            if not self._api_key:
                logger.error("EMBED_PROVIDER=dashscope 但 DASHSCOPE_API_KEY 未配置")
                return [[] for _ in texts]
            return self._embed_text_dashscope(texts, batch_size)
        return self._embed_text_local(texts, batch_size)

    # ---- 本地 CLIP 图片向量化 ----
    def _ensure_clip(self):
        if self.clip_model is None:
            import torch
            from sentence_transformers import SentenceTransformer
            # 延迟检测设备
            if self.device is None:
                self.device = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
            logger.info(f"加载 CLIP 模型至设备: {self.device}（仅图片向量化需要）")
            # 优先用本地离线模型目录；若不存在则回退到 HF 仓库名（走镜像在线拉取）
            clip_src = _LOCAL_CLIP_DIR if os.path.exists(_LOCAL_CLIP_DIR) else "clip-ViT-B-32"
            logger.info(f"CLIP 模型来源: {clip_src}")
            self.clip_model = SentenceTransformer(clip_src, device=self.device)
            logger.info("CLIP 模型加载成功 (512d)")

    def embed_image(self, image_bytes: bytes) -> List[float]:
        try:
            self._ensure_clip()
            image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            return self.clip_model.encode(image).tolist()
        except Exception as e:
            logger.error(f"图片向量化失败: {str(e)}")
            return []


# --- 对外暴露的接口 (单例) ---
_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = EmbeddingEngine()
    return _engine


def embed_text(text: str) -> List[float]:
    return get_engine().embed_text(text)


def embed_text_batch(texts: List[str], batch_size: int = 10) -> List[List[float]]:
    return get_engine().embed_text_batch(texts, batch_size=batch_size)


def embed_image(image_bytes: bytes) -> List[float]:
    return get_engine().embed_image(image_bytes)


if __name__ == "__main__":
    v = embed_text("推荐一款高性价比的羽毛球鞋")
    print(f"文本向量维度: {len(v)}")

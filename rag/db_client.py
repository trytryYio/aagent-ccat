import os
import logging
import socket
from urllib.parse import urlparse

from qdrant_client import QdrantClient
from qdrant_client.models import (
    VectorParams, Distance,
    HnswConfigDiff, PayloadSchemaType,
)
from dotenv import load_dotenv

# 加载环境变量：cwd/.env 优先，回退到 backend/.env（rag 脚本从项目根独立运行时）
load_dotenv(override=False)
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", ".env"), override=False)

# 配置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def sanitize_no_proxy_env() -> bool:
    """规范化 NO_PROXY / no_proxy，去掉 IPv6 条目的方括号（如 ``[::1]`` -> ``::1``）。

    背景：httpx 0.28+ 在构造 ``trust_env=True`` 的客户端时，会把 NO_PROXY 的每一项
    解析成 URLPattern。对带方括号的 IPv6 条目，httpx 会拼出
    ``all://*[::1]``，然后抛 ``InvalidURL("Invalid port: ':1]'")``，导致
    QdrantClient（内部走 httpx）以及任何 httpx 客户端构造直接失败。
    去掉方括号后 httpx 能识别为 IPv6，NO_PROXY 语义完全不变；代理相关变量
    （HTTP_PROXY/HTTPS_PROXY/ALL_PROXY）不动，云端 Qdrant 走正向代理不受影响。

    返回是否发生了修改。
    """
    changed = False
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if not raw:
            continue
        entries = []
        for entry in raw.split(","):
            item = entry.strip()
            if len(item) >= 2 and item.startswith("[") and item.endswith("]"):
                item = item[1:-1]
            entries.append(item)
        normalized = ",".join(entries)
        if normalized != raw:
            os.environ[name] = normalized
            changed = True
            logger.warning("%s 含方括号 IPv6 条目，已规范化为: %s", name, normalized)
    return changed


# 模块导入即生效：随后构造的 httpx 客户端（含 QdrantClient）不会再被脏 NO_PROXY 拖崩
sanitize_no_proxy_env()


def _is_proxy_env_error(exc: Exception) -> bool:
    """判断异常是否由代理环境变量/httpx URL 解析引起。

    注意 httpx.InvalidURL 继承自 Exception 而非 ValueError，不能只按
    ValueError 判断，否则兜底分支永远不会触发。
    """
    text = str(exc)
    return (
        "InvalidURL" in type(exc).__name__
        or "Invalid port" in text
        or "proxy" in text.lower()
    )


def is_qdrant_reachable(timeout: float = 1.0) -> bool:
    """启动期快速探活本地 Qdrant（避免无实例时 init_collection 反复超时拖慢启动）。

    云端（QDRANT_URL + QDRANT_API_KEY）直接返回 True：云实例可能只能经
    正向代理访问，直连 TCP 探活会误判；交给真实的 get_collections 判断。
    """
    url = os.getenv("QDRANT_URL")
    api_key = os.getenv("QDRANT_API_KEY")
    if url and api_key:
        return True
    host = os.getenv("QDRANT_HOST", "localhost")
    try:
        port = int(os.getenv("QDRANT_PORT", "6333"))
    except (TypeError, ValueError):
        return True
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class QdrantManager:
    """
    Qdrant 向量数据库管理类
    支持本地连接和云端连接，并负责 Collection 的初始化
    """
    def __init__(self):
        # 优先从环境变量读取云端配置
        self.url = os.getenv("QDRANT_URL")
        self.api_key = os.getenv("QDRANT_API_KEY")
        self.host = os.getenv("QDRANT_HOST", "localhost")
        self.port = int(os.getenv("QDRANT_PORT", 6333))

        # 双保险：进程启动后 env 若被再次改写，构造客户端前再清洗一次
        sanitize_no_proxy_env()
        try:
            if self.url and self.api_key:
                # 连接云端 Qdrant（保留 trust_env，正向代理场景不受影响）
                self.client = self._build_client(
                    url=self.url,
                    api_key=self.api_key,
                    timeout=60,
                )
                logger.info(f"成功连接至 Qdrant Cloud: {self.url}")
            else:
                # 连接本地 Qdrant（同样保留 trust_env，local 直连时 httpx 会匹配 NO_PROXY）
                self.client = self._build_client(host=self.host, port=self.port)
                logger.info(f"成功连接至本地 Qdrant: {self.host}:{self.port}")
        except Exception as e:
            logger.error(f"Qdrant 连接失败: {str(e)}")
            raise e

    @staticmethod
    def _build_client(**kwargs) -> QdrantClient:
        """构造 QdrantClient；代理环境变量异常时兜底为 trust_env=False。

        正常路径等价于原来的 QdrantClient(...)；只有当环境变量仍然导致
        httpx URL 解析失败（InvalidURL）时才降级，保证「Qdrant 不可达」
        表现为连接被拒绝/超时，而不是启动期异常。
        """
        try:
            return QdrantClient(**kwargs)
        except Exception as e:
            if not _is_proxy_env_error(e):
                raise
            logger.warning(
                "QdrantClient 构造受代理环境变量影响（%s），降级 trust_env=False 重试",
                e,
            )
            return QdrantClient(**{**kwargs, "trust_env": False})

    def init_collection(self, collection_name="products"):
        """
        初始化 Collection，按集合名配置命名向量：
        - products: text(1024) + image(512) 双向量
        - citations: text(1024) 单向量
        HNSW 参数：m=32, ef_construct=200（优于默认 m=16, ef_construct=100）
        """
        try:
            # 检查 Collection 是否已存在
            collections = self.client.get_collections().collections
            exists = any(c.name == collection_name for c in collections)

            if exists:
                logger.info(f"Collection '{collection_name}' 已存在，跳过创建。")
                return True

            logger.info(f"正在创建 Collection: {collection_name}...")

            # HNSW 参数优化：m=32 提升召回率，ef_construct=200 提升建图质量
            hnsw_config = HnswConfigDiff(m=32, ef_construct=200)

            # 按集合名区分向量配置
            if collection_name == "products":
                vectors_config = {
                    "text": VectorParams(size=1024, distance=Distance.COSINE),
                    "image": VectorParams(size=512, distance=Distance.COSINE),
                }
            elif collection_name == "documents":
                vectors_config = {
                    "text": VectorParams(size=1024, distance=Distance.COSINE),
                }
            else:  # citations 只需文本向量
                vectors_config = {
                    "text": VectorParams(size=1024, distance=Distance.COSINE),
                }

            self.client.recreate_collection(
                collection_name=collection_name,
                vectors_config=vectors_config,
                hnsw_config=hnsw_config,
            )

            # 创建 Payload 索引（加速结构化过滤）
            if collection_name in ("products", "documents"):
                self._create_payload_indexes(collection_name)

            logger.info(f"Collection '{collection_name}' 初始化成功。")
            return True
        except Exception as e:
            logger.error(f"Collection 初始化失败: {str(e)}")
            return False

    def _create_payload_indexes(self, collection_name: str):
        """为高频过滤字段创建 Payload 索引，过滤从 O(n) 降为 O(log n)。"""
        index_fields = {
            "price": PayloadSchemaType.FLOAT,
            "category": PayloadSchemaType.KEYWORD,
            "gender": PayloadSchemaType.KEYWORD,
            "series": PayloadSchemaType.KEYWORD,
            "tenant_id": PayloadSchemaType.KEYWORD,
        }
        for field_name, field_type in index_fields.items():
            try:
                self.client.create_payload_index(
                    collection_name=collection_name,
                    field_name=field_name,
                    field_schema=field_type,
                )
                logger.info(f"Payload 索引已创建: {field_name} ({field_type})")
            except Exception as e:
                # 索引已存在时不报错
                if "already exists" not in str(e).lower():
                    logger.warning(f"Payload 索引创建失败 [{field_name}]: {e}")

# --- 对外暴露的接口 (单例模式) ---

_qdrant_manager = None

def get_qdrant_manager() -> QdrantManager:
    """获取 QdrantManager 单例（避免启动期与请求期各建一个客户端）。"""
    global _qdrant_manager
    if _qdrant_manager is None:
        _qdrant_manager = QdrantManager()
    return _qdrant_manager


def get_qdrant_client():
    """
    获取 QdrantClient 实例
    """
    return get_qdrant_manager().client


def init_db():
    """
    初始化数据库及集合（products + citations）
    对已存在的 collection 补建 Payload 索引
    """
    manager = QdrantManager()
    manager.init_collection("products")
    manager.init_collection("citations")
    manager.init_collection("documents")
    # 对已存在的 collection 也尝试补建索引（幂等操作）
    for col in ["products", "documents"]:
        try:
            manager._create_payload_indexes(col)
        except Exception as e:
            logger.warning(f"补建 {col} 索引失败: {e}")
    # citations 集合需要 product_id 索引用于引用检索
    try:
        manager.client.create_payload_index(
            collection_name="citations",
            field_name="product_id",
            field_schema=PayloadSchemaType.KEYWORD,
        )
        logger.info("Payload 索引已创建: citations.product_id (keyword)")
    except Exception as e:
        if "already exists" not in str(e).lower():
            logger.warning(f"补建 citations 索引失败: {e}")

if __name__ == "__main__":
    # 作为脚本运行进行初始化
    init_db()

from dataclasses import dataclass
from typing import List, Optional
import logging
from rag.db_client import get_qdrant_client
from qdrant_client.models import Filter, FieldCondition, MatchValue

# 配置日志
logger = logging.getLogger(__name__)

# 图像检索的澄清阈值（2026-12-08 实测标定）：
#   同款图（原图/缩放/JPEG q60/裁剪 94%）CLIP 分数 0.945–1.000；
#   非鞋图（纯色/噪声/渐变/文字）分数仅 0.545–0.661。
#   因此 0.75 作为召回门槛可剔除全部负样本；低于 0.85 视为「不够有把握」触发澄清追问。
IMAGE_CLARIFY_THRESHOLD = 0.85


@dataclass
class SearchResult:
    """
    检索结果数据类，严格遵循接口契约
    """

    product_id: str
    name: str
    price: float
    description: str
    category: str
    image_url: Optional[str]
    score: float  # 相似度分数
    source: str  # "image" | "text" | "hybrid"
    need_clarify: bool = False  # 是否需要澄清 (当 score < 0.6 时为 True)
    detail_images: Optional[str] = None  # 商品详情图片 URL 列表（逗号分隔或 JSON 数组）
    metadata: Optional[dict] = None  # 扩展字段


def search_by_image(
    image_embedding: List[float],
    top_k: int = 10,
    score_threshold: float = 0.75,
    category_filter: Optional[str] = None,
    tenant_id: Optional[str] = None,
    dedupe_by_spu: bool = True,
) -> List[SearchResult]:
    """
    以图搜图核心逻辑
    输入: CLIP 图片向量
    返回: 按相似度排序的商品列表
    """
    client = get_qdrant_client()
    collection_name = "products"

    # 构建过滤条件 (分类 + 租户)
    filter_conditions = []
    if category_filter:
        filter_conditions.append(
            FieldCondition(key="category", match=MatchValue(value=category_filter))
        )
    if tenant_id and tenant_id != "default":
        filter_conditions.append(
            FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))
        )
    query_filter = Filter(must=filter_conditions) if filter_conditions else None

    try:
        # SKU 级数据里同一双鞋会有多条（颜色/尺码不同），去重时必须多取候选，
        # 否则 top_k 会被同一 SPU 的多个 SKU 占满（实测未去重时 top-5 只覆盖 1.1 个 SPU）
        candidate_k = top_k * 8 if dedupe_by_spu else top_k
        search_results = client.query_points(
            collection_name=collection_name,
            query=image_embedding,
            using="image",  # 指定查询 image 向量空间
            query_filter=query_filter,
            limit=candidate_k,
            with_payload=True,  # 需要返回商品详细信息
            score_threshold=score_threshold,
        ).points

        def _spu_key(payload: dict) -> str:
            """SPU 去重键：优先 payload.spu_id，其次从 product_id(lining_{spu}_{sku}) 提取。"""
            spu = str(payload.get("spu_id") or "")
            if spu:
                return "spu:" + spu
            pid = str(payload.get("product_id") or "")
            parts = pid.split("_")
            return "spu:" + parts[1] if len(parts) >= 2 else "pid:" + pid

        seen_spu: set[str] = set()
        results = []
        for res in search_results:
            payload = res.payload
            if dedupe_by_spu:
                key = _spu_key(payload)
                if key in seen_spu:
                    continue
                seen_spu.add(key)
            results.append(
                SearchResult(
                    product_id=str(payload.get("product_id", "")),
                    name=payload.get("name", "未知商品"),
                    price=float(payload.get("price", 0.0)),
                    description=payload.get("description", ""),
                    category=payload.get("category", ""),
                    image_url=payload.get("image_url"),
                    score=res.score,
                    source="image",
                    need_clarify=res.score < IMAGE_CLARIFY_THRESHOLD,
                    detail_images=payload.get("detail_images", ""),
                )
            )
            if len(results) >= top_k:
                break

        logger.info(f"以图搜图完成，找到 {len(results)} 个匹配项")
        return results

    except Exception as e:
        logger.error(f"以图搜图执行失败: {str(e)}")
        return []


if __name__ == "__main__":
    # 模拟测试逻辑
    print("正在测试以图搜图接口...")
    # 实际测试需要先在数据库中插入数据，此处仅展示逻辑结构
    # mock_vector = [0.1] * 512
    # results = search_by_image(mock_vector)
    # for r in results:
    #     print(f"找到商品: {r.name}, 分数: {r.score}")

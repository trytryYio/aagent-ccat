import logging
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

from dotenv import load_dotenv

_env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
load_dotenv(_env_path, override=True)

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

# Windows 上 NO_PROXY 可能含 "[::1]" 这类带方括号的 IPv6 条目，httpx 0.28+
# 解析时会抛 InvalidURL（QdrantClient / LLM 的 httpx 客户端都会受影响）。
# 在导入业务模块之前规范化一次，修复逻辑见 rag.db_client。
try:
    from rag.db_client import sanitize_no_proxy_env

    sanitize_no_proxy_env()
except Exception:  # pragma: no cover - 代理环境变量修复失败绝不阻断启动
    pass

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.upload import router as upload_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
# 快速路径统计接口
from fastapi import APIRouter
fast_path_router = APIRouter()

@fast_path_router.get("/api/v1/agent/fast-path-stats")
async def get_fast_path_stats_api():
    """返回快速路径统计"""
    from rag.hybrid_search import get_fast_path_stats
    return get_fast_path_stats()

from app.api.admin import router as admin_router
from app.api.docs import router as docs_router
from app.routers.profile import router as profile_router
from app.config import settings
from app.core.observability import (
    ObservabilityMiddleware,
    http_exception_handler,
    validation_exception_handler,
    general_exception_handler,
    setup_logging,
)
from app.core.tenant_middleware import TenantMiddleware

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动：初始化 Qdrant 集合 + 探活 LLM（失败仅告警，不阻断启动）"""
    try:
        from rag.db_client import get_qdrant_manager, is_qdrant_reachable

        # 本地无 Qdrant 时先做 1s TCP 探活，跳过两次大概率超时的 init_collection
        if not is_qdrant_reachable():
            logger.warning("Qdrant 端口不可达，跳过集合初始化（检索功能降级，不阻断启动）")
        else:
            qm = get_qdrant_manager()
            products_ok = qm.init_collection("products")
            citations_ok = qm.init_collection("citations")
            if products_ok and citations_ok:
                logger.info("Qdrant 集合就绪 (products + citations)")
            else:
                logger.warning("Qdrant 集合初始化未全部成功（检索功能可能降级，不阻断启动）")
    except Exception as e:
        logger.warning(f"Qdrant 初始化失败（不阻断启动）: {e}")
    try:
        import asyncio
        from app.graph.llm import get_llm
        from langchain_core.messages import HumanMessage
        await asyncio.wait_for(
            get_llm().ainvoke([HumanMessage(content="ping")]),
            timeout=10,
        )
        logger.info("LLM 探活成功")
    except Exception as e:
        logger.warning(f"LLM 探活失败（不阻断启动）: {e}")
    yield


app = FastAPI(title="Agent Backend", version="0.2.0", lifespan=lifespan)

app.add_middleware(ObservabilityMiddleware)

# 多租户中间件（在 Observability 之后，便于日志记录 tenant_id）
app.add_middleware(TenantMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload_router)
app.include_router(chat_router)
app.include_router(health_router)
app.include_router(admin_router)
app.include_router(docs_router)
app.include_router(profile_router)
app.include_router(fast_path_router)

from fastapi.exceptions import RequestValidationError, HTTPException

app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, general_exception_handler)

# 静态服务商品图片（rag/data/images/lining_XXX.jpg）→ /api/v1/images/lining_XXX.jpg
_PRODUCT_IMAGES_DIR = os.path.join(_PROJECT_ROOT, "rag", "data", "images")
os.makedirs(_PRODUCT_IMAGES_DIR, exist_ok=True)
app.mount("/api/v1/images", StaticFiles(directory=_PRODUCT_IMAGES_DIR), name="product_images")

# 用户上传图（upload 接口返回 /data/images/xxx.jpg）也要能直接访问，否则前端预览 404
_UPLOAD_IMAGES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "images")
os.makedirs(_UPLOAD_IMAGES_DIR, exist_ok=True)
app.mount("/data/images", StaticFiles(directory=_UPLOAD_IMAGES_DIR), name="uploaded_images")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=True)





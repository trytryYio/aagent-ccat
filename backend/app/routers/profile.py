"""用户画像 API 路由"""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/v1", tags=["profile"])


class ProfileResponse(BaseModel):
    user_id: str
    budget_range: Optional[tuple] = None
    preferred_brands: list = []
    style_tags: list = []
    total_interactions: int = 0


class DeleteResponse(BaseModel):
    ok: bool
    message: str


@router.get("/profile/{user_id}")
async def get_profile(user_id: str):
    """获取用户画像"""
    # 修复：原代码 import 了不存在的 RedisProfileStore / get_redis，接口必 500。
    # profile_store 是 app.memory.profile_store 里的全局单例（ProfileStore）。
    from app.memory.profile_store import profile_store

    profile = await profile_store.get(user_id)

    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    return ProfileResponse(
        user_id=profile.user_id,
        budget_range=profile.budget_range,
        preferred_brands=profile.preferred_brands,
        style_tags=profile.style_tags,
        total_interactions=profile.total_interactions,
    )


@router.delete("/profile/{user_id}")
async def delete_profile(user_id: str):
    """删除用户画像（隐私合规）"""
    from app.memory.profile_store import profile_store

    deleted = await profile_store.delete(user_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Profile not found")

    return DeleteResponse(ok=True, message="Profile deleted")


@router.get("/sessions/{session_id}/memory")
async def get_session_memory(session_id: str, request: Request):
    """获取当前会话记忆（Redis / 内存中的 Session）"""
    # 修复：原代码 import 了不存在的 app.core.session.get_session，
    # 且把 Session 对象当 dict 调 .get()。
    from app.core.session import session_mgr

    tenant_id = getattr(request.state, "tenant_id", "default") or "default"
    session = session_mgr.get_session(session_id, tenant_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    return {
        "session_id": session_id,
        "history": session.history,
        "preferences": session.preferences,
        "summary": session.summary,
        "created_at": session.created_at.isoformat(),
    }

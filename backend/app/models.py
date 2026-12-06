"""Pydantic models shared by API routes and services.

Note: this module was missing from the repository (chat.py / admin.py /
tenant_manager.py all import from app.models) which made the backend
unable to start. Reconstructed from the call sites.
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- chat


class ChatRequest(BaseModel):
    """Body of POST /api/v1/chat."""

    image_id: Optional[str] = None
    text: Optional[str] = None
    session_id: Optional[str] = None
    history: Optional[List[Dict[str, Any]]] = None


class StopRequest(BaseModel):
    """Body of POST /api/v1/chat/stop."""

    message_id: str


class UsageInfo(BaseModel):
    """Token usage aggregated for one chat message."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    model: str = ""


class FinalEvent(BaseModel):
    """Payload pushed as the SSE ``final`` event."""

    need_clarify: bool = False
    clarify_question: Optional[str] = None
    usage: UsageInfo = Field(default_factory=UsageInfo)


# ---------------------------------------------------------------- tenants


class TenantQuota(BaseModel):
    """Per-tenant limits."""

    max_requests_per_day: int = 1000
    max_tokens_per_month: int = 1_000_000
    max_storage_mb: int = 100


class Tenant(BaseModel):
    """Tenant metadata persisted in Redis."""

    tenant_id: str
    name: str = ""
    plan: str = "free"
    status: str = "active"
    admin_email: Optional[str] = None
    quota: TenantQuota = Field(default_factory=TenantQuota)


class TenantUsage(BaseModel):
    """Current usage snapshot for one tenant."""

    tenant_id: str
    date: str = ""
    requests_today: int = 0
    tokens_this_month: int = 0

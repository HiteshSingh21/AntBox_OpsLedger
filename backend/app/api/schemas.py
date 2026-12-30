"""Pydantic request and response schemas for OpsLedger REST API endpoints."""

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    conversation_id: str | None = None
    message: str = Field(..., min_length=1)
    idempotency_key: str | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    run_id: str
    stage: str
    reply: str
    active_order_id: str | None = None
    citations: list[str] = Field(default_factory=list)
    abstained: bool = False
    injection_blocked: bool = False
    escalated: bool = False
    context_switched: bool = False
    step_count: int = 0
    duration_ms: int = 0
    pending_approval_id: str | None = None
    trace: list[dict[str, Any]] = Field(default_factory=list)


class EligibilityRequest(BaseModel):
    order_id: str
    reason: str = "refund_request"


class CreateApprovalRequest(BaseModel):
    order_id: str
    requested_amount: Decimal
    actor: str = "api_user"


class ApproveRequest(BaseModel):
    approved_by: str = Field(..., min_length=1)
    verified: bool = True


class RejectRequest(BaseModel):
    rejected_by: str = Field(..., min_length=1)
    reason: str | None = None
    verified: bool = True


class ChaosToggleRequest(BaseModel):
    enabled: bool | None = None


class ChaosToggleResponse(BaseModel):
    enabled: bool
    max_retries: int
    backoff_seconds: list[float]

"""Explicit conversation state, pending approval draft, and step-limit enforcement."""

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

MAX_AGENT_STEPS = 8


class MaxStepsExceededError(RuntimeError):
    """Raised when the agent exceeds MAX_AGENT_STEPS in a single run."""


class ConversationStage(str, Enum):
    """Finite states for the OpsLedger refund/operations state machine."""

    IDLE = "idle"
    AWAITING_ORDER_ID = "awaiting_order_id"
    ORDER_LOADED = "order_loaded"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    AWAITING_APPROVAL = "awaiting_approval"
    READY_TO_EXECUTE = "ready_to_execute"
    COMPLETED = "completed"
    ESCALATED = "escalated"


@dataclass
class PendingApprovalDraft:
    """Draft refund details awaiting user confirmation or human approval."""

    order_id: str
    amount: str
    restocking_fee: str
    currency: str
    idempotency_key: str
    reason: str
    policy_references: list[str] = field(default_factory=list)
    approval_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PendingApprovalDraft":
        return cls(
            order_id=str(data["order_id"]),
            amount=str(data["amount"]),
            restocking_fee=str(data.get("restocking_fee", "0.00")),
            currency=str(data.get("currency", "USD")),
            idempotency_key=str(data["idempotency_key"]),
            reason=str(data.get("reason", "refund_request")),
            policy_references=list(data.get("policy_references", [])),
            approval_id=data.get("approval_id"),
        )


@dataclass
class AgentState:
    """Persisted state-machine snapshot for a conversation."""

    conversation_id: str
    stage: ConversationStage = ConversationStage.IDLE
    active_order_id: str | None = None
    pending_draft: PendingApprovalDraft | None = None
    step_count: int = 0
    max_steps: int = MAX_AGENT_STEPS
    context_switches: list[dict[str, str]] = field(default_factory=list)

    def increment_step(self) -> int:
        """Advance step counter and enforce MAX_AGENT_STEPS."""
        self.step_count += 1
        if self.step_count > self.max_steps:
            raise MaxStepsExceededError(
                f"Agent exceeded maximum step limit ({self.max_steps}). Escalating."
            )
        return self.step_count

    def reset_run_steps(self) -> None:
        """Reset per-turn step counter before starting a new orchestrator turn."""
        self.step_count = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "stage": self.stage.value,
            "active_order_id": self.active_order_id,
            "pending_draft": self.pending_draft.to_dict() if self.pending_draft else None,
            "step_count": self.step_count,
            "max_steps": self.max_steps,
            "context_switches": list(self.context_switches),
        }

    @classmethod
    def from_dict(cls, conversation_id: str, data: dict[str, Any] | None) -> "AgentState":
        if not data:
            return cls(conversation_id=conversation_id)
        raw_stage = data.get("stage", ConversationStage.IDLE.value)
        try:
            stage = ConversationStage(raw_stage)
        except ValueError:
            stage = ConversationStage.IDLE
        raw_draft = data.get("pending_draft")
        draft = PendingApprovalDraft.from_dict(raw_draft) if isinstance(raw_draft, dict) else None
        return cls(
            conversation_id=conversation_id,
            stage=stage,
            active_order_id=data.get("active_order_id"),
            pending_draft=draft,
            step_count=int(data.get("step_count", 0)),
            max_steps=int(data.get("max_steps", MAX_AGENT_STEPS)),
            context_switches=list(data.get("context_switches", [])),
        )

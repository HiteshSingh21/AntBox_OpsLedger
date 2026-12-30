"""Database-backed conversation memory and order context-switching."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.state import AgentState, ConversationStage
from app.models import Conversation, Message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def load_or_create_conversation(
    db: Session,
    conversation_id: str | None = None,
) -> tuple[Conversation, AgentState]:
    """Load an existing conversation and its AgentState, or create a new one."""
    conv_id = conversation_id or f"CONV-{uuid4().hex[:12].upper()}"
    conv = db.get(Conversation, conv_id)
    if conv is None:
        state = AgentState(conversation_id=conv_id)
        conv = Conversation(
            conversation_id=conv_id,
            active_order_id=None,
            state_json=state.to_dict(),
            created_at=_utcnow(),
            updated_at=_utcnow(),
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv, state

    state = AgentState.from_dict(conv.conversation_id, conv.state_json)
    if state.active_order_id is None and conv.active_order_id is not None:
        state.active_order_id = conv.active_order_id
    return conv, state


def save_conversation_state(
    db: Session,
    conversation: Conversation,
    state: AgentState,
) -> Conversation:
    """Persist updated AgentState back to the conversations table."""
    conversation.active_order_id = state.active_order_id
    conversation.state_json = state.to_dict()
    conversation.updated_at = _utcnow()
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def append_message(
    db: Session,
    conversation_id: str,
    role: str,
    content: str,
    citations: list[Any] | None = None,
) -> Message:
    """Persist a single user, assistant, or system message."""
    msg = Message(
        message_id=f"MSG-{uuid4().hex[:12].upper()}",
        conversation_id=conversation_id,
        role=role,
        content=content,
        citations_json=list(citations) if citations is not None else [],
        created_at=_utcnow(),
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def load_messages(db: Session, conversation_id: str) -> list[Message]:
    """Load ordered message history for a conversation."""
    return list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
        ).scalars().all()
    )


def switch_order_context(state: AgentState, new_order_id: str) -> bool:
    """Switch active order context and clear any stale pending draft.

    Returns True if the active order actually changed from a previous order.
    """
    previous_order_id = state.active_order_id
    if previous_order_id == new_order_id:
        return False

    if previous_order_id is not None:
        state.context_switches.append(
            {
                "from_order_id": previous_order_id,
                "to_order_id": new_order_id,
                "timestamp": _utcnow().isoformat(),
            }
        )
        # Clear any pending draft for the previous order so nothing leaks across orders.
        state.pending_draft = None
        state.stage = ConversationStage.IDLE

    state.active_order_id = new_order_id
    return previous_order_id is not None

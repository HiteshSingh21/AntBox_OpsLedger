"""Immutable audit log writer service."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import AuditLog


def record_audit_log(
    db: Session,
    *,
    action: str,
    actor: str,
    order_id: str | None = None,
    details: dict[str, Any] | None = None,
    log_id: str | None = None,
    commit: bool = True,
) -> AuditLog:
    """Append an immutable entry to audit_logs and return the created row.

    Audit log entries are append-only; callers should never update or delete
    existing rows after creation.
    """
    entry = AuditLog(
        log_id=log_id or f"AUD-{uuid4().hex[:16].upper()}",
        order_id=order_id,
        action=action,
        actor=actor,
        details_json=dict(details) if details is not None else {},
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()
    return entry

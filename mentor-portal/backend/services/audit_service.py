"""Append-only security and workflow audit logging service."""

from flask import has_request_context, request

from backend.models import MentorAuditLog, db


def record_audit_log(
    actor_id: str,
    actor_role: str,
    action: str,
    target_type: str = None,
    target_id: str = None,
    details: str = None,
):
    """Append an immutable audit log entry to the current database transaction."""
    ip_address = None
    if has_request_context():
        ip_address = (request.remote_addr or "")[:64] or None

    entry = MentorAuditLog(
        actor_id=str(actor_id)[:64],
        actor_role=str(actor_role)[:30],
        action=str(action)[:80],
        target_type=str(target_type)[:50] if target_type else None,
        target_id=str(target_id)[:64] if target_id else None,
        ip_address=ip_address,
        details=details,
    )
    db.session.add(entry)
    return entry

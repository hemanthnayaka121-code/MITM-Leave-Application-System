"""Append-only audit log model for HOD actions and forwarding events."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class HodAuditLog(db.Model):
    """Immutable audit trail for HOD review, approval, rejection, and forwarding receipt."""

    __tablename__ = "hod_audit_logs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    actor_id = db.Column(db.String(64), nullable=False, index=True)
    actor_role = db.Column(db.String(30), nullable=False)
    action = db.Column(db.String(80), nullable=False, index=True)
    target_type = db.Column(db.String(50), nullable=True)
    target_id = db.Column(db.String(64), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

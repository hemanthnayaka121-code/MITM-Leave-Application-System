"""AttendanceCoordinator, sequence, and audit log models."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AttendanceCoordinator(db.Model):
    """Represents a department Attendance Coordinator account."""

    __tablename__ = "attendance_coordinators"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    coordinator_id = db.Column(db.String(40), nullable=False, unique=True, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    mobile_number = db.Column(db.String(20), nullable=False)
    department = db.Column(db.String(100), nullable=False, index=True)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    status = db.Column(
        db.Enum("active", "inactive", name="coordinator_status_enum"),
        nullable=False,
        default="active",
        index=True,
    )
    password_hash = db.Column(db.String(255), nullable=False)
    signature_path = db.Column(db.String(255), nullable=True)
    signature_updated_at = db.Column(db.DateTime, nullable=True)
    reassigned_from_id = db.Column(db.String(40), nullable=True)
    reassignment_reason = db.Column(db.Text, nullable=True)
    deactivated_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    @property
    def initials(self) -> str:
        parts = [p for p in self.full_name.strip().split() if p and not p.endswith(".")]
        if not parts:
            parts = [p for p in self.full_name.strip().split() if p]
        if not parts:
            return "AC"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return f"{parts[0][0]}{parts[-1][0]}".upper()

    def to_public_dict(self) -> dict:
        return {
            "id": self.id,
            "coordinator_id": self.coordinator_id,
            "full_name": self.full_name,
            "email": self.email,
            "mobile_number": self.mobile_number,
            "department": self.department,
            "department_id": self.department_id,
            "status": self.status,
            "is_active": self.is_active,
            "has_signature": bool(self.signature_path),
            "signature_updated_at": self.signature_updated_at.isoformat() if self.signature_updated_at else None,
            "reassigned_from_id": self.reassigned_from_id,
            "reassignment_reason": self.reassignment_reason,
            "deactivated_at": self.deactivated_at.isoformat() if self.deactivated_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class CoordinatorIdSequence(db.Model):
    """Atomic counter per department prefix for generating unique Coordinator IDs."""

    __tablename__ = "coordinator_id_sequences"

    prefix = db.Column(db.String(32), primary_key=True)
    last_number = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class CoordinatorAuditLog(db.Model):
    """Append-only audit trail for Attendance Coordinator auth and reassignment events."""

    __tablename__ = "attendance_coordinator_audit_logs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    actor_id = db.Column(db.String(64), nullable=False, index=True)
    actor_role = db.Column(db.String(40), nullable=False)
    action = db.Column(db.String(80), nullable=False, index=True)
    target_type = db.Column(db.String(50), nullable=True)
    target_id = db.Column(db.String(64), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

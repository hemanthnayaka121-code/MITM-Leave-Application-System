"""HOD database model."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class HOD(db.Model):
    """Represents a Head of Department with a unique department-level HOD ID."""

    __tablename__ = "hods"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    hod_id = db.Column(db.String(40), nullable=False, unique=True, index=True)
    employee_id = db.Column(db.String(40), nullable=False, unique=True)
    full_name = db.Column(db.String(120), nullable=False)
    department = db.Column(db.String(100), nullable=False, unique=True, index=True)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    mobile_number = db.Column(db.String(20), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    signature_path = db.Column(db.String(255), nullable=True)
    signature_updated_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.Enum("active", "inactive", name="hod_status_enum"),
        nullable=False,
        default="active",
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    @property
    def initials(self) -> str:
        parts = [p for p in self.full_name.strip().split() if p and not p.endswith(".")]
        if not parts:
            parts = [p for p in self.full_name.strip().split() if p]
        if not parts:
            return "HD"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return f"{parts[0][0]}{parts[-1][0]}".upper()

    def to_public_dict(self) -> dict:
        return {
            "id": self.id,
            "hod_id": self.hod_id,
            "employee_id": self.employee_id,
            "full_name": self.full_name,
            "department": self.department,
            "department_id": self.department_id,
            "email": self.email,
            "mobile_number": self.mobile_number,
            "has_signature": bool(self.signature_path),
            "signature_updated_at": self.signature_updated_at.isoformat() if self.signature_updated_at else None,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

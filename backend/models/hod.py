"""Read-only HOD model mapped to the shared hods table for Student Portal display."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class HOD(db.Model):
    """Represents a registered Department HOD in the shared database."""

    __tablename__ = "hods"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    hod_id = db.Column(db.String(40), nullable=False, unique=True, index=True)
    employee_id = db.Column(db.String(40), nullable=False, unique=True)
    full_name = db.Column(db.String(120), nullable=False)
    department = db.Column(db.String(100), nullable=False, unique=True, index=True)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    email = db.Column(db.String(150), nullable=False, unique=True)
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

    def to_public_dict(self) -> dict:
        return {
            "hod_id": self.hod_id,
            "full_name": self.full_name,
            "department": self.department,
            "status": self.status,
        }

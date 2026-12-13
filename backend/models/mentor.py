"""Mentor database model."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Mentor(db.Model):
    """Represents a college class mentor who reviews assigned student leave applications."""

    __tablename__ = "mentors"

    mentor_id = db.Column(db.String(32), primary_key=True)
    mentor_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    department = db.Column(db.String(100), nullable=False)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    hod_id = db.Column(db.String(40), nullable=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    signature_path = db.Column(db.String(255), nullable=True)
    signature_updated_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.Enum("active", "inactive", name="mentor_status_enum"),
        nullable=False,
        default="active",
        index=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    students = db.relationship(
        "Student",
        back_populates="mentor",
        lazy="dynamic",
    )
    leave_applications = db.relationship(
        "LeaveApplication",
        back_populates="mentor",
        lazy="dynamic",
    )

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def to_public_dict(self) -> dict:
        """Return safe mentor metadata for verification and student views."""
        return {
            "mentor_id": self.mentor_id,
            "mentor_name": self.mentor_name,
            "department": self.department,
            "email": self.email,
            "has_signature": bool(self.signature_path),
            "status": self.status,
        }

"""Mentor and MentorIdSequence database models."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Mentor(db.Model):
    """Shared mentors table accessed by both Student Portal and Mentor Portal."""

    __tablename__ = "mentors"

    mentor_id = db.Column(db.String(32), primary_key=True)
    employee_id = db.Column(db.String(40), nullable=True, unique=True)
    mentor_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    mobile_number = db.Column(db.String(20), nullable=True)
    department = db.Column(db.String(100), nullable=False)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    hod_id = db.Column(db.String(40), nullable=True, index=True)
    designation = db.Column(db.String(100), nullable=False, default="Assistant Professor")
    password_hash = db.Column(db.String(255), nullable=False)
    profile_photo = db.Column(db.String(255), nullable=True)
    signature_path = db.Column(db.String(255), nullable=True)
    signature_updated_at = db.Column(db.DateTime, nullable=True)
    email_verified = db.Column(db.Boolean, nullable=False, default=True)
    status = db.Column(
        db.Enum("active", "inactive", name="mentor_status_enum"),
        nullable=False,
        default="active",
        index=True,
    )
    notify_email = db.Column(db.Boolean, nullable=False, default=True)
    notify_in_app = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    students = db.relationship("Student", back_populates="mentor", lazy="dynamic")
    leave_applications = db.relationship("LeaveApplication", back_populates="mentor", lazy="dynamic")
    notifications = db.relationship(
        "MentorNotification",
        back_populates="mentor",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    @property
    def initials(self) -> str:
        parts = [p for p in self.mentor_name.strip().split() if p and not p.endswith(".")]
        if not parts:
            parts = [p for p in self.mentor_name.strip().split() if p]
        if not parts:
            return "MN"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return f"{parts[0][0]}{parts[-1][0]}".upper()

    def to_public_dict(self) -> dict:
        """Return safe mentor metadata (never exposes password hash)."""
        return {
            "mentor_id": self.mentor_id,
            "employee_id": self.employee_id,
            "mentor_name": self.mentor_name,
            "email": self.email,
            "mobile_number": self.mobile_number,
            "department": self.department,
            "department_id": self.department_id,
            "hod_id": self.hod_id,
            "designation": self.designation,
            "email_verified": self.email_verified,
            "has_signature": bool(self.signature_path),
            "signature_updated_at": self.signature_updated_at.isoformat() if self.signature_updated_at else None,
            "status": self.status,
            "notify_email": self.notify_email,
            "notify_in_app": self.notify_in_app,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class MentorIdSequence(db.Model):
    """Database-controlled atomic sequence counter for generating unique Mentor IDs."""

    __tablename__ = "mentor_id_sequences"

    prefix = db.Column(db.String(20), primary_key=True)
    last_number = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

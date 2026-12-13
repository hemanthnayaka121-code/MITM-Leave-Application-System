"""Read-only AttendanceCoordinator model mapped to shared attendance_coordinators table."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AttendanceCoordinator(db.Model):
    """Represents a registered Department Attendance Coordinator in the shared database."""

    __tablename__ = "attendance_coordinators"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    coordinator_id = db.Column(db.String(40), nullable=False, unique=True, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True)
    mobile_number = db.Column(db.String(20), nullable=False)
    department = db.Column(db.String(100), nullable=False, index=True)
    department_id = db.Column(db.Integer, nullable=True)
    status = db.Column(db.Enum("active", "inactive", name="coordinator_status_enum"), nullable=False, default="active")
    password_hash = db.Column(db.String(255), nullable=False)
    signature_path = db.Column(db.String(255), nullable=True)
    signature_updated_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

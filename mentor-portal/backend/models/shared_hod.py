"""Shared HOD & HOD Notification models for Mentor Portal department handoff."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class HOD(db.Model):
    """Shared hods table populated by HOD Portal registration."""

    __tablename__ = "hods"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    hod_id = db.Column(db.String(40), nullable=False, unique=True, index=True)
    employee_id = db.Column(db.String(40), nullable=False, unique=True)
    full_name = db.Column(db.String(120), nullable=False)
    department = db.Column(db.String(100), nullable=False, unique=True)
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


class HodNotification(db.Model):
    """Shared hod_notifications table for notifying HOD upon mentor approval."""

    __tablename__ = "hod_notifications"
    __table_args__ = (
        db.UniqueConstraint("hod_id", "event_key", name="uq_hod_notif_event"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    hod_id = db.Column(db.String(40), nullable=False, index=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=True,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=True,
    )
    event_key = db.Column(db.String(120), nullable=True)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(50), nullable=False, default="info")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    email_sent = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

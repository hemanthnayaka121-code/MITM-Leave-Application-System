"""Mentor internal notification and append-only audit log models."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MentorNotification(db.Model):
    """Internal notifications delivered to mentors."""

    __tablename__ = "mentor_notifications"
    __table_args__ = (
        db.UniqueConstraint("mentor_id", "event_key", name="uq_mentor_notif_event"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    mentor_id = db.Column(
        db.String(32),
        db.ForeignKey("mentors.mentor_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=True,
        index=True,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=True,
        index=True,
    )
    event_key = db.Column(db.String(120), nullable=True)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(50), nullable=False, default="info")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    email_sent = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    mentor = db.relationship("Mentor", back_populates="notifications")

    def to_dict(self):
        return {
            "id": self.id,
            "notification_id": self.id,
            "recipient_id": self.mentor_id,
            "recipient_role": "mentor",
            "application_id": self.application_id,
            "student_id": self.student_id,
            "title": self.title,
            "message": self.message,
            "notification_type": self.notification_type,
            "is_read": self.is_read,
            "email_sent": self.email_sent,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class MentorAuditLog(db.Model):
    """Append-only audit trail for mentor and admin security events."""

    __tablename__ = "mentor_audit_logs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    actor_id = db.Column(db.String(64), nullable=False, index=True)
    actor_role = db.Column(db.String(30), nullable=False)
    action = db.Column(db.String(80), nullable=False, index=True)
    target_type = db.Column(db.String(50), nullable=True)
    target_id = db.Column(db.String(64), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

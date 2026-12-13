"""Shared Mentor & HOD internal notification models for cross-portal event insertion."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MentorNotification(db.Model):
    """Shared mentor_notifications table populated on student submission & HOD updates."""

    __tablename__ = "mentor_notifications"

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


class HodNotification(db.Model):
    """Shared hod_notifications table populated when a mentor approves a leave application."""

    __tablename__ = "hod_notifications"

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

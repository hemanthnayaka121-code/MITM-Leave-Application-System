"""ApplicationStatusHistory database model."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ApplicationStatusHistory(db.Model):
    """Tracks timeline stages for a leave application."""

    __tablename__ = "application_status_history"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    stage = db.Column(db.String(60), nullable=False)
    remarks = db.Column(db.Text, nullable=True)
    changed_by = db.Column(db.String(100), nullable=False, default="System")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    application = db.relationship("LeaveApplication", back_populates="status_history")

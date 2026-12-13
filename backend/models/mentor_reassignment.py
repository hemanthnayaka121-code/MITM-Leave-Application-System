"""MentorReassignmentLog database model for authorized student-mentor reassignment."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MentorReassignmentLog(db.Model):
    """Immutable activity log for authorized student mentor reassignments."""

    __tablename__ = "mentor_reassignment_logs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    old_mentor_id = db.Column(db.String(32), nullable=False)
    new_mentor_id = db.Column(db.String(32), nullable=False)
    authorized_by = db.Column(db.String(120), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

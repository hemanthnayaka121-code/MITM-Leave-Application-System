"""EventCertificate database model for Step 2 achievement & participation certificates."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EventCertificate(db.Model):
    """Stores Step 2 event/activity certificates linked to a fully approved leave application."""

    __tablename__ = "event_certificates"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    event_name = db.Column(db.String(180), nullable=False)
    event_date = db.Column(db.Date, nullable=False)
    certificate_category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, nullable=True)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False, unique=True)
    storage_rel_path = db.Column(db.String(500), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    file_size = db.Column(db.Integer, nullable=False)
    verification_status = db.Column(
        db.Enum("Pending", "Verified", "Rejected", name="cert_verification_status_enum"),
        nullable=False,
        default="Pending",
    )
    verified_by_coordinator_id = db.Column(db.String(40), nullable=True)
    verification_remarks = db.Column(db.Text, nullable=True)
    verified_at = db.Column(db.DateTime, nullable=True)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    application = db.relationship("LeaveApplication", back_populates="certificates")
    student = db.relationship("Student", back_populates="certificates")

    @property
    def is_image(self):
        return self.mime_type in {"image/jpeg", "image/png"}

    @property
    def human_size(self):
        if self.file_size < 1024:
            return f"{self.file_size} B"
        if self.file_size < 1024 * 1024:
            return f"{self.file_size / 1024:.1f} KB"
        return f"{self.file_size / (1024 * 1024):.2f} MB"

    def to_dict(self):
        return {
            "id": self.id,
            "application_id": self.application_id,
            "application_code": self.application.application_code if self.application else None,
            "student_id": self.student_id,
            "event_name": self.event_name,
            "event_date": self.event_date.isoformat() if self.event_date else None,
            "certificate_category": self.certificate_category,
            "description": self.description,
            "original_filename": self.original_filename,
            "mime_type": self.mime_type,
            "file_size": self.file_size,
            "verification_status": self.verification_status,
            "verified_by_coordinator_id": self.verified_by_coordinator_id,
            "verification_remarks": self.verification_remarks,
            "verified_at": self.verified_at.isoformat() if self.verified_at else None,
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
            "download_url": f"/certificates/{self.id}",
        }

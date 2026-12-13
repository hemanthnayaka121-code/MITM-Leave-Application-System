"""LeaveApplication database model."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class LeaveApplication(db.Model):
    """Represents a student leave application."""

    __tablename__ = "leave_applications"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_code = db.Column(db.String(32), nullable=False, unique=True, index=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    mentor_id = db.Column(
        db.String(32),
        db.ForeignKey("mentors.mentor_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    hod_id = db.Column(db.String(40), nullable=True)
    department_id = db.Column(db.Integer, nullable=True)
    leave_type = db.Column(db.String(60), nullable=False)
    leave_duration = db.Column(db.String(50), nullable=False)
    start_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=False, index=True)
    total_days = db.Column(db.Numeric(4, 1), nullable=False)
    half_day_session = db.Column(db.String(20), nullable=True)
    predefined_reason = db.Column(db.String(180), nullable=True)
    reason_text = db.Column(db.Text, nullable=False)
    letter_recipient = db.Column(db.String(150), nullable=False, default="The Class Mentor")
    letter_subject = db.Column(db.String(255), nullable=False, default="Request for Leave")
    letter_body = db.Column(db.Text, nullable=False)
    status = db.Column(
        db.Enum(
            "Pending",
            "Under Review",
            "Approved",
            "Rejected",
            "Resubmission Required",
            "Cancelled",
            name="leave_status_enum",
        ),
        nullable=False,
        default="Pending",
        index=True,
    )
    hod_status = db.Column(
        db.Enum("Pending", "Approved", "Rejected", name="hod_decision_enum"),
        nullable=True,
    )
    forwarded_to_hod_at = db.Column(db.DateTime, nullable=True)
    forwarded_by_mentor_id = db.Column(db.String(32), nullable=True)
    mentor_remarks = db.Column(db.Text, nullable=True)
    hod_remarks = db.Column(db.Text, nullable=True)
    submitted_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    hod_reviewed_at = db.Column(db.DateTime, nullable=True)
    mentor_signature_path = db.Column(db.String(255), nullable=True)
    hod_signature_path = db.Column(db.String(255), nullable=True)
    mentor_signed_pdf_path = db.Column(db.String(255), nullable=True)
    final_signed_pdf_path = db.Column(db.String(255), nullable=True)
    coordinator_id = db.Column(db.String(40), nullable=True)
    coordinator_status = db.Column(
        db.Enum("Pending", "Verified", "Rejected", name="coordinator_decision_enum"),
        nullable=True,
    )
    coordinator_remarks = db.Column(db.Text, nullable=True)
    coordinator_reviewed_at = db.Column(db.DateTime, nullable=True)
    coordinator_signature_path = db.Column(db.String(255), nullable=True)
    coordinator_signed_pdf_path = db.Column(db.String(255), nullable=True)
    status_updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    student = db.relationship("Student", back_populates="leave_applications")
    mentor = db.relationship("Mentor", back_populates="leave_applications")
    documents = db.relationship(
        "LeaveDocument",
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="LeaveDocument.uploaded_at.asc()",
    )
    certificates = db.relationship(
        "EventCertificate",
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="EventCertificate.uploaded_at.desc()",
    )
    status_history = db.relationship(
        "ApplicationStatusHistory",
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="ApplicationStatusHistory.created_at.asc()",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="application",
    )

    @property
    def is_cancellable(self):
        return self.status == "Pending"

    @property
    def can_resubmit(self):
        return self.status == "Resubmission Required"

    @property
    def mentor_approval_status(self) -> str:
        """Mentor stage status (remains Approved even if HOD subsequently rejects)."""
        if self.status == "Approved" or self.hod_status in {"Pending", "Approved", "Rejected"}:
            return "Approved"
        return self.status

    @property
    def is_forwarded_to_hod(self) -> bool:
        return bool(self.forwarded_to_hod_at or self.hod_status in {"Pending", "Approved", "Rejected"})

    @property
    def hod_approval_status(self) -> str:
        """HOD stage status."""
        if self.hod_status in {"Approved", "Rejected"}:
            return self.hod_status
        if self.status in {"Rejected", "Cancelled"} and self.hod_status is None:
            return "Not Reached"
        return "Pending"

    @property
    def is_step2_unlocked(self) -> bool:
        """Step 2 unlocks ONLY when BOTH Mentor and HOD have approved Step 1."""
        return self.status == "Approved" and self.hod_status == "Approved"

    @property
    def is_coordinator_verified(self) -> bool:
        """True once Attendance Coordinator verifies Step 2 certificates and attaches signature."""
        return bool(self.is_step2_unlocked and self.coordinator_status == "Verified")

    @property
    def has_any_signed_copy(self) -> bool:
        """True once at least the Mentor has approved and signed."""
        return self.mentor_approval_status == "Approved"

    @property
    def workflow_status_label(self) -> str:
        """Human-readable status describing the exact two-step Student -> Mentor -> HOD stage."""
        if self.status == "Cancelled":
            return "Application cancelled"
        if self.status == "Resubmission Required":
            return "Resubmission required by Mentor"
        if self.status == "Rejected" and self.hod_status == "Rejected":
            return "HOD rejected"
        if self.status == "Rejected":
            return "Mentor rejected"
        if self.is_step2_unlocked:
            if self.certificates:
                return f"Certificate uploaded ({len(self.certificates)})"
            return "HOD approved · Step 2 unlocked"
        if self.status == "Approved" and self.is_forwarded_to_hod:
            return "Mentor approved · HOD approval pending"
        if self.status == "Approved":
            return "Mentor Approved · Awaiting Send to HOD"
        if self.status == "Under Review":
            return "Under Mentor review"
        return "Mentor approval pending"

    @property
    def detailed_status_badge(self) -> str:
        """Exact granular status from the 7-stage Student -> Mentor -> HOD workflow."""
        if self.status == "Cancelled":
            return "Application Cancelled"
        if self.status == "Rejected" and self.hod_status == "Rejected":
            return "Rejected by HOD"
        if self.status == "Rejected":
            return "Rejected by Mentor"
        if self.status == "Resubmission Required":
            return "Resubmission Required"
        if self.is_step2_unlocked:
            return "Final Signed PDF Available"
        if self.status == "Approved" and self.hod_status == "Pending":
            return "HOD Approval Pending"
        if self.status == "Approved" and self.is_forwarded_to_hod:
            return "Sent to HOD"
        if self.status == "Approved":
            return "Mentor Approved"
        if self.status == "Under Review":
            return "Mentor Approval Pending"
        return "Submitted by Student"

    @property
    def formatted_days(self):
        val = float(self.total_days)
        if val.is_integer():
            days = int(val)
            return f"{days} Day" if days == 1 else f"{days} Days"
        return f"{val:.1f} Days"

    def to_dict(self, include_history=False, include_documents=False, include_student=False):
        data = {
            "id": self.id,
            "application_code": self.application_code,
            "student_id": self.student_id,
            "mentor_id": self.mentor_id,
            "mentor_name": self.mentor.mentor_name if self.mentor else None,
            "mentor_department": self.mentor.department if self.mentor else None,
            "leave_type": self.leave_type,
            "leave_duration": self.leave_duration,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "total_days": float(self.total_days) if self.total_days is not None else 0,
            "half_day_session": self.half_day_session,
            "predefined_reason": self.predefined_reason,
            "reason_text": self.reason_text,
            "letter_recipient": self.letter_recipient,
            "letter_subject": self.letter_subject,
            "letter_body": self.letter_body,
            "status": self.status,
            "mentor_approval_status": self.mentor_approval_status,
            "hod_approval_status": self.hod_approval_status,
            "hod_id": self.hod_id,
            "department_id": self.department_id,
            "hod_status": self.hod_status,
            "forwarded_to_hod": self.is_forwarded_to_hod,
            "forwarded_to_hod_at": self.forwarded_to_hod_at.isoformat() if self.forwarded_to_hod_at else None,
            "hod_remarks": self.hod_remarks,
            "has_mentor_signature": bool(self.mentor_approval_status == "Approved" and self.mentor_signature_path),
            "has_hod_signature": bool(self.hod_status == "Approved" and self.hod_signature_path),
            "coordinator_id": self.coordinator_id,
            "coordinator_status": self.coordinator_status,
            "coordinator_remarks": self.coordinator_remarks,
            "coordinator_reviewed_at": self.coordinator_reviewed_at.isoformat() if self.coordinator_reviewed_at else None,
            "has_coordinator_signature": bool(self.is_coordinator_verified and self.coordinator_signature_path),
            "has_any_signed_copy": self.has_any_signed_copy,
            "step2_unlocked": self.is_step2_unlocked,
            "workflow_status_label": self.workflow_status_label,
            "detailed_status_badge": self.detailed_status_badge,
            "certificates_count": len(self.certificates),
            "mentor_remarks": self.mentor_remarks,
            "submitted_at": self.submitted_at.isoformat() if self.submitted_at else None,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "hod_reviewed_at": self.hod_reviewed_at.isoformat() if self.hod_reviewed_at else None,
            "status_updated_at": self.status_updated_at.isoformat() if self.status_updated_at else None,
        }
        if include_student and self.student:
            data["student"] = self.student.to_dict()
        if include_documents:
            data["documents"] = [
                {
                    "id": d.id,
                    "document_category": d.document_category,
                    "original_filename": d.original_filename,
                    "mime_type": d.mime_type,
                    "file_size": d.file_size,
                    "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
                }
                for d in self.documents
            ]
        if include_history:
            data["status_history"] = [
                {
                    "id": h.id,
                    "stage": h.stage,
                    "remarks": h.remarks,
                    "changed_by": h.changed_by,
                    "created_at": h.created_at.isoformat() if h.created_at else None,
                }
                for h in self.status_history
            ]
        return data

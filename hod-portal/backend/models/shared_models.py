"""Shared Student Portal & Mentor Portal database models mapped for the HOD Portal."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Mentor(db.Model):
    __tablename__ = "mentors"

    mentor_id = db.Column(db.String(32), primary_key=True)
    employee_id = db.Column(db.String(40), nullable=True, unique=True)
    mentor_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True)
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
    )
    notify_email = db.Column(db.Boolean, nullable=False, default=True)
    notify_in_app = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    leave_applications = db.relationship("LeaveApplication", back_populates="mentor", lazy="dynamic")

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def to_directory_dict(self) -> dict:
        return {
            "mentor_id": self.mentor_id,
            "employee_id": self.employee_id,
            "mentor_name": self.mentor_name,
            "department": self.department,
            "department_id": self.department_id,
            "hod_id": self.hod_id,
            "designation": self.designation,
            "email": self.email,
            "mobile_number": self.mobile_number,
            "status": self.status,
            "is_active": self.is_active,
            "has_signature": bool(self.signature_path),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Student(db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    full_name = db.Column(db.String(120), nullable=False)
    usn = db.Column(db.String(30), nullable=False, unique=True, index=True)
    department = db.Column(db.String(100), nullable=False)
    semester = db.Column(db.String(20), nullable=False)
    section = db.Column(db.String(10), nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)
    college_name = db.Column(db.String(180), nullable=False)
    college_email = db.Column(db.String(150), nullable=False, unique=True)
    pending_email = db.Column(db.String(150), nullable=True)
    email_verified = db.Column(db.Boolean, nullable=False, default=True)
    mobile_number = db.Column(db.String(20), nullable=False)
    mentor_id = db.Column(
        db.String(32),
        db.ForeignKey("mentors.mentor_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    password_hash = db.Column(db.String(255), nullable=False)
    profile_picture = db.Column(db.String(255), nullable=True)
    role = db.Column(db.String(20), nullable=False, default="student")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    leave_applications = db.relationship("LeaveApplication", back_populates="student", lazy="dynamic")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "usn": self.usn,
            "department": self.department,
            "semester": self.semester,
            "section": self.section,
            "academic_year": self.academic_year,
            "college_name": self.college_name,
            "college_email": self.college_email,
            "mobile_number": self.mobile_number,
            "mentor_id": self.mentor_id,
        }


class LeaveApplication(db.Model):
    """Shared leave_applications table with backward-compatible HOD approval columns."""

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
    hod_id = db.Column(db.String(40), nullable=True, index=True)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    leave_type = db.Column(db.String(60), nullable=False)
    leave_duration = db.Column(db.String(50), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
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
        index=True,
    )
    forwarded_to_hod_at = db.Column(db.DateTime, nullable=True, index=True)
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
        order_by="LeaveDocument.uploaded_at.asc()",
    )
    status_history = db.relationship(
        "ApplicationStatusHistory",
        back_populates="application",
        order_by="ApplicationStatusHistory.created_at.asc()",
    )

    @property
    def effective_hod_status(self) -> str:
        if self.hod_status in {"Approved", "Rejected"}:
            return self.hod_status
        return "Pending"

    @property
    def is_forwarded_to_hod(self) -> bool:
        return bool(self.forwarded_to_hod_at or self.hod_status in {"Pending", "Approved", "Rejected"})

    @property
    def is_hod_pending(self) -> bool:
        return (
            self.status == "Approved"
            and self.is_forwarded_to_hod
            and self.hod_status in (None, "Pending")
        )

    @property
    def detailed_status_label(self) -> str:
        if self.hod_status == "Approved" and self.status == "Approved":
            return "Final Signed PDF Available"
        if self.hod_status == "Rejected":
            return "Rejected by HOD"
        if self.is_forwarded_to_hod:
            return "HOD Approval Pending"
        return self.status

    @property
    def formatted_days(self) -> str:
        val = float(self.total_days)
        if val.is_integer():
            days = int(val)
            return f"{days} Day" if days == 1 else f"{days} Days"
        return f"{val:.1f} Days"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "application_code": self.application_code,
            "student_id": self.student_id,
            "mentor_id": self.mentor_id,
            "mentor_name": self.mentor.mentor_name if self.mentor else self.mentor_id,
            "hod_id": self.hod_id,
            "department_id": self.department_id,
            "forwarded_to_hod": self.is_forwarded_to_hod,
            "forwarded_to_hod_at": self.forwarded_to_hod_at.isoformat() if self.forwarded_to_hod_at else None,
            "forwarded_by_mentor_id": self.forwarded_by_mentor_id,
            "detailed_status_label": self.detailed_status_label,
            "leave_type": self.leave_type,
            "leave_duration": self.leave_duration,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "total_days": float(self.total_days) if self.total_days is not None else 0,
            "reason_text": self.reason_text,
            "letter_recipient": self.letter_recipient,
            "letter_subject": self.letter_subject,
            "letter_body": self.letter_body,
            "status": self.status,
            "hod_status": self.effective_hod_status,
            "mentor_remarks": self.mentor_remarks,
            "hod_remarks": self.hod_remarks,
            "submitted_at": self.submitted_at.isoformat() if self.submitted_at else None,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "hod_reviewed_at": self.hod_reviewed_at.isoformat() if self.hod_reviewed_at else None,
            "has_mentor_signature": bool(self.status == "Approved" and self.mentor_signature_path),
            "has_hod_signature": bool(self.hod_status == "Approved" and self.hod_signature_path),
            "student": self.student.to_dict() if self.student else None,
            "documents": [
                {
                    "id": d.id,
                    "document_category": d.document_category,
                    "original_filename": d.original_filename,
                    "mime_type": d.mime_type,
                    "file_size": d.file_size,
                    "download_url": f"/documents/{d.id}",
                }
                for d in self.documents
            ],
        }


class LeaveDocument(db.Model):
    __tablename__ = "leave_documents"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    document_category = db.Column(db.String(80), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False, unique=True)
    storage_rel_path = db.Column(db.String(500), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    file_size = db.Column(db.Integer, nullable=False)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    application = db.relationship("LeaveApplication", back_populates="documents")

    @property
    def is_image(self) -> bool:
        return self.mime_type in {"image/jpeg", "image/png"}

    @property
    def human_size(self) -> str:
        if self.file_size < 1024:
            return f"{self.file_size} B"
        if self.file_size < 1024 * 1024:
            return f"{self.file_size / 1024:.1f} KB"
        return f"{self.file_size / (1024 * 1024):.2f} MB"


class ApplicationStatusHistory(db.Model):
    __tablename__ = "application_status_history"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    mentor_id = db.Column(db.String(32), nullable=True)
    stage = db.Column(db.String(60), nullable=False)
    previous_status = db.Column(db.String(40), nullable=True)
    new_status = db.Column(db.String(40), nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    changed_by = db.Column(db.String(100), nullable=False, default="System")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    application = db.relationship("LeaveApplication", back_populates="status_history")


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("leave_applications.id", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    mentor_remarks = db.Column(db.Text, nullable=True)
    notification_type = db.Column(db.String(50), nullable=False, default="info")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    email_sent = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class MentorNotification(db.Model):
    __tablename__ = "mentor_notifications"
    __table_args__ = (
        db.UniqueConstraint("mentor_id", "event_key", name="uq_mentor_notif_event"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    mentor_id = db.Column(
        db.String(32),
        db.ForeignKey("mentors.mentor_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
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

"""Shared read-only ORM mappings connecting Attendance Coordinator Portal to existing tables."""

import re
from datetime import datetime, timezone

from . import db

STANDARD_DEPARTMENT_CODES = {
    "Computer Science & Engineering": "CSE",
    "Information Science & Engineering": "ISE",
    "Artificial Intelligence & Machine Learning": "AIML",
    "Electronics & Communication Engineering": "ECE",
    "Computer & Engineering": "CE",
    "Electrical & Electronics Engineering": "EEE",
    "Mechanical Engineering": "ME",
    "Civil Engineering": "CV",
    "Robotics & Automation": "RA",
}


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def derive_department_code(department_name: str) -> str:
    cleaned = (department_name or "").strip()
    if cleaned in STANDARD_DEPARTMENT_CODES:
        return STANDARD_DEPARTMENT_CODES[cleaned]
    words = [w for w in re.split(r"[^A-Za-z0-9]+", cleaned) if w and w.lower() not in {"and", "of", "the"}]
    return ("".join(w[0].upper() for w in words[:5]) or "DEPT")[:20]


class Department(db.Model):
    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    department_code = db.Column(db.String(20), nullable=False, unique=True)
    department_name = db.Column(db.String(100), nullable=False, unique=True, index=True)
    hod_id = db.Column(db.String(40), nullable=True, unique=True, index=True)
    coordinator_id = db.Column(db.String(40), nullable=True, unique=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @classmethod
    def get_or_create(cls, department_name: str):
        name = (department_name or "").strip()
        if not name:
            return None
        dept = cls.query.filter_by(department_name=name).first()
        if not dept:
            base_code = derive_department_code(name)
            code = base_code
            suffix = 1
            while cls.query.filter_by(department_code=code).first():
                suffix += 1
                code = f"{base_code[:16]}{suffix}"
            dept = cls(department_code=code, department_name=name)
            db.session.add(dept)
            db.session.flush()
        return dept


class HOD(db.Model):
    __tablename__ = "hods"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    hod_id = db.Column(db.String(40), nullable=False, unique=True, index=True)
    employee_id = db.Column(db.String(40), nullable=False, unique=True)
    full_name = db.Column(db.String(120), nullable=False)
    department = db.Column(db.String(100), nullable=False, unique=True, index=True)
    department_id = db.Column(db.Integer, nullable=True, index=True)
    email = db.Column(db.String(150), nullable=False, unique=True)
    mobile_number = db.Column(db.String(20), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    status = db.Column(db.Enum("active", "inactive", name="hod_status_enum"), nullable=False, default="active")
    signature_path = db.Column(db.String(255), nullable=True)
    signature_updated_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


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
    status = db.Column(db.Enum("active", "inactive", name="mentor_status_enum"), nullable=False, default="active")
    notify_email = db.Column(db.Boolean, nullable=False, default=True)
    notify_in_app = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    students = db.relationship("Student", back_populates="mentor", lazy="dynamic")

    def to_directory_dict(self) -> dict:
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
            "status": self.status,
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

    mentor = db.relationship("Mentor", back_populates="students")
    leave_applications = db.relationship("LeaveApplication", back_populates="student", lazy="dynamic")

    def to_directory_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "usn": self.usn,
            "department": self.department,
            "semester": self.semester,
            "section": self.section,
            "academic_year": self.academic_year,
            "college_email": self.college_email,
            "mobile_number": self.mobile_number,
            "mentor_id": self.mentor_id,
            "mentor_name": self.mentor.mentor_name if self.mentor else self.mentor_id,
            "is_active": self.is_active,
        }


class LeaveApplication(db.Model):
    __tablename__ = "leave_applications"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_code = db.Column(db.String(32), nullable=False, unique=True, index=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    mentor_id = db.Column(
        db.String(32),
        db.ForeignKey("mentors.mentor_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    hod_id = db.Column(db.String(40), nullable=True)
    department_id = db.Column(db.Integer, nullable=True)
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
    mentor = db.relationship("Mentor", lazy="joined")
    documents = db.relationship("LeaveDocument", back_populates="application")
    certificates = db.relationship(
        "EventCertificate",
        back_populates="application",
        order_by="EventCertificate.uploaded_at.desc()",
    )

    @property
    def is_step2_unlocked(self) -> bool:
        return self.status == "Approved" and self.hod_status == "Approved"

    @property
    def formatted_days(self) -> str:
        val = float(self.total_days)
        if val.is_integer():
            days = int(val)
            return f"{days} Day" if days == 1 else f"{days} Days"
        return f"{val:.1f} Days"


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
        return self.mime_type.startswith("image/")

    @property
    def human_size(self) -> str:
        if self.file_size < 1024:
            return f"{self.file_size} B"
        if self.file_size < 1024 * 1024:
            return f"{self.file_size / 1024:.1f} KB"
        return f"{self.file_size / (1024 * 1024):.1f} MB"


class EventCertificate(db.Model):
    __tablename__ = "event_certificates"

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

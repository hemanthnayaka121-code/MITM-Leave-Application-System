"""Student database model."""

from datetime import datetime, timezone

from . import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Student(db.Model):
    """Represents a registered college student."""

    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    full_name = db.Column(db.String(120), nullable=False)
    usn = db.Column(db.String(30), nullable=False, unique=True, index=True)
    department = db.Column(db.String(100), nullable=False)
    semester = db.Column(db.String(20), nullable=False)
    section = db.Column(db.String(10), nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)
    college_name = db.Column(
        db.String(180),
        nullable=False,
        default="Maharaja Institute of Technology Mysuru",
    )
    college_email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    pending_email = db.Column(db.String(150), nullable=True)
    email_verified = db.Column(db.Boolean, nullable=False, default=True)
    mobile_number = db.Column(db.String(20), nullable=False)
    mentor_id = db.Column(
        db.String(32),
        db.ForeignKey("mentors.mentor_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    password_hash = db.Column(db.String(255), nullable=False)
    profile_picture = db.Column(db.String(255), nullable=True)
    role = db.Column(db.String(20), nullable=False, default="student")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    mentor = db.relationship("Mentor", back_populates="students")

    leave_applications = db.relationship(
        "LeaveApplication",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    documents = db.relationship(
        "LeaveDocument",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    certificates = db.relationship(
        "EventCertificate",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    @property
    def initials(self):
        parts = [p for p in self.full_name.strip().split() if p]
        if not parts:
            return "ST"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return f"{parts[0][0]}{parts[-1][0]}".upper()

    def to_dict(self):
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
            "mentor_name": self.mentor.mentor_name if self.mentor else None,
            "mentor_department": self.mentor.department if self.mentor else None,
        }

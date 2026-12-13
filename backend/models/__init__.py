"""Database models package."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from .attendance_coordinator import AttendanceCoordinator
from .department import Department
from .event_certificate import EventCertificate
from .hod import HOD
from .leave_application import LeaveApplication
from .leave_document import LeaveDocument
from .mentor import Mentor
from .mentor_reassignment import MentorReassignmentLog
from .notification import Notification
from .portal_notifications import HodNotification, MentorNotification
from .status_history import ApplicationStatusHistory
from .student import Student

__all__ = [
    "db",
    "AttendanceCoordinator",
    "Department",
    "HOD",
    "HodNotification",
    "Mentor",
    "MentorNotification",
    "MentorReassignmentLog",
    "Student",
    "LeaveApplication",
    "LeaveDocument",
    "EventCertificate",
    "ApplicationStatusHistory",
    "Notification",
]

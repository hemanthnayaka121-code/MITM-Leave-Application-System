"""SQLAlchemy models for the HOD Leave Approval Portal."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from .department import Department
from .hod import HOD
from .hod_audit_log import HodAuditLog
from .shared_models import (
    ApplicationStatusHistory,
    HodNotification,
    LeaveApplication,
    LeaveDocument,
    Mentor,
    MentorNotification,
    Notification,
    Student,
)

__all__ = [
    "db",
    "Department",
    "HOD",
    "HodAuditLog",
    "HodNotification",
    "Mentor",
    "Student",
    "LeaveApplication",
    "LeaveDocument",
    "ApplicationStatusHistory",
    "Notification",
    "MentorNotification",
]

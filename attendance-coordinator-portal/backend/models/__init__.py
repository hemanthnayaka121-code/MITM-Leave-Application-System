"""SQLAlchemy models for the Attendance Coordinator Portal."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from .coordinator import AttendanceCoordinator, CoordinatorAuditLog, CoordinatorIdSequence
from .shared_models import (
    HOD,
    ApplicationStatusHistory,
    Department,
    EventCertificate,
    LeaveApplication,
    LeaveDocument,
    Mentor,
    Notification,
    Student,
)

__all__ = [
    "db",
    "AttendanceCoordinator",
    "CoordinatorIdSequence",
    "CoordinatorAuditLog",
    "ApplicationStatusHistory",
    "Department",
    "HOD",
    "Mentor",
    "Student",
    "LeaveApplication",
    "LeaveDocument",
    "EventCertificate",
    "Notification",
]

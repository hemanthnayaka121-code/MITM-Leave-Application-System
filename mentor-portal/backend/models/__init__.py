"""Shared and Mentor-specific SQLAlchemy database models."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from .department import Department
from .mentor import Mentor, MentorIdSequence
from .mentor_notification import MentorAuditLog, MentorNotification
from .shared_hod import HOD, HodNotification
from .shared_student import (
    ApplicationStatusHistory,
    LeaveApplication,
    LeaveDocument,
    Notification,
    Student,
)

__all__ = [
    "db",
    "Department",
    "HOD",
    "HodNotification",
    "Mentor",
    "MentorIdSequence",
    "Student",
    "LeaveApplication",
    "LeaveDocument",
    "ApplicationStatusHistory",
    "Notification",
    "MentorNotification",
    "MentorAuditLog",
]

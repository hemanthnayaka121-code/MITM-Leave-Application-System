"""Notification and optional SMTP email dispatch service."""

import smtplib
from email.message import EmailMessage

from flask import current_app

from backend.models import Notification, db


def is_smtp_configured() -> bool:
    """Return True if SMTP host and credentials are configured."""
    cfg = current_app.config
    return bool(cfg.get("SMTP_HOST") and cfg.get("SMTP_USERNAME") and cfg.get("SMTP_PASSWORD"))


def send_email_if_configured(recipient_email: str, subject: str, body_text: str) -> bool:
    """Send a plain-text email when SMTP credentials are configured."""
    if not recipient_email or not is_smtp_configured():
        return False

    cfg = current_app.config
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("SMTP_FROM_EMAIL") or cfg.get("SMTP_USERNAME")
    msg["To"] = recipient_email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(cfg["SMTP_HOST"], int(cfg["SMTP_PORT"]), timeout=10) as server:
            if cfg.get("SMTP_USE_TLS", True):
                server.starttls()
            server.login(cfg["SMTP_USERNAME"], cfg["SMTP_PASSWORD"])
            server.send_message(msg)
        return True
    except Exception as exc:
        current_app.logger.warning("SMTP dispatch skipped/failed: %s", exc)
        return False


def create_notification(
    student,
    title: str,
    message: str,
    notification_type: str = "info",
    application=None,
    mentor_remarks: str = None,
    send_email: bool = True,
) -> Notification:
    """Create a database notification and optionally send an SMTP email."""
    email_sent = False
    if send_email and student.college_email:
        email_body = (
            f"Hello {student.full_name} ({student.usn}),\n\n"
            f"{message}\n"
        )
        if mentor_remarks:
            email_body += f"\nMentor Remarks: {mentor_remarks}\n"
        email_body += "\nRegards,\nSmart Student Leave Portal"
        email_sent = send_email_if_configured(
            student.college_email,
            f"[{current_app.config.get('PORTAL_NAME', 'Leave Portal')}] {title}",
            email_body,
        )

    notification = Notification(
        student_id=student.id,
        application_id=application.id if application else None,
        title=title,
        message=message,
        mentor_remarks=mentor_remarks,
        notification_type=notification_type,
        is_read=False,
        email_sent=email_sent,
    )
    db.session.add(notification)
    return notification


def notify_application_submitted(student, application):
    """Notify student when an application is submitted."""
    return create_notification(
        student=student,
        application=application,
        title=f"Application {application.application_code} Submitted",
        message=(
            f"Your {application.leave_type} application for "
            f"{application.start_date.strftime('%d %b %Y')} to "
            f"{application.end_date.strftime('%d %b %Y')} ({application.formatted_days}) "
            "has been submitted successfully and routed to your Class Mentor."
        ),
        notification_type="submitted",
    )


def notify_application_cancelled(student, application):
    """Notify student when an application is cancelled."""
    return create_notification(
        student=student,
        application=application,
        title=f"Application {application.application_code} Cancelled",
        message=(
            f"Your pending {application.leave_type} application "
            f"({application.start_date.strftime('%d %b %Y')} - "
            f"{application.end_date.strftime('%d %b %Y')}) has been cancelled."
        ),
        notification_type="cancelled",
    )


def notify_status_update(student, application, new_status: str, mentor_remarks: str = None):
    """Notify student on Under Review, Approved, Rejected, or Resubmission Required updates."""
    type_map = {
        "Under Review": ("submitted", "Under Review by Mentor"),
        "Approved": ("approved", "Approved"),
        "Rejected": ("rejected", "Rejected"),
        "Resubmission Required": ("proof_requested", "Additional Proof / Resubmission Requested"),
    }
    notif_type, label = type_map.get(new_status, ("info", new_status))
    return create_notification(
        student=student,
        application=application,
        title=f"Application {application.application_code}: {label}",
        message=(
            f"Your {application.leave_type} application "
            f"({application.start_date.strftime('%d %b %Y')} to "
            f"{application.end_date.strftime('%d %b %Y')}) status was updated to {new_status}."
        ),
        mentor_remarks=mentor_remarks,
        notification_type=notif_type,
    )

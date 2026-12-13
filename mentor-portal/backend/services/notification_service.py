"""Internal Mentor notifications, Student status notifications, and SMTP email service."""

import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from flask import current_app

from backend.models import (
    ApplicationStatusHistory,
    LeaveApplication,
    Mentor,
    MentorNotification,
    Notification,
    db,
)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_smtp_configured() -> bool:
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


def create_mentor_notification(
    mentor: Mentor,
    title: str,
    message: str,
    notification_type: str = "info",
    application: LeaveApplication = None,
    student=None,
    event_key: str = None,
    send_email: bool = True,
):
    """Create a MentorNotification idempotently (by event_key if provided)."""
    if not mentor.notify_in_app:
        return None

    if event_key:
        existing = MentorNotification.query.filter_by(
            mentor_id=mentor.mentor_id, event_key=event_key
        ).first()
        if existing:
            return existing

    email_sent = False
    if send_email and mentor.notify_email and mentor.email:
        email_sent = send_email_if_configured(
            mentor.email,
            f"[{current_app.config.get('PORTAL_NAME', 'Mentor Portal')}] {title}",
            f"Hello {mentor.mentor_name} ({mentor.mentor_id}),\n\n{message}\n\nRegards,\nMentor Management Portal",
        )

    notif = MentorNotification(
        mentor_id=mentor.mentor_id,
        application_id=application.id if application else None,
        student_id=student.id if student else (application.student_id if application else None),
        event_key=event_key,
        title=title[:150],
        message=message,
        notification_type=notification_type,
        is_read=False,
        email_sent=email_sent,
    )
    db.session.add(notif)
    return notif


def sync_mentor_notifications(mentor: Mentor) -> int:
    """Sync mentor alerts from shared leave_applications & history (new, resubmitted, cancelled, overdue)."""
    if not mentor or not mentor.notify_in_app:
        return 0

    existing_keys = {
        row[0]
        for row in db.session.query(MentorNotification.event_key)
        .filter(
            MentorNotification.mentor_id == mentor.mentor_id,
            MentorNotification.event_key.isnot(None),
        )
        .all()
    }

    apps = (
        LeaveApplication.query.filter_by(mentor_id=mentor.mentor_id)
        .order_by(LeaveApplication.submitted_at.desc())
        .all()
    )
    created = 0
    reminder_cutoff = utcnow() - timedelta(hours=48)

    for app_obj in apps:
        student = app_obj.student
        student_label = f"{student.full_name} ({student.usn})" if student else f"Student #{app_obj.student_id}"

        # 1. New leave application alert
        new_key = f"app_new:{app_obj.id}"
        if new_key not in existing_keys:
            create_mentor_notification(
                mentor=mentor,
                application=app_obj,
                student=student,
                event_key=new_key,
                title=f"New Leave Application: {app_obj.application_code}",
                message=(
                    f"{student_label} submitted a {app_obj.leave_type} request "
                    f"({app_obj.start_date.strftime('%d %b %Y')} to {app_obj.end_date.strftime('%d %b %Y')}, "
                    f"{app_obj.formatted_days})."
                ),
                notification_type="new_application",
                send_email=False,
            )
            existing_keys.add(new_key)
            created += 1

        # 2. Student resubmission alerts (can occur multiple times)
        resub_entries = [
            h
            for h in app_obj.status_history
            if h.stage == "Application Submitted"
            and h.remarks
            and "resubmitted" in h.remarks.lower()
        ]
        for hist in resub_entries:
            resub_key = f"app_resub:{app_obj.id}:{hist.id}"
            if resub_key not in existing_keys:
                create_mentor_notification(
                    mentor=mentor,
                    application=app_obj,
                    student=student,
                    event_key=resub_key,
                    title=f"Student Resubmitted: {app_obj.application_code}",
                    message=f"{student_label} updated supporting details/documents and resubmitted {app_obj.application_code}.",
                    notification_type="resubmission",
                    send_email=False,
                )
                existing_keys.add(resub_key)
                created += 1

        # 3. Cancellation alert
        if app_obj.status == "Cancelled":
            cancel_key = f"app_cancel:{app_obj.id}"
            if cancel_key not in existing_keys:
                create_mentor_notification(
                    mentor=mentor,
                    application=app_obj,
                    student=student,
                    event_key=cancel_key,
                    title=f"Application Cancelled: {app_obj.application_code}",
                    message=f"{student_label} cancelled their pending leave application {app_obj.application_code}.",
                    notification_type="cancelled",
                    send_email=False,
                )
                existing_keys.add(cancel_key)
                created += 1

        # 4. Pending >48h reminder
        if app_obj.status == "Pending" and app_obj.submitted_at and app_obj.submitted_at <= reminder_cutoff:
            rem_key = f"app_reminder:{app_obj.id}:{utcnow().strftime('%Y-%m-%d')}"
            if rem_key not in existing_keys:
                create_mentor_notification(
                    mentor=mentor,
                    application=app_obj,
                    student=student,
                    event_key=rem_key,
                    title=f"Pending Reminder: {app_obj.application_code}",
                    message=f"Leave application {app_obj.application_code} from {student_label} has been pending review for over 48 hours.",
                    notification_type="reminder",
                    send_email=False,
                )
                existing_keys.add(rem_key)
                created += 1

    if created > 0:
        db.session.commit()
    return created


def notify_student_status_update(student, application: LeaveApplication, mentor: Mentor, new_status: str, mentor_remarks: str = None):
    """Insert an immediate notification in the shared Student Portal notifications table."""
    type_map = {
        "Under Review": ("submitted", "Under Review by Mentor"),
        "Approved": ("approved", "Approved"),
        "Rejected": ("rejected", "Rejected"),
        "Resubmission Required": ("proof_requested", "Additional Proof / Resubmission Requested"),
    }
    notif_type, label = type_map.get(new_status, ("info", new_status))
    title = f"Application {application.application_code}: {label}"
    message = (
        f"Your {application.leave_type} application "
        f"({application.start_date.strftime('%d %b %Y')} to {application.end_date.strftime('%d %b %Y')}) "
        f"was updated to {new_status} by {mentor.mentor_name} ({mentor.mentor_id})."
    )

    email_sent = False
    if student and student.college_email:
        email_body = (
            f"Hello {student.full_name} ({student.usn}),\n\n"
            f"{message}\n"
        )
        if mentor_remarks:
            email_body += f"\nMentor Remarks: {mentor_remarks}\n"
        email_body += "\nRegards,\nSmart Student Leave Portal"
        email_sent = send_email_if_configured(
            student.college_email,
            f"[Smart Student Leave Portal] {title}",
            email_body,
        )

    notif = Notification(
        student_id=student.id,
        application_id=application.id,
        title=title[:150],
        message=message,
        mentor_remarks=mentor_remarks or None,
        notification_type=notif_type,
        is_read=False,
        email_sent=email_sent,
    )
    db.session.add(notif)
    return notif

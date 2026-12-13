"""Mentor dashboard, Mentor ID QR code, Mentor ID card PDF, and profile photo routes."""

from flask import Blueprint, abort, g, redirect, render_template, send_file, url_for

from backend.middleware.auth_middleware import get_authenticated_mentor, mentor_required
from backend.models import LeaveApplication, MentorNotification, db
from backend.services.audit_service import record_audit_log
from backend.services.auth_service import resolve_mentor_upload_path
from backend.services.mentor_id_service import generate_mentor_id_card_pdf, generate_mentor_qr_png
from backend.services.notification_service import sync_mentor_notifications
from backend.services.review_service import get_mentor_dashboard_stats

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
def root_redirect():
    """Redirect root URL to mentor dashboard or login."""
    if get_authenticated_mentor():
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@mentor_required
def index():
    """Render the Mentor Portal dashboard with live DB statistics, charts, quick review, and alerts."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    stats = get_mentor_dashboard_stats(mentor)

    recent_applications = (
        LeaveApplication.query.filter_by(mentor_id=mentor.mentor_id)
        .order_by(LeaveApplication.submitted_at.desc())
        .limit(6)
        .all()
    )
    pending_quick_list = (
        LeaveApplication.query.filter(
            LeaveApplication.mentor_id == mentor.mentor_id,
            LeaveApplication.status.in_(["Pending", "Under Review"]),
        )
        .order_by(LeaveApplication.submitted_at.asc())
        .limit(5)
        .all()
    )
    recent_notifications = (
        MentorNotification.query.filter_by(mentor_id=mentor.mentor_id)
        .order_by(MentorNotification.created_at.desc())
        .limit(5)
        .all()
    )

    return render_template(
        "dashboard/index.html",
        mentor=mentor,
        stats=stats,
        recent_applications=recent_applications,
        pending_quick_list=pending_quick_list,
        recent_notifications=recent_notifications,
    )


@dashboard_bp.route("/mentor-id/qr.png")
@mentor_required
def mentor_qr_image():
    """Serve a QR code PNG encoding the authenticated mentor's official Mentor ID."""
    mentor = g.current_mentor
    qr_buf = generate_mentor_qr_png(mentor.mentor_id)
    return send_file(qr_buf, mimetype="image/png", as_attachment=False)


@dashboard_bp.route("/mentor-id/card.pdf")
@mentor_required
def download_id_card():
    """Generate and download the official ReportLab Mentor ID Card PDF."""
    mentor = g.current_mentor
    photo_path = resolve_mentor_upload_path(mentor.profile_photo) if mentor.profile_photo else None
    pdf_buf = generate_mentor_id_card_pdf(mentor, photo_path=photo_path)

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTOR_ID_CARD_DOWNLOADED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details=f"Downloaded Mentor ID Card PDF for {mentor.mentor_id}.",
    )
    db.session.commit()

    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"Mentor_ID_Card_{mentor.mentor_id}.pdf",
    )


@dashboard_bp.route("/mentor/photo")
@mentor_required
def mentor_photo():
    """Serve the authenticated mentor's private profile photo."""
    mentor = g.current_mentor
    if not mentor.profile_photo:
        abort(404)
    path = resolve_mentor_upload_path(mentor.profile_photo)
    if not path:
        abort(404)
    return send_file(path, as_attachment=False)

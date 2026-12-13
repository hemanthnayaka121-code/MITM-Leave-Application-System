"""Student dashboard routes and chart analytics."""

from datetime import date, timedelta

from flask import Blueprint, g, redirect, render_template, url_for
from sqlalchemy import func

from backend.models import HOD, EventCertificate, LeaveApplication, Notification, db
from backend.services.auth_service import get_authenticated_student, student_required
from backend.services.certificate_service import CERTIFICATE_CATEGORIES

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
def root_redirect():
    """Redirect root URL to student dashboard or login."""
    if get_authenticated_student():
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@student_required
def index():
    """Render the main student dashboard with live MySQL data and Chart.js metrics."""
    student = g.current_student
    today = date.today()

    base_q = LeaveApplication.query.filter_by(student_id=student.id)

    total_apps = base_q.count()
    approved_apps = base_q.filter_by(status="Approved").count()
    pending_apps = base_q.filter_by(status="Pending").count()
    under_review_apps = base_q.filter_by(status="Under Review").count()
    rejected_apps = base_q.filter_by(status="Rejected").count()
    resubmit_apps = base_q.filter_by(status="Resubmission Required").count()
    cancelled_apps = base_q.filter_by(status="Cancelled").count()

    recent_applications = (
        base_q.order_by(LeaveApplication.submitted_at.desc()).limit(5).all()
    )

    upcoming_approved = (
        base_q.filter(
            LeaveApplication.status == "Approved",
            LeaveApplication.end_date >= today,
        )
        .order_by(LeaveApplication.start_date.asc())
        .limit(5)
        .all()
    )

    recent_notifications = (
        Notification.query.filter_by(student_id=student.id)
        .order_by(Notification.created_at.desc())
        .limit(5)
        .all()
    )

    all_student_apps = base_q.order_by(LeaveApplication.submitted_at.desc()).all()
    unlocked_applications = [a for a in all_student_apps if a.is_step2_unlocked]
    step2_certificates = (
        EventCertificate.query.filter_by(student_id=student.id)
        .order_by(EventCertificate.uploaded_at.desc())
        .all()
    )
    department_hod = HOD.query.filter_by(department=student.department, status="active").first()
    latest_app = all_student_apps[0] if all_student_apps else None

    # Monthly application counts for the past 6 months for Chart.js bar chart
    month_labels = []
    month_counts = []
    for offset in range(5, -1, -1):
        # Compute first day of target month safely
        ref_year = today.year
        ref_month = today.month - offset
        while ref_month <= 0:
            ref_month += 12
            ref_year -= 1
        month_start = date(ref_year, ref_month, 1)
        if ref_month == 12:
            next_month_start = date(ref_year + 1, 1, 1)
        else:
            next_month_start = date(ref_year, ref_month + 1, 1)

        count = (
            db.session.query(func.count(LeaveApplication.id))
            .filter(
                LeaveApplication.student_id == student.id,
                LeaveApplication.submitted_at >= month_start,
                LeaveApplication.submitted_at < next_month_start,
            )
            .scalar()
            or 0
        )
        month_labels.append(month_start.strftime("%b %Y"))
        month_counts.append(int(count))

    chart_data = {
        "status_labels": ["Approved", "Pending", "Under Review", "Rejected", "Resubmission", "Cancelled"],
        "status_counts": [
            approved_apps,
            pending_apps,
            under_review_apps,
            rejected_apps,
            resubmit_apps,
            cancelled_apps,
        ],
        "month_labels": month_labels,
        "month_counts": month_counts,
    }

    return render_template(
        "dashboard/index.html",
        student=student,
        stats={
            "total": total_apps,
            "approved": approved_apps,
            "pending": pending_apps + under_review_apps,
            "under_review": under_review_apps,
            "rejected": rejected_apps,
            "resubmission": resubmit_apps,
        },
        recent_applications=recent_applications,
        all_applications=all_student_apps,
        unlocked_applications=unlocked_applications,
        step2_certificates=step2_certificates,
        department_hod=department_hod,
        latest_app=latest_app,
        certificate_categories=CERTIFICATE_CATEGORIES,
        upcoming_approved=upcoming_approved,
        recent_notifications=recent_notifications,
        chart_data=chart_data,
        today=today,
        tomorrow=today + timedelta(days=1),
    )

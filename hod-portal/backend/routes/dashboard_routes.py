"""HOD Portal dashboard routes."""

from flask import Blueprint, g, redirect, render_template, url_for

from backend.middleware.auth_middleware import get_authenticated_hod, hod_required
from backend.models import HodNotification
from backend.services.hod_review_service import get_hod_dashboard_stats, sync_department_mentor_approved_applications

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
def root_redirect():
    if get_authenticated_hod():
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@hod_required
def index():
    """Render the clean HOD dashboard with real department statistics and recent applications."""
    hod = g.current_hod
    sync_department_mentor_approved_applications(hod)
    stats = get_hod_dashboard_stats(hod)
    recent_notifications = (
        HodNotification.query.filter_by(hod_id=hod.hod_id)
        .order_by(HodNotification.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "dashboard/index.html",
        hod=hod,
        stats=stats,
        recent_notifications=recent_notifications,
    )

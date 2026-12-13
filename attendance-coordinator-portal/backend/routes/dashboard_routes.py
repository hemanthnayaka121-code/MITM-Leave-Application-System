"""Attendance Coordinator dashboard routes."""

from flask import Blueprint, g, redirect, render_template, url_for

from backend.middleware.auth_middleware import coordinator_required, get_authenticated_coordinator
from backend.services.coordinator_directory_service import get_department_dashboard_summary

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
def root_redirect():
    if get_authenticated_coordinator():
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@coordinator_required
def index():
    """Render the Attendance Coordinator dashboard scoped to their assigned department."""
    coordinator = g.current_coordinator
    summary = get_department_dashboard_summary(coordinator)
    return render_template(
        "dashboard/index.html",
        coordinator=coordinator,
        summary=summary,
    )

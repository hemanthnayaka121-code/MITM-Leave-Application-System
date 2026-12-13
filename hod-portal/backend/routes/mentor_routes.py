"""Department Mentors directory routes for the HOD Leave Approval Portal."""

from flask import Blueprint, g, render_template, request

from backend.middleware.auth_middleware import hod_required
from backend.services.hod_mentor_service import get_department_mentors

mentor_bp = Blueprint("mentors", __name__, url_prefix="/mentors")


@mentor_bp.route("/")
@hod_required
def index():
    """Display and search all mentors registered in the authenticated HOD's department."""
    hod = g.current_hod
    search_query = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()

    data = get_department_mentors(hod, search_query=search_query, status_filter=status_filter)
    return render_template(
        "mentors/index.html",
        hod=hod,
        department_record=data["department"],
        mentors=data["mentors"],
        total_mentors=data["total_count"],
        active_mentors=data["active_count"],
        inactive_mentors=data["inactive_count"],
        search_query=search_query,
        status_filter=status_filter,
    )

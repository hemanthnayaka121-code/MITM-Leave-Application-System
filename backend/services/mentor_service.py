"""Mentor authentication, authorization, and leave review service."""

from functools import wraps

from flask import g, jsonify, session

from backend.models import ApplicationStatusHistory, HOD, HodNotification, LeaveApplication, Mentor, db
from backend.services.auth_service import verify_password
from backend.services.leave_service import utcnow
from backend.services.notification_service import notify_status_update

MENTOR_ALLOWED_STATUSES = {"Under Review", "Approved", "Rejected", "Resubmission Required"}


def authenticate_mentor(identifier: str, password: str):
    """Authenticate an active mentor by Mentor ID or email."""
    ident = (identifier or "").strip()
    if not ident or not password:
        return None
    mentor = Mentor.query.filter(
        (Mentor.mentor_id == ident.upper()) | (Mentor.email == ident.lower())
    ).first()
    if not mentor or mentor.status != "active":
        return None
    if not verify_password(mentor.password_hash, password):
        return None
    return mentor


def login_mentor_session(mentor: Mentor):
    """Establish an authenticated mentor session without trusting frontend IDs."""
    session.clear()
    g.pop("csrf_token", None)
    session.permanent = True
    session["mentor_id"] = mentor.mentor_id
    session["role"] = "mentor"
    session["mentor_name"] = mentor.mentor_name


def get_authenticated_mentor():
    """Load the active Mentor solely from the server-side authenticated session."""
    mentor_id = session.get("mentor_id")
    role = session.get("role")
    if not mentor_id or role != "mentor":
        return None
    return Mentor.query.filter_by(mentor_id=mentor_id, status="active").first()


def api_mentor_required(view_func):
    """Protect mentor REST API routes strictly from authenticated session identity."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        mentor_id = session.get("mentor_id")
        role = session.get("role")
        if not mentor_id:
            return jsonify({"error": "Authentication required. Please sign in as a mentor."}), 401
        if role != "mentor":
            return jsonify({"error": "Forbidden. Mentor role required."}), 403
        mentor = Mentor.query.filter_by(mentor_id=mentor_id, status="active").first()
        if not mentor:
            session.clear()
            return jsonify({"error": "Invalid or inactive mentor session."}), 401
        g.current_mentor = mentor
        return view_func(*args, **kwargs)

    return wrapped


def get_mentor_applications(mentor: Mentor, status_filter: str = None):
    """Fetch leave applications assigned strictly to the authenticated mentor."""
    query = LeaveApplication.query.filter_by(mentor_id=mentor.mentor_id)
    if status_filter:
        query = query.filter_by(status=status_filter)
    return query.order_by(LeaveApplication.submitted_at.desc()).all()


def get_mentor_application_by_id(mentor: Mentor, application_id: int):
    """Fetch an application and enforce mentor ownership."""
    application = db.session.get(LeaveApplication, application_id)
    if not application:
        return None, 404
    if application.mentor_id != mentor.mentor_id:
        return None, 403
    return application, None


def update_application_status_by_mentor(
    mentor: Mentor,
    application: LeaveApplication,
    new_status: str,
    remarks: str = "",
):
    """Validate and apply a mentor status decision with full history & student notification."""
    if application.mentor_id != mentor.mentor_id:
        return False, "Forbidden: application is not assigned to this mentor.", 403

    if new_status not in MENTOR_ALLOWED_STATUSES:
        return (
            False,
            f"Invalid status '{new_status}'. Allowed: {', '.join(sorted(MENTOR_ALLOWED_STATUSES))}.",
            400,
        )

    if application.status == "Cancelled":
        return False, "Cancelled applications cannot be modified.", 400

    cleaned_remarks = (remarks or "").strip()
    if new_status == "Rejected" and not cleaned_remarks:
        return False, "Rejection remarks are mandatory when rejecting a leave application.", 400
    if new_status == "Resubmission Required" and not cleaned_remarks:
        return False, "Please specify what additional documents or details are required.", 400

    now = utcnow()
    application.status = new_status
    if new_status == "Approved":
        if mentor.signature_path:
            application.mentor_signature_path = mentor.signature_path
        dept_hod = (
            HOD.query.filter_by(department=application.student.department, status="active").first()
            if application.student
            else None
        )
        if dept_hod:
            application.hod_id = dept_hod.hod_id
            application.hod_status = "Pending"
            if not HodNotification.query.filter_by(
                hod_id=dept_hod.hod_id, event_key=f"mentor_approved:{application.id}"
            ).first():
                db.session.add(
                    HodNotification(
                        hod_id=dept_hod.hod_id,
                        application_id=application.id,
                        student_id=application.student_id,
                        event_key=f"mentor_approved:{application.id}",
                        title=f"Pending HOD Approval: {application.application_code}",
                        message=(
                            f"Mentor {mentor.mentor_name} ({mentor.mentor_id}) approved "
                            f"{application.student.full_name} ({application.student.usn})'s {application.leave_type} request."
                        ),
                        notification_type="info",
                        is_read=False,
                        created_at=now,
                    )
                )
    else:
        application.mentor_signature_path = None
    if cleaned_remarks:
        application.mentor_remarks = cleaned_remarks
    application.reviewed_at = now
    application.status_updated_at = now

    stage_name = "Mentor Reviewing" if new_status == "Under Review" else new_status
    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            stage=stage_name,
            remarks=cleaned_remarks or f"Status updated to {new_status}.",
            changed_by=f"{mentor.mentor_name} ({mentor.mentor_id})",
            created_at=now,
        )
    )

    notify_status_update(
        application.student,
        application,
        new_status,
        mentor_remarks=cleaned_remarks or None,
    )
    return True, f"Application {application.application_code} updated to '{new_status}'.", 200

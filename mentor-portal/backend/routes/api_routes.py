"""Shared REST API endpoints for the Mentor Portal and Student Portal verification integration."""

from flask import Blueprint, current_app, g, jsonify, request, send_file, url_for
from flask_wtf.csrf import generate_csrf
from sqlalchemy.exc import IntegrityError

from backend.middleware.auth_middleware import (
    api_mentor_required,
    login_rate_limiter,
    make_rate_limit_key,
)
from backend.models import LeaveDocument, Mentor, MentorNotification, db
from backend.services.audit_service import record_audit_log
from backend.services.auth_service import (
    authenticate_mentor,
    login_mentor_session,
    logout_portal_session,
    register_and_activate_mentor,
    validate_mentor_registration_data,
)
from backend.services.mentee_service import add_mentee, bulk_import_mentees, update_mentee
from backend.services.notification_service import sync_mentor_notifications
from backend.services.review_service import (
    forward_application_to_hod,
    get_assigned_students,
    get_mentor_application_by_id,
    get_mentor_applications,
    get_mentor_dashboard_stats,
    resolve_shared_document_path,
    update_application_status_by_mentor,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _extract_payload():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


@api_bp.route("/csrf-token", methods=["GET"])
def get_csrf_token():
    """Return an active CSRF token for session-bound API clients."""
    return jsonify({"csrf_token": generate_csrf()}), 200


@api_bp.route("/mentors/verify/<string:mentor_id>", methods=["GET"])
def verify_mentor_id_api(mentor_id):
    """Shared verification endpoint used by Student Portal to verify Mentor IDs during registration."""
    normalized = (mentor_id or "").strip().upper()
    mentor = db.session.get(Mentor, normalized)
    if not mentor:
        return jsonify(
            {
                "valid": False,
                "error": f"Mentor ID '{normalized}' does not exist.",
            }
        ), 404

    if mentor.status != "active":
        return jsonify(
            {
                "valid": False,
                "mentor_id": mentor.mentor_id,
                "status": mentor.status,
                "error": f"Mentor '{mentor.mentor_name}' ({mentor.mentor_id}) is currently inactive.",
            }
        ), 400

    return jsonify(
        {
            "valid": True,
            "mentor": {
                "mentor_id": mentor.mentor_id,
                "mentor_name": mentor.mentor_name,
                "department": mentor.department,
                "designation": mentor.designation,
                "status": mentor.status,
            },
        }
    ), 200


@api_bp.route("/mentors/register", methods=["POST"])
def api_register_mentor():
    """Directly register a mentor with mandatory one-time signature and activate immediately."""
    payload = _extract_payload()
    photo_file = request.files.get("profile_photo")
    signature_file = (
        request.files.get("signature_file")
        or request.files.get("signature_pdf")
        or request.files.get("signature")
    )
    errors, cleaned = validate_mentor_registration_data(
        payload, photo_file=photo_file, signature_file=signature_file
    )
    if errors:
        return jsonify({"error": errors[0], "errors": errors}), 400

    try:
        mentor, err = register_and_activate_mentor(
            cleaned, photo_file=photo_file, signature_file=signature_file
        )
        if err:
            db.session.rollback()
            return jsonify({"error": err}), 400
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "Employee ID or email is already registered."}), 409

    return jsonify(
        {
            "message": f"Mentor registered and activated immediately with Mentor ID {mentor.mentor_id}.",
            "mentor": mentor.to_public_dict(),
        }
    ), 201


@api_bp.route("/mentors/login", methods=["POST"])
def api_mentor_login():
    """Authenticate an active mentor with login rate limiting."""
    payload = _extract_payload()
    identifier = (
        payload.get("mentor_id")
        or payload.get("identifier")
        or payload.get("employee_id")
        or payload.get("email")
        or ""
    ).strip()
    password = payload.get("password") or ""

    max_attempts = current_app.config.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 5)
    window_sec = current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 300)
    rl_key = make_rate_limit_key("api_mentor_login", identifier)
    limited, retry_after = login_rate_limiter.is_limited(rl_key, max_attempts, window_sec)
    if limited:
        return jsonify(
            {
                "error": f"Too many failed login attempts. Try again in {retry_after} seconds.",
                "retry_after_seconds": retry_after,
            }
        ), 429

    mentor, err_msg = authenticate_mentor(identifier, password)
    if not mentor:
        login_rate_limiter.record_failure(rl_key, window_sec)
        record_audit_log(
            actor_id=identifier or "anonymous",
            actor_role="public",
            action="API_MENTOR_LOGIN_FAILED",
            details=err_msg,
        )
        db.session.commit()
        return jsonify({"error": err_msg}), 401

    login_rate_limiter.reset(rl_key)
    login_mentor_session(mentor)
    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="API_MENTOR_LOGIN_SUCCESS",
        target_type="mentor",
        target_id=mentor.mentor_id,
    )
    db.session.commit()

    return jsonify({"message": "Mentor signed in.", "mentor": mentor.to_public_dict()}), 200


@api_bp.route("/mentors/logout", methods=["POST"])
def api_mentor_logout():
    logout_portal_session()
    return jsonify({"message": "Signed out successfully."}), 200


@api_bp.route("/mentors/profile", methods=["GET"])
@api_mentor_required
def api_mentor_profile():
    """Return authenticated mentor profile details."""
    return jsonify({"mentor": g.current_mentor.to_public_dict()}), 200


@api_bp.route("/mentors/my-id", methods=["GET"])
@api_mentor_required
def api_mentor_my_id():
    """Return official Mentor ID, department, and ID card/QR download endpoints."""
    mentor = g.current_mentor
    return jsonify(
        {
            "mentor_id": mentor.mentor_id,
            "mentor_name": mentor.mentor_name,
            "department": mentor.department,
            "designation": mentor.designation,
            "employee_id": mentor.employee_id,
            "qr_code_url": url_for("dashboard.mentor_qr_image"),
            "id_card_pdf_url": url_for("dashboard.download_id_card"),
        }
    ), 200


@api_bp.route("/mentors/my-students", methods=["GET"])
@api_mentor_required
def api_mentor_my_students():
    """List solely students assigned to the authenticated mentor."""
    mentor = g.current_mentor
    search_query = (request.args.get("q") or "").strip()
    department = (request.args.get("department") or "").strip()
    semester = (request.args.get("semester") or "").strip()

    rows = get_assigned_students(
        mentor,
        search_query=search_query,
        department=department,
        semester=semester,
    )
    students_payload = []
    for item in rows:
        d = item["student"].to_dict()
        d["statistics"] = {
            "total_applications": item["total_apps"],
            "approved_applications": item["approved_apps"],
            "pending_applications": item["pending_apps"],
            "rejected_applications": item["rejected_apps"],
        }
        students_payload.append(d)

    return jsonify({"mentor_id": mentor.mentor_id, "students": students_payload}), 200


@api_bp.route("/mentors/mentees", methods=["POST"])
@api_mentor_required
def api_add_mentee():
    """Add a single student to My Mentees linked to the authenticated mentor."""
    mentor = g.current_mentor
    student, errors = add_mentee(mentor, _extract_payload())
    if errors:
        db.session.rollback()
        return jsonify({"error": errors[0], "errors": errors}), 400

    db.session.commit()
    return jsonify(
        {
            "message": f"Added {student.full_name} ({student.usn}) to My Mentees.",
            "student": student.to_dict(),
        }
    ), 201


@api_bp.route("/mentors/mentees/<int:student_id>", methods=["PUT", "PATCH"])
@api_mentor_required
def api_update_mentee(student_id):
    """Edit details of an owned mentee."""
    mentor = g.current_mentor
    student, msg, code = update_mentee(mentor, student_id, _extract_payload())
    if not student:
        db.session.rollback()
        return jsonify({"error": msg}), code

    db.session.commit()
    return jsonify({"message": msg, "student": student.to_dict()}), 200


@api_bp.route("/mentors/mentees/import", methods=["POST"])
@api_mentor_required
def api_import_mentees():
    """Bulk import mentees from CSV or XLSX under the authenticated mentor."""
    mentor = g.current_mentor
    summary, err = bulk_import_mentees(mentor, request.files.get("import_file"))
    if err:
        db.session.rollback()
        return jsonify({"error": err}), 400

    db.session.commit()
    return jsonify(summary), 200


@api_bp.route("/mentors/applications", methods=["GET"])
@api_mentor_required
def api_mentor_applications():
    """List leave applications assigned exclusively to the authenticated mentor."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    status_filter = (request.args.get("status") or "").strip() or None
    search_query = (request.args.get("q") or "").strip() or None

    apps = get_mentor_applications(mentor, status_filter=status_filter, search_query=search_query)
    return jsonify(
        {
            "mentor_id": mentor.mentor_id,
            "applications": [a.to_dict() for a in apps],
        }
    ), 200


@api_bp.route("/mentors/applications/<int:application_id>", methods=["GET"])
@api_mentor_required
def api_mentor_application_detail(application_id):
    """Fetch full application details strictly if owned by the authenticated mentor."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, application_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: application belongs to another mentor."}), 403
    return jsonify({"application": application.to_dict()}), 200


@api_bp.route("/mentors/applications/<int:application_id>/status", methods=["PATCH"])
@api_mentor_required
def api_mentor_update_status(application_id):
    """Approve, reject, mark Under Review, or request resubmission for an assigned application."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, application_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: only the assigned mentor can review this application."}), 403

    payload = _extract_payload()
    new_status = (payload.get("status") or payload.get("application_status") or "").strip()
    remarks = (
        payload.get("remarks")
        if payload.get("remarks") is not None
        else (payload.get("mentor_remarks") or "")
    )

    ok, msg, code = update_application_status_by_mentor(
        mentor=mentor,
        application=application,
        new_status=new_status,
        remarks=remarks,
    )
    if not ok:
        db.session.rollback()
        return jsonify({"error": msg}), code

    db.session.commit()
    return jsonify({"message": msg, "application": application.to_dict()}), 200


@api_bp.route("/mentors/applications/<int:application_id>/send-to-hod", methods=["POST"])
@api_mentor_required
def api_mentor_send_to_hod(application_id):
    """Forward a mentor-approved application and mentor-signed PDF to the matching Department HOD."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, application_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: only the assigned mentor can forward this application."}), 403

    ok, msg, code = forward_application_to_hod(mentor, application)
    if not ok:
        db.session.rollback()
        return jsonify({"error": msg}), code

    db.session.commit()
    return jsonify({"message": msg, "application": application.to_dict()}), 200


@api_bp.route("/mentors/documents/<int:doc_id>", methods=["GET"])
@api_mentor_required
def api_mentor_download_document(doc_id):
    """Allow only the assigned mentor to preview/download a student's supporting document."""
    mentor = g.current_mentor
    document = db.session.get(LeaveDocument, doc_id)
    if not document:
        return jsonify({"error": "Document not found."}), 404
    if not document.application or document.application.mentor_id != mentor.mentor_id:
        return jsonify({"error": "Forbidden: document does not belong to your assigned student."}), 403

    file_path = resolve_shared_document_path(document)
    if not file_path:
        return jsonify({"error": "Stored file missing."}), 404

    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=document.mime_type,
        as_attachment=download,
        download_name=document.original_filename,
    )


@api_bp.route("/mentors/notifications", methods=["GET"])
@api_mentor_required
def api_mentor_notifications():
    """Sync and return the authenticated mentor's notifications and unread count."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    items = (
        MentorNotification.query.filter_by(mentor_id=mentor.mentor_id)
        .order_by(MentorNotification.created_at.desc())
        .all()
    )
    unread_count = sum(1 for item in items if not item.is_read)
    return jsonify(
        {
            "unread_count": unread_count,
            "notifications": [n.to_dict() for n in items],
        }
    ), 200


@api_bp.route("/mentors/notifications/<int:notification_id>/read", methods=["PATCH"])
@api_mentor_required
def api_mentor_mark_notification_read(notification_id):
    """Mark an owned mentor notification as read."""
    mentor = g.current_mentor
    notif = db.session.get(MentorNotification, notification_id)
    if not notif:
        return jsonify({"error": "Notification not found."}), 404
    if notif.mentor_id != mentor.mentor_id:
        return jsonify({"error": "Forbidden: notification belongs to another mentor."}), 403

    notif.is_read = True
    db.session.commit()
    return jsonify({"message": "Notification marked as read.", "notification": notif.to_dict()}), 200


@api_bp.route("/mentors/statistics", methods=["GET"])
@api_mentor_required
def api_mentor_statistics():
    """Return real-time mentor dashboard statistics and monthly charts data."""
    mentor = g.current_mentor
    stats = get_mentor_dashboard_stats(mentor)
    return jsonify(
        {
            "mentor_id": mentor.mentor_id,
            "total_students": stats["total_students"],
            "total_applications": stats["total_applications"],
            "pending": stats["pending"],
            "under_review": stats["under_review"],
            "pending_actionable": stats["pending_actionable"],
            "approved": stats["approved"],
            "rejected": stats["rejected"],
            "resubmission": stats["resubmission"],
            "cancelled": stats["cancelled"],
            "chart_data": stats["chart_data"],
        }
    ), 200

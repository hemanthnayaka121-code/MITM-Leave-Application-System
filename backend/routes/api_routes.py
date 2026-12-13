"""REST API endpoints for Student Registration, Mentor ID Verification, Routing & Mentor Integration."""

from flask import Blueprint, current_app, g, jsonify, request, send_file
from flask_wtf.csrf import generate_csrf

from backend.models import EventCertificate, HOD, LeaveApplication, LeaveDocument, Mentor, Notification, Student, db
from backend.services.auth_service import (
    api_student_required,
    create_or_activate_student_account,
    hash_password,
    login_student_session,
    logout_student_session,
    lookup_mentee_by_usn,
    reassign_student_mentor,
    validate_registration_data,
    verify_mentor_id,
    verify_password,
)
from backend.services.certificate_service import validate_and_save_event_certificates
from backend.services.document_service import (
    resolve_private_upload_path,
    save_leave_documents,
)
from backend.services.leave_service import validate_and_create_leave_application
from backend.services.mentor_service import (
    api_mentor_required,
    authenticate_mentor,
    get_mentor_application_by_id,
    get_mentor_applications,
    login_mentor_session,
    update_application_status_by_mentor,
)
from backend.services.notification_service import create_notification

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _extract_payload():
    """Read JSON body when Content-Type is JSON, else fall back to form data."""
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


@api_bp.route("/csrf-token", methods=["GET"])
def get_csrf_token():
    """Return an active CSRF token for session-bound API clients."""
    return jsonify({"csrf_token": generate_csrf()}), 200


@api_bp.route("/mentors/verify/<string:mentor_id>", methods=["GET"])
def verify_mentor(mentor_id):
    """Verify whether a Mentor ID exists and is active, returning safe mentor details."""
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
                "status": mentor.status,
            },
        }
    ), 200


@api_bp.route("/students/lookup-usn/<string:usn>", methods=["GET"])
def api_lookup_student_by_usn(usn):
    """Look up a mentor-created student record by USN and automatically return assigned mentor info."""
    student, err_msg, code = lookup_mentee_by_usn(usn)
    if err_msg:
        return jsonify(
            {
                "found": student is not None,
                "already_registered": bool(student and student.email_verified),
                "error": err_msg,
            }
        ), code

    return jsonify(
        {
            "found": True,
            "already_registered": False,
            "student": {
                "usn": student.usn,
                "full_name": student.full_name,
                "department": student.department,
                "semester": student.semester,
                "mentor_id": student.mentor_id,
                "mentor_name": student.mentor.mentor_name if student.mentor else "",
            },
        }
    ), 200


@api_bp.route("/students/register", methods=["POST"])
def api_register_student():
    """Register a student via API after verifying an active Mentor ID."""
    payload = _extract_payload()
    errors, cleaned = validate_registration_data(payload)
    if errors:
        return jsonify({"error": errors[0], "errors": errors}), 400

    student = create_or_activate_student_account(cleaned)
    db.session.flush()

    mentor_obj = cleaned["mentor"]
    create_notification(
        student=student,
        title="Welcome to the Smart Student Leave Portal",
        message=(
            f"Your student account ({student.usn}) has been registered and linked to "
            f"Mentor {mentor_obj.mentor_name} ({mentor_obj.mentor_id})."
        ),
        notification_type="info",
        send_email=True,
    )
    db.session.commit()

    return jsonify(
        {
            "message": "Student registered successfully.",
            "student": student.to_dict(),
        }
    ), 201


@api_bp.route("/students/login", methods=["POST"])
def api_student_login():
    """Authenticate a student session via JSON/form API."""
    payload = _extract_payload()
    identifier = (payload.get("identifier") or payload.get("usn") or payload.get("email") or "").strip()
    password = payload.get("password") or ""

    student = Student.query.filter(
        (Student.usn == identifier.upper()) | (Student.college_email == identifier.lower())
    ).first()
    if not student or not student.is_active or not verify_password(student.password_hash, password):
        return jsonify({"error": "Invalid student credentials."}), 401

    login_student_session(student)
    return jsonify({"message": "Student signed in.", "student": student.to_dict()}), 200


@api_bp.route("/students/profile", methods=["GET"])
@api_student_required
def api_student_profile():
    """Return the authenticated student's profile and assigned mentor metadata."""
    return jsonify({"student": g.current_student.to_dict()}), 200


@api_bp.route("/dashboard/status", methods=["GET"])
@api_student_required
def api_dashboard_status():
    """Return real-time mentor, HOD, leave application, and Step 2 certificate status for the student dashboard."""
    student = g.current_student
    mentor_info = {
        "mentor_id": student.mentor_id,
        "mentor_name": student.mentor.mentor_name if student.mentor else "",
        "department": student.mentor.department if student.mentor else "",
        "connection_status": "Connected" if student.mentor and student.mentor.status == "active" else "Inactive",
    }

    department_hod = HOD.query.filter_by(department=student.department, status="active").first()
    applications = (
        LeaveApplication.query.filter_by(student_id=student.id)
        .order_by(LeaveApplication.created_at.desc())
        .all()
    )
    certificates = (
        EventCertificate.query.filter_by(student_id=student.id)
        .order_by(EventCertificate.uploaded_at.desc())
        .all()
    )
    unread_notifications_count = Notification.query.filter_by(
        student_id=student.id,
        is_read=False,
    ).count()

    app_payload = []
    for app in applications:
        updated_dt = app.hod_reviewed_at or app.reviewed_at or app.updated_at or app.created_at
        app_payload.append(
            {
                "id": app.id,
                "application_code": app.application_code,
                "leave_type": app.leave_type,
                "status": app.status,
                "mentor_approval_status": app.mentor_approval_status,
                "hod_approval_status": app.hod_approval_status,
                "forwarded_to_hod": app.is_forwarded_to_hod,
                "workflow_status_label": app.workflow_status_label,
                "detailed_status_badge": app.detailed_status_badge,
                "step2_unlocked": app.is_step2_unlocked,
                "documents_count": len(app.documents),
                "certificates_count": len(app.certificates),
                "status_updated_at": updated_dt.strftime("%d %b %Y, %I:%M %p") if updated_dt else "Just now",
            }
        )

    unlocked_count = sum(1 for app in applications if app.is_step2_unlocked)
    return jsonify(
        {
            "mentor": mentor_info,
            "hod": department_hod.to_public_dict() if department_hod else None,
            "unread_notifications_count": unread_notifications_count,
            "unlocked_count": unlocked_count,
            "applications": app_payload,
            "certificates": [c.to_dict() for c in certificates],
        }
    ), 200


@api_bp.route("/students/<int:student_id>/reassign-mentor", methods=["POST"])
@api_mentor_required
def api_reassign_student_mentor(student_id):
    """Authorized mentor reassignment endpoint (only current assigned active mentor can transfer)."""
    current_mentor = g.current_mentor
    student = db.session.get(Student, student_id)
    if not student:
        return jsonify({"error": "Student not found."}), 404
    if student.mentor_id != current_mentor.mentor_id:
        return jsonify({"error": "Forbidden: only the student's current assigned mentor can authorize reassignment."}), 403

    payload = _extract_payload()
    new_mentor_id = payload.get("new_mentor_id") or payload.get("mentor_id") or ""
    reason = payload.get("reason") or ""

    ok, msg, code = reassign_student_mentor(
        student=student,
        new_mentor_id=new_mentor_id,
        authorized_by=f"{current_mentor.mentor_name} ({current_mentor.mentor_id})",
        reason=reason,
    )
    if not ok:
        db.session.rollback()
        return jsonify({"error": msg}), code

    create_notification(
        student=student,
        title="Assigned Mentor Updated",
        message=f"Your assigned mentor has been updated to {student.mentor_id}. Reason: {reason.strip()}",
        notification_type="security",
        send_email=True,
    )
    db.session.commit()
    return jsonify({"message": msg, "student": student.to_dict()}), 200


@api_bp.route("/leave/apply", methods=["POST"])
@api_student_required
def api_apply_leave():
    """Submit a leave application; automatically assigns the student's DB mentor_id."""
    student = g.current_student
    payload = _extract_payload()

    # Explicitly strip any client-provided mentor_id so students cannot override routing
    payload.pop("mentor_id", None)

    application, errors = validate_and_create_leave_application(student, payload)
    if errors:
        db.session.rollback()
        return jsonify({"error": errors[0], "errors": errors}), 400

    uploaded_files = request.files.getlist("documents")
    if uploaded_files:
        categories = request.form.getlist("document_categories")
        _, doc_errors = save_leave_documents(uploaded_files, categories, application, student)
        if doc_errors:
            db.session.rollback()
            return jsonify({"error": doc_errors[0], "errors": doc_errors}), 400

    db.session.commit()
    return jsonify(
        {
            "message": f"Leave application {application.application_code} submitted and routed to Mentor {application.mentor_id}.",
            "application": application.to_dict(include_history=True, include_documents=True),
        }
    ), 201


@api_bp.route("/leave/my-applications", methods=["GET"])
@api_student_required
def api_my_applications():
    """Return all leave applications belonging to the authenticated student."""
    student = g.current_student
    apps = (
        LeaveApplication.query.filter_by(student_id=student.id)
        .order_by(LeaveApplication.submitted_at.desc())
        .all()
    )
    return jsonify(
        {
            "applications": [
                a.to_dict(include_history=True, include_documents=True) for a in apps
            ]
        }
    ), 200


@api_bp.route("/leave/applications/<int:app_id>/certificates", methods=["GET", "POST"])
@api_student_required
def api_step2_certificates(app_id):
    """List or upload Step 2 event certificates (strictly locked until both Mentor & HOD approve)."""
    student = g.current_student
    application = db.session.get(LeaveApplication, app_id)
    if not application:
        return jsonify({"error": "Application not found."}), 404
    if application.student_id != student.id:
        return jsonify({"error": "Forbidden: application belongs to another student."}), 403

    if request.method == "GET":
        return jsonify(
            {
                "application_id": application.id,
                "application_code": application.application_code,
                "step2_unlocked": application.is_step2_unlocked,
                "mentor_approval_status": application.mentor_approval_status,
                "hod_approval_status": application.hod_approval_status,
                "certificates": [c.to_dict() for c in application.certificates],
            }
        ), 200

    uploaded_files = request.files.getlist("certificates") or request.files.getlist("certificate")
    certs, errors, status_code = validate_and_save_event_certificates(
        application=application,
        student=student,
        form_data=_extract_payload(),
        files=uploaded_files,
    )
    if errors:
        db.session.rollback()
        return jsonify({"error": errors[0], "errors": errors}), status_code

    db.session.commit()
    return jsonify(
        {
            "message": f"Uploaded {len(certs)} Step 2 certificate(s) successfully.",
            "certificates": [c.to_dict() for c in certs],
        }
    ), 201


@api_bp.route("/certificates/<int:cert_id>", methods=["GET"])
@api_student_required
def api_download_certificate(cert_id):
    """Allow only the owning student to preview/download a Step 2 certificate."""
    student = g.current_student
    cert = db.session.get(EventCertificate, cert_id)
    if not cert:
        return jsonify({"error": "Certificate not found."}), 404
    if cert.student_id != student.id:
        return jsonify({"error": "Forbidden: certificate belongs to another student."}), 403

    file_path = resolve_private_upload_path(cert.storage_rel_path)
    if not file_path:
        return jsonify({"error": "Stored certificate file missing."}), 404

    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=cert.mime_type,
        as_attachment=download,
        download_name=cert.original_filename,
    )


# ---------------- Mentor Integration API Endpoints ---------------- #


@api_bp.route("/mentor/login", methods=["POST"])
def api_mentor_login():
    """Authenticate an active mentor into a server-side mentor session."""
    payload = _extract_payload()
    identifier = (payload.get("mentor_id") or payload.get("identifier") or payload.get("email") or "").strip()
    password = payload.get("password") or ""

    mentor = authenticate_mentor(identifier, password)
    if not mentor:
        return jsonify({"error": "Invalid or inactive mentor credentials."}), 401

    login_mentor_session(mentor)
    return jsonify({"message": "Mentor signed in.", "mentor": mentor.to_public_dict()}), 200


@api_bp.route("/logout", methods=["POST"])
def api_logout():
    """Sign out of the current student or mentor session."""
    logout_student_session()
    return jsonify({"message": "Signed out successfully."}), 200


@api_bp.route("/mentor/applications", methods=["GET"])
@api_mentor_required
def api_mentor_applications():
    """List leave applications assigned solely to the logged-in mentor."""
    mentor = g.current_mentor
    status_filter = (request.args.get("status") or "").strip() or None
    apps = get_mentor_applications(mentor, status_filter=status_filter)
    return jsonify(
        {
            "mentor_id": mentor.mentor_id,
            "applications": [
                a.to_dict(include_student=True, include_documents=True, include_history=True)
                for a in apps
            ],
        }
    ), 200


@api_bp.route("/mentor/applications/<int:application_id>", methods=["GET"])
@api_mentor_required
def api_mentor_application_detail(application_id):
    """Return full application details if assigned to the authenticated mentor."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, application_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: application belongs to another mentor."}), 403

    data = application.to_dict(include_student=True, include_documents=True, include_history=True)
    for doc in data.get("documents", []):
        doc["download_url"] = f"/api/mentor/documents/{doc['id']}"
    return jsonify({"application": data}), 200


@api_bp.route("/mentor/applications/<int:application_id>/status", methods=["PATCH"])
@api_mentor_required
def api_mentor_update_status(application_id):
    """Approve, reject (with mandatory remarks), mark Under Review, or request resubmission."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, application_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: only the assigned mentor can review this application."}), 403

    payload = _extract_payload()
    new_status = (payload.get("status") or "").strip()
    remarks = payload.get("remarks") if payload.get("remarks") is not None else (payload.get("mentor_remarks") or "")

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
    return jsonify(
        {
            "message": msg,
            "application": application.to_dict(
                include_student=True, include_documents=True, include_history=True
            ),
        }
    ), 200


@api_bp.route("/mentor/documents/<int:doc_id>", methods=["GET"])
@api_mentor_required
def api_mentor_download_document(doc_id):
    """Allow only the assigned mentor to preview/download a student's supporting document."""
    mentor = g.current_mentor
    document = db.session.get(LeaveDocument, doc_id)
    if not document:
        return jsonify({"error": "Document not found."}), 404

    if not document.application or document.application.mentor_id != mentor.mentor_id:
        return jsonify({"error": "Forbidden: document does not belong to your assigned student."}), 403

    file_path = resolve_private_upload_path(document.storage_rel_path)
    if not file_path:
        return jsonify({"error": "Stored file missing."}), 404

    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=document.mime_type,
        as_attachment=download,
        download_name=document.original_filename,
    )

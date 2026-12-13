"""REST API endpoints for the Attendance Coordinator Portal."""

from flask import Blueprint, current_app, g, jsonify, request, send_file
from flask_wtf.csrf import generate_csrf
from sqlalchemy.exc import IntegrityError

from backend.middleware.auth_middleware import (
    api_coordinator_required,
    login_rate_limiter,
    make_rate_limit_key,
)
from backend.models import AttendanceCoordinator, EventCertificate, LeaveDocument, db
from backend.services.coordinator_auth_service import (
    authenticate_coordinator,
    login_coordinator_session,
    logout_coordinator_session,
    reassign_department_coordinator,
    record_coordinator_audit,
    register_and_activate_coordinator,
    validate_coordinator_registration,
)
from backend.services.coordinator_directory_service import (
    get_department_dashboard_summary,
    get_department_mentors,
    get_department_students,
)
from backend.services.coordinator_verification_service import (
    generate_coordinator_signed_pdf,
    get_application_hod_record,
    get_coordinator_application_by_id,
    get_department_certificate_applications,
    render_signature_png_bytes,
    resolve_shared_certificate_path,
    resolve_shared_document_path,
    resolve_shared_signed_pdf_path,
    verify_or_reject_step2_submission,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _extract_payload():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


@api_bp.route("/csrf-token", methods=["GET"])
def get_csrf_token():
    return jsonify({"csrf_token": generate_csrf()}), 200


@api_bp.route("/coordinator/register", methods=["POST"])
def api_coordinator_register():
    """Register an active Attendance Coordinator (one active per department by default, supports reassignment)."""
    payload = _extract_payload()
    signature_file = (
        request.files.get("signature_file")
        or request.files.get("signature_pdf")
        or request.files.get("signature")
    )
    errors, cleaned = validate_coordinator_registration(payload, signature_file=signature_file)
    if errors:
        status_code = 409 if any("already has an active Attendance Coordinator" in e for e in errors) else 400
        return jsonify({"error": errors[0], "errors": errors}), status_code

    try:
        coordinator, err_msg, code = register_and_activate_coordinator(
            cleaned, signature_file=signature_file
        )
        if not coordinator:
            db.session.rollback()
            return jsonify({"error": err_msg}), code
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "Email or Coordinator ID is already registered."}), 409

    return jsonify(
        {
            "message": f"Attendance Coordinator registered with Coordinator ID {coordinator.coordinator_id}.",
            "coordinator": coordinator.to_public_dict(),
        }
    ), 201


@api_bp.route("/coordinator/login", methods=["POST"])
def api_coordinator_login():
    payload = _extract_payload()
    identifier = (
        payload.get("coordinator_id")
        or payload.get("identifier")
        or payload.get("email")
        or ""
    ).strip()
    password = payload.get("password") or ""

    max_attempts = current_app.config.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 5)
    window_sec = current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 300)
    rl_key = make_rate_limit_key("api_coord_login", identifier)
    limited, retry_after = login_rate_limiter.is_limited(rl_key, max_attempts, window_sec)
    if limited:
        return jsonify({"error": f"Too many failed login attempts. Try again in {retry_after} seconds."}), 429

    coordinator, err_msg = authenticate_coordinator(identifier, password)
    if not coordinator:
        login_rate_limiter.record_failure(rl_key, window_sec)
        record_coordinator_audit(
            actor_id=identifier or "anonymous",
            actor_role="public",
            action="API_COORDINATOR_LOGIN_FAILED",
            details=err_msg,
        )
        db.session.commit()
        return jsonify({"error": err_msg}), 401

    login_rate_limiter.reset(rl_key)
    login_coordinator_session(coordinator)
    record_coordinator_audit(
        actor_id=coordinator.coordinator_id,
        actor_role="attendance_coordinator",
        action="API_COORDINATOR_LOGIN_SUCCESS",
        target_type="attendance_coordinator",
        target_id=coordinator.coordinator_id,
    )
    db.session.commit()

    return jsonify({"message": "Attendance Coordinator signed in.", "coordinator": coordinator.to_public_dict()}), 200


@api_bp.route("/coordinator/logout", methods=["POST"])
def api_coordinator_logout():
    logout_coordinator_session()
    return jsonify({"message": "Signed out successfully."}), 200


@api_bp.route("/coordinator/profile", methods=["GET"])
@api_coordinator_required
def api_coordinator_profile():
    return jsonify({"coordinator": g.current_coordinator.to_public_dict()}), 200


@api_bp.route("/coordinator/reassign", methods=["POST"])
@api_coordinator_required
def api_coordinator_reassign():
    """Allow an active department coordinator to reassign the department coordinator role cleanly."""
    coordinator = g.current_coordinator
    signature_file = (
        request.files.get("signature_file")
        or request.files.get("signature_pdf")
        or request.files.get("signature")
    )
    new_coord, err_msg, code = reassign_department_coordinator(
        coordinator, _extract_payload(), signature_file=signature_file
    )
    if not new_coord:
        db.session.rollback()
        return jsonify({"error": err_msg}), code

    db.session.commit()
    logout_coordinator_session()
    return jsonify(
        {
            "message": f"Department '{new_coord.department}' reassigned to {new_coord.coordinator_id}.",
            "new_coordinator": new_coord.to_public_dict(),
            "previous_coordinator_id": coordinator.coordinator_id,
        }
    ), 200


@api_bp.route("/coordinator/dashboard", methods=["GET"])
@api_coordinator_required
def api_coordinator_dashboard():
    coordinator = g.current_coordinator
    summary = get_department_dashboard_summary(coordinator)
    return jsonify(
        {
            "coordinator": coordinator.to_public_dict(),
            "department_hod": (
                {
                    "hod_id": summary["department_hod"].hod_id,
                    "full_name": summary["department_hod"].full_name,
                }
                if summary["department_hod"]
                else None
            ),
            "metrics": {
                "total_mentors": summary["total_mentors"],
                "active_mentors": summary["active_mentors"],
                "total_students": summary["total_students"],
                "total_applications": summary["total_applications"],
                "approved_leaves": summary["approved_leaves"],
                "rejected_leaves": summary["rejected_leaves"],
                "pending_certificates_count": summary["pending_certificates_count"],
                "supporting_docs_count": summary["supporting_docs_count"],
            },
        }
    ), 200


@api_bp.route("/coordinator/mentors", methods=["GET"])
@api_coordinator_required
def api_coordinator_mentors():
    coordinator = g.current_coordinator
    q = (request.args.get("q") or "").strip()
    mentors = get_department_mentors(coordinator, search_query=q)
    return jsonify(
        {
            "department": coordinator.department,
            "total": len(mentors),
            "mentors": [m.to_directory_dict() for m in mentors],
        }
    ), 200


@api_bp.route("/coordinator/students", methods=["GET"])
@api_coordinator_required
def api_coordinator_students():
    coordinator = g.current_coordinator
    q = (request.args.get("q") or "").strip()
    semester = (request.args.get("semester") or "").strip()
    students = get_department_students(coordinator, search_query=q, semester=semester)
    return jsonify(
        {
            "department": coordinator.department,
            "total": len(students),
            "students": [s.to_directory_dict() for s in students],
        }
    ), 200


@api_bp.route("/coordinator/history", methods=["GET"])
@api_coordinator_required
def api_coordinator_history():
    coordinator = g.current_coordinator
    rows = (
        AttendanceCoordinator.query.filter_by(department=coordinator.department)
        .order_by(AttendanceCoordinator.created_at.desc())
        .all()
    )
    return jsonify(
        {
            "department": coordinator.department,
            "coordinators": [r.to_public_dict() for r in rows],
        }
    ), 200


@api_bp.route("/coordinator/certificates/pending", methods=["GET"])
@api_coordinator_required
def api_coordinator_pending_certificates():
    coordinator = g.current_coordinator
    apps = get_department_certificate_applications(coordinator, scope="pending")
    return jsonify(
        {
            "department": coordinator.department,
            "applications": [
                {
                    "id": a.id,
                    "application_code": a.application_code,
                    "student_name": a.student.full_name,
                    "usn": a.student.usn,
                    "coordinator_status": a.coordinator_status or "Pending",
                    "certificates_count": len(a.certificates),
                }
                for a in apps
            ],
        }
    ), 200


@api_bp.route("/coordinator/applications/<int:app_id>/verify", methods=["POST", "PATCH"])
@api_coordinator_required
def api_coordinator_verify_step2(app_id):
    """Verify or reject a student's Step 2 certificate submission and generate 3-signature PDF."""
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: application belongs to another department or Step 2 is locked."}), 403

    payload = _extract_payload()
    action = (payload.get("action") or "verify").strip().lower()
    remarks = payload.get("remarks") or ""
    ok, msg, code = verify_or_reject_step2_submission(coordinator, application, action, remarks=remarks)
    if not ok:
        db.session.rollback()
        return jsonify({"error": msg}), code

    db.session.commit()
    return jsonify(
        {
            "message": msg,
            "application_id": application.id,
            "application_code": application.application_code,
            "coordinator_status": application.coordinator_status,
            "has_coordinator_signature": bool(application.coordinator_signature_path),
            "signed_pdf_url": f"/api/coordinator/applications/{application.id}/signed.pdf",
        }
    ), 200


@api_bp.route("/coordinator/applications/<int:app_id>/signed.pdf", methods=["GET"])
@api_coordinator_required
def api_coordinator_signed_pdf(app_id):
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden access."}), 403
    if application.coordinator_status != "Verified":
        return jsonify({"error": "Coordinator signed PDF is only available after verification."}), 403

    download = request.args.get("download") == "1"
    stored = resolve_shared_signed_pdf_path(application.coordinator_signed_pdf_path)
    filename = f"{application.application_code}_{application.student.usn}_Coordinator_Signed.pdf"
    if stored:
        return send_file(stored, mimetype="application/pdf", as_attachment=download, download_name=filename)
    pdf_buf = generate_coordinator_signed_pdf(coordinator, application)
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=download, download_name=filename)


@api_bp.route("/coordinator/certificates/<int:cert_id>", methods=["GET"])
@api_coordinator_required
def api_coordinator_certificate_file(cert_id):
    coordinator = g.current_coordinator
    cert = db.session.get(EventCertificate, cert_id)
    if not cert or not cert.application:
        return jsonify({"error": "Certificate not found."}), 404
    if not cert.application.student or cert.application.student.department != coordinator.department:
        return jsonify({"error": "Forbidden: certificate belongs to another department."}), 403
    file_path = resolve_shared_certificate_path(cert)
    if not file_path:
        return jsonify({"error": "Stored certificate file missing."}), 404
    download = request.args.get("download") == "1"
    return send_file(file_path, mimetype=cert.mime_type, as_attachment=download, download_name=cert.original_filename)


@api_bp.route("/coordinator/applications/<int:app_id>", methods=["GET"])
@api_coordinator_required
def api_coordinator_application_detail(app_id):
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden access."}), 403

    hod_rec = get_application_hod_record(application)
    has_mentor_sig = bool(application.status == "Approved" and application.mentor_signature_path)
    has_hod_sig = bool(application.hod_status == "Approved" and application.hod_signature_path)
    has_coord_sig = bool(application.coordinator_status == "Verified" and application.coordinator_signature_path)
    return jsonify(
        {
            "application": {
                "id": application.id,
                "application_code": application.application_code,
                "student_name": application.student.full_name,
                "usn": application.student.usn,
                "department": application.student.department,
                "semester": application.student.semester,
                "section": application.student.section,
                "leave_type": application.leave_type,
                "leave_duration": application.leave_duration,
                "start_date": application.start_date.isoformat(),
                "end_date": application.end_date.isoformat(),
                "formatted_days": application.formatted_days,
                "reason_text": application.reason_text,
                "letter_recipient": application.letter_recipient,
                "letter_subject": application.letter_subject,
                "letter_body": application.letter_body,
                "status": application.status,
                "mentor_id": application.mentor_id,
                "mentor_name": application.mentor.mentor_name if application.mentor else application.mentor_id,
                "mentor_remarks": application.mentor_remarks,
                "reviewed_at": application.reviewed_at.isoformat() if application.reviewed_at else None,
                "has_mentor_signature": has_mentor_sig,
                "mentor_signature_url": (
                    f"/api/coordinator/applications/{application.id}/mentor-signature" if has_mentor_sig else None
                ),
                "hod_status": application.hod_status,
                "hod_id": application.hod_id,
                "hod_name": hod_rec.full_name if hod_rec else application.hod_id,
                "hod_remarks": application.hod_remarks,
                "hod_reviewed_at": application.hod_reviewed_at.isoformat() if application.hod_reviewed_at else None,
                "has_hod_signature": has_hod_sig,
                "hod_signature_url": (
                    f"/api/coordinator/applications/{application.id}/hod-signature" if has_hod_sig else None
                ),
                "coordinator_status": application.coordinator_status or "Pending",
                "coordinator_id": application.coordinator_id,
                "coordinator_remarks": application.coordinator_remarks,
                "coordinator_reviewed_at": (
                    application.coordinator_reviewed_at.isoformat() if application.coordinator_reviewed_at else None
                ),
                "has_coordinator_signature": has_coord_sig,
                "coordinator_signature_url": (
                    f"/api/coordinator/applications/{application.id}/coordinator-signature" if has_coord_sig else None
                ),
                "letter_pdf_url": f"/api/coordinator/applications/{application.id}/letter.pdf",
                "signed_pdf_url": (
                    f"/api/coordinator/applications/{application.id}/signed.pdf" if has_coord_sig else None
                ),
                "documents": [
                    {
                        "id": doc.id,
                        "original_filename": doc.original_filename,
                        "document_category": doc.document_category,
                        "mime_type": doc.mime_type,
                        "file_size": doc.file_size,
                        "url": f"/api/coordinator/documents/{doc.id}",
                    }
                    for doc in application.documents
                ],
                "certificates": [
                    {
                        "id": cert.id,
                        "event_name": cert.event_name,
                        "event_date": cert.event_date.isoformat(),
                        "certificate_category": cert.certificate_category,
                        "verification_status": cert.verification_status,
                        "original_filename": cert.original_filename,
                        "url": f"/api/coordinator/certificates/{cert.id}",
                    }
                    for cert in application.certificates
                ],
            }
        }
    ), 200


@api_bp.route("/coordinator/applications/<int:app_id>/letter.pdf", methods=["GET"])
@api_coordinator_required
def api_coordinator_letter_pdf(app_id):
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden access."}), 403

    download = request.args.get("download") == "1"
    if application.coordinator_status == "Verified":
        stored = resolve_shared_signed_pdf_path(application.coordinator_signed_pdf_path)
        if stored:
            filename = f"{application.application_code}_{application.student.usn}_Signed_Application.pdf"
            return send_file(stored, mimetype="application/pdf", as_attachment=download, download_name=filename)
    filename = f"{application.application_code}_{application.student.usn}_Leave_Application.pdf"
    pdf_buf = generate_coordinator_signed_pdf(coordinator, application)
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=download, download_name=filename)


def _api_send_application_role_signature(coordinator: AttendanceCoordinator, app_id: int, role: str):
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden access."}), 403

    if role == "mentor" and application.status == "Approved":
        rel_path = application.mentor_signature_path
    elif role == "hod" and application.hod_status == "Approved":
        rel_path = application.hod_signature_path
    elif role == "coordinator" and application.coordinator_status == "Verified":
        rel_path = application.coordinator_signature_path
    else:
        rel_path = None

    img_buf = render_signature_png_bytes(rel_path)
    if not img_buf:
        return jsonify({"error": f"{role.capitalize()} signature is not available."}), 404
    return send_file(img_buf, mimetype="image/png")


@api_bp.route("/coordinator/applications/<int:app_id>/mentor-signature", methods=["GET"])
@api_coordinator_required
def api_coordinator_mentor_signature(app_id):
    return _api_send_application_role_signature(g.current_coordinator, app_id, "mentor")


@api_bp.route("/coordinator/applications/<int:app_id>/hod-signature", methods=["GET"])
@api_coordinator_required
def api_coordinator_hod_signature(app_id):
    return _api_send_application_role_signature(g.current_coordinator, app_id, "hod")


@api_bp.route("/coordinator/applications/<int:app_id>/coordinator-signature", methods=["GET"])
@api_coordinator_required
def api_coordinator_coordinator_signature(app_id):
    return _api_send_application_role_signature(g.current_coordinator, app_id, "coordinator")


@api_bp.route("/coordinator/documents/<int:doc_id>", methods=["GET"])
@api_coordinator_required
def api_coordinator_document_file(doc_id):
    coordinator = g.current_coordinator
    doc = db.session.get(LeaveDocument, doc_id)
    if not doc or not doc.application:
        return jsonify({"error": "Document not found."}), 404
    if (
        not doc.application.student
        or doc.application.student.department != coordinator.department
        or not doc.application.is_step2_unlocked
    ):
        return jsonify({"error": "Forbidden: document belongs to another department or Step 2 is locked."}), 403
    file_path = resolve_shared_document_path(doc)
    if not file_path:
        return jsonify({"error": "Stored document file missing."}), 404
    download = request.args.get("download") == "1"
    return send_file(file_path, mimetype=doc.mime_type, as_attachment=download, download_name=doc.original_filename)

"""REST API endpoints for the HOD Leave Approval Portal."""

from flask import Blueprint, g, jsonify, request, send_file
from flask_wtf.csrf import generate_csrf
from sqlalchemy.exc import IntegrityError

from backend.middleware.auth_middleware import api_hod_required
from backend.models import HodNotification, LeaveDocument, db
from backend.services.hod_auth_service import (
    authenticate_hod,
    login_hod_session,
    logout_hod_session,
    register_and_activate_hod,
    validate_hod_registration,
)
from backend.services.hod_mentor_service import get_department_mentors
from backend.services.hod_review_service import (
    apply_hod_decision,
    generate_hod_leave_letter_pdf,
    get_hod_application_by_id,
    get_hod_applications,
    get_hod_dashboard_stats,
    resolve_shared_document_path,
    resolve_shared_signed_pdf_path,
)
from backend.services.signature_service import (
    render_signature_pdf_to_png_bytes,
    resolve_hod_signature_path,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _extract_payload():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


@api_bp.route("/csrf-token", methods=["GET"])
def get_csrf_token():
    return jsonify({"csrf_token": generate_csrf()}), 200


@api_bp.route("/hod/register", methods=["POST"])
def api_hod_register():
    """Register a department HOD with mandatory one-time signature PDF and immediate activation."""
    payload = _extract_payload()
    signature_file = (
        request.files.get("signature_file")
        or request.files.get("signature_pdf")
        or request.files.get("signature")
    )
    errors, cleaned = validate_hod_registration(payload, signature_file=signature_file)
    if errors:
        return jsonify({"error": errors[0], "errors": errors}), 400

    try:
        hod, err = register_and_activate_hod(cleaned, signature_file=signature_file)
        if err:
            db.session.rollback()
            return jsonify({"error": err}), 409
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "Department, Employee ID, or Email already registered."}), 409

    return jsonify(
        {
            "message": f"HOD registered and signature locked with HOD ID {hod.hod_id}.",
            "hod": hod.to_public_dict(),
        }
    ), 201


@api_bp.route("/hod/login", methods=["POST"])
def api_hod_login():
    payload = _extract_payload()
    identifier = (
        payload.get("hod_id")
        or payload.get("identifier")
        or payload.get("employee_id")
        or payload.get("email")
        or ""
    ).strip()
    password = payload.get("password") or ""

    hod, err_msg = authenticate_hod(identifier, password)
    if not hod:
        return jsonify({"error": err_msg}), 401

    login_hod_session(hod)
    return jsonify({"message": "HOD signed in.", "hod": hod.to_public_dict()}), 200


@api_bp.route("/hod/logout", methods=["POST"])
def api_hod_logout():
    logout_hod_session()
    return jsonify({"message": "Signed out successfully."}), 200


@api_bp.route("/hod/profile", methods=["GET"])
@api_hod_required
def api_hod_profile():
    return jsonify({"hod": g.current_hod.to_public_dict()}), 200


@api_bp.route("/hod/dashboard", methods=["GET"])
@api_hod_required
def api_hod_dashboard():
    hod = g.current_hod
    stats = get_hod_dashboard_stats(hod)
    return jsonify(
        {
            "hod_id": hod.hod_id,
            "department": hod.department,
            "total": stats["total"],
            "pending": stats["pending"],
            "approved": stats["approved"],
            "rejected": stats["rejected"],
            "recent_applications": [a.to_dict() for a in stats["recent_applications"]],
        }
    ), 200


@api_bp.route("/hod/applications", methods=["GET"])
@api_hod_required
def api_hod_applications():
    hod = g.current_hod
    status_filter = (request.args.get("status") or "").strip() or None
    search_query = (request.args.get("q") or "").strip() or None
    apps = get_hod_applications(hod, status_filter=status_filter, search_query=search_query)
    return jsonify(
        {
            "hod_id": hod.hod_id,
            "department": hod.department,
            "applications": [a.to_dict() for a in apps],
        }
    ), 200


@api_bp.route("/hod/applications/<int:app_id>", methods=["GET"])
@api_hod_required
def api_hod_application_detail(app_id):
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: application belongs to another department or is not mentor-approved."}), 403
    return jsonify({"application": application.to_dict()}), 200


@api_bp.route("/hod/applications/<int:app_id>/decision", methods=["PATCH", "POST"])
@api_hod_required
def api_hod_decision(app_id):
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: you cannot act on applications outside your department."}), 403

    payload = _extract_payload()
    action = (payload.get("action") or "").strip().lower()
    remarks = payload.get("remarks") or ""
    ok, msg, code = apply_hod_decision(hod, application, action, remarks=remarks)
    if not ok:
        db.session.rollback()
        return jsonify({"error": msg}), code

    db.session.commit()
    return jsonify({"message": msg, "application": application.to_dict()}), 200


@api_bp.route("/hod/documents/<int:doc_id>", methods=["GET"])
@api_hod_required
def api_hod_document(doc_id):
    hod = g.current_hod
    document = db.session.get(LeaveDocument, doc_id)
    if not document or not document.application:
        return jsonify({"error": "Document not found."}), 404

    app_obj = document.application
    if not app_obj.student or app_obj.student.department != hod.department:
        return jsonify({"error": "Forbidden: document belongs to another department."}), 403
    if not app_obj.is_forwarded_to_hod:
        return jsonify({"error": "Forbidden: application has not been forwarded by the Mentor."}), 403
    if app_obj.hod_id and app_obj.hod_id != hod.hod_id:
        return jsonify({"error": "Forbidden: application belongs to another HOD."}), 403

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


@api_bp.route("/hod/applications/<int:app_id>/signature", methods=["GET"])
@api_hod_required
def api_hod_application_signature(app_id):
    """Serve attached HOD signature ONLY after HOD approval for department-owned applications."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: application belongs to another department."}), 403
    if application.hod_status != "Approved" or not application.hod_signature_path:
        return jsonify({"error": "HOD signature is only available after HOD approval."}), 404

    sig_path = resolve_hod_signature_path(application.hod_signature_path)
    if not sig_path:
        return jsonify({"error": "Signature file missing."}), 404

    if request.args.get("preview") == "png":
        png_buf = render_signature_pdf_to_png_bytes(sig_path)
        if png_buf:
            return send_file(png_buf, mimetype="image/png", as_attachment=False)

    return send_file(sig_path, mimetype="application/pdf", as_attachment=False)


@api_bp.route("/hod/applications/<int:app_id>/mentor-signed.pdf", methods=["GET"])
@api_hod_required
def api_hod_mentor_signed_pdf(app_id):
    """Serve the forwarded Mentor-signed PDF for examination by the department HOD."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        return jsonify({"error": "Application not found."}), 404
    if err_code == 403:
        return jsonify({"error": "Forbidden: application belongs to another department or is not forwarded."}), 403

    download = request.args.get("download") == "1"
    stored = resolve_shared_signed_pdf_path(application.mentor_signed_pdf_path)
    if stored:
        return send_file(
            stored,
            mimetype="application/pdf",
            as_attachment=download,
            download_name=f"{application.application_code}_{application.student.usn}_Mentor_Signed_Letter.pdf",
        )
    pdf_buf = generate_hod_leave_letter_pdf(hod, application, include_hod=False)
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=download,
        download_name=f"{application.application_code}_{application.student.usn}_Mentor_Signed_Letter.pdf",
    )


@api_bp.route("/hod/notifications", methods=["GET"])
@api_hod_required
def api_hod_notifications():
    """Return unread and recent notifications for the authenticated department HOD."""
    hod = g.current_hod
    from backend.services.hod_review_service import sync_department_mentor_approved_applications

    sync_department_mentor_approved_applications(hod)
    items = (
        HodNotification.query.filter_by(hod_id=hod.hod_id)
        .order_by(HodNotification.created_at.desc())
        .all()
    )
    return jsonify(
        {
            "unread_count": sum(1 for n in items if not n.is_read),
            "notifications": [
                {
                    "id": n.id,
                    "hod_id": n.hod_id,
                    "application_id": n.application_id,
                    "title": n.title,
                    "message": n.message,
                    "is_read": n.is_read,
                    "created_at": n.created_at.isoformat() if n.created_at else None,
                }
                for n in items
            ],
        }
    ), 200


@api_bp.route("/hod/notifications/<int:notif_id>/read", methods=["PATCH"])
@api_hod_required
def api_hod_mark_notification_read(notif_id):
    """Mark an owned HOD notification as read."""
    hod = g.current_hod
    notif = db.session.get(HodNotification, notif_id)
    if not notif:
        return jsonify({"error": "Notification not found."}), 404
    if notif.hod_id != hod.hod_id:
        return jsonify({"error": "Forbidden: notification belongs to another department HOD."}), 403
    notif.is_read = True
    db.session.commit()
    return jsonify({"message": "Notification marked as read."}), 200


@api_bp.route("/hod/mentors", methods=["GET"])
@api_hod_required
def api_hod_mentors():
    """Return deduplicated mentors registered strictly within the authenticated HOD's department."""
    hod = g.current_hod
    search_query = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()
    data = get_department_mentors(hod, search_query=search_query, status_filter=status_filter)
    return jsonify(
        {
            "hod_id": hod.hod_id,
            "department": hod.department,
            "department_id": data["department"].id if data["department"] else None,
            "total_count": data["total_count"],
            "active_count": data["active_count"],
            "inactive_count": data["inactive_count"],
            "mentors": [m.to_directory_dict() for m in data["mentors"]],
        }
    ), 200

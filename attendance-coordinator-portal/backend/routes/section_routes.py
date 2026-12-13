"""Sidebar navigation sections for Attendance Coordinator Portal (structure & shared DB views)."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for

from backend.middleware.auth_middleware import coordinator_required
from backend.models import AttendanceCoordinator, EventCertificate, LeaveDocument, db
from backend.services.coordinator_auth_service import (
    change_coordinator_password,
    logout_coordinator_session,
    reassign_department_coordinator,
    update_coordinator_profile,
)
from backend.services.coordinator_directory_service import (
    get_department_dashboard_summary,
    get_department_documents_by_status,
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

sections_bp = Blueprint("sections", __name__)


@sections_bp.route("/mentors/")
@coordinator_required
def department_mentors():
    coordinator = g.current_coordinator
    search_query = (request.args.get("q") or "").strip()
    mentors = get_department_mentors(coordinator, search_query=search_query)
    return render_template(
        "sections/mentors.html",
        coordinator=coordinator,
        mentors=mentors,
        search_query=search_query,
    )


@sections_bp.route("/students/")
@coordinator_required
def student_records():
    coordinator = g.current_coordinator
    search_query = (request.args.get("q") or "").strip()
    semester = (request.args.get("semester") or "").strip()
    students = get_department_students(coordinator, search_query=search_query, semester=semester)
    return render_template(
        "sections/students.html",
        coordinator=coordinator,
        students=students,
        search_query=search_query,
        semester=semester,
    )


@sections_bp.route("/certificates/pending")
@coordinator_required
def pending_certificates():
    coordinator = g.current_coordinator
    applications = get_department_certificate_applications(coordinator, scope="pending")
    return render_template(
        "sections/pending_certificates.html",
        coordinator=coordinator,
        applications=applications,
    )


@sections_bp.route("/documents/verified")
@coordinator_required
def verified_documents():
    coordinator = g.current_coordinator
    applications = get_department_certificate_applications(coordinator, scope="verified")
    if not applications:
        applications = get_department_documents_by_status(coordinator, "verified")
    return render_template(
        "sections/verified_documents.html",
        coordinator=coordinator,
        applications=applications,
    )


@sections_bp.route("/documents/rejected")
@coordinator_required
def rejected_documents():
    coordinator = g.current_coordinator
    coord_rejected = get_department_certificate_applications(coordinator, scope="rejected")
    step1_rejected = get_department_documents_by_status(coordinator, "rejected")
    seen_ids = {a.id for a in coord_rejected}
    applications = coord_rejected + [a for a in step1_rejected if a.id not in seen_ids]
    return render_template(
        "sections/rejected_documents.html",
        coordinator=coordinator,
        applications=applications,
    )


@sections_bp.route("/applications/<int:app_id>")
@coordinator_required
def examine_application(app_id):
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)
    return render_template(
        "sections/application_detail.html",
        coordinator=coordinator,
        application=application,
        student=application.student,
        hod_record=get_application_hod_record(application),
    )


@sections_bp.route("/applications/<int:app_id>/verify", methods=["POST"])
@coordinator_required
def verify_application(app_id):
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    action = (request.form.get("action") or "").strip().lower()
    remarks = request.form.get("remarks") or ""
    ok, msg, _code = verify_or_reject_step2_submission(coordinator, application, action, remarks=remarks)
    if ok:
        db.session.commit()
        flash(msg, "success")
    else:
        db.session.rollback()
        flash(msg, "danger")
    return redirect(url_for("sections.examine_application", app_id=application.id))


@sections_bp.route("/certificates/<int:cert_id>")
@coordinator_required
def view_or_download_certificate(cert_id):
    coordinator = g.current_coordinator
    cert = db.session.get(EventCertificate, cert_id)
    if not cert or not cert.application:
        abort(404)
    if not cert.application.student or cert.application.student.department != coordinator.department:
        abort(403)
    file_path = resolve_shared_certificate_path(cert)
    if not file_path:
        abort(404)
    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=cert.mime_type,
        as_attachment=download,
        download_name=cert.original_filename,
    )


@sections_bp.route("/applications/<int:app_id>/signed.pdf")
@coordinator_required
def coordinator_signed_pdf(app_id):
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)
    if application.coordinator_status != "Verified":
        abort(403)

    download = request.args.get("download") == "1"
    stored = resolve_shared_signed_pdf_path(application.coordinator_signed_pdf_path)
    filename = f"{application.application_code}_{application.student.usn}_Coordinator_Signed.pdf"
    if stored:
        return send_file(stored, mimetype="application/pdf", as_attachment=download, download_name=filename)
    pdf_buf = generate_coordinator_signed_pdf(coordinator, application)
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=download, download_name=filename)


@sections_bp.route("/applications/<int:app_id>/letter.pdf")
@coordinator_required
def application_letter_pdf(app_id):
    """Preview or download the formal leave application PDF with completed Mentor & HOD (+ Coordinator if verified) signatures."""
    coordinator = g.current_coordinator
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    download = request.args.get("download") == "1"
    if application.coordinator_status == "Verified":
        stored = resolve_shared_signed_pdf_path(application.coordinator_signed_pdf_path)
        if stored:
            filename = f"{application.application_code}_{application.student.usn}_Signed_Application.pdf"
            return send_file(stored, mimetype="application/pdf", as_attachment=download, download_name=filename)

    filename = f"{application.application_code}_{application.student.usn}_Leave_Application.pdf"
    pdf_buf = generate_coordinator_signed_pdf(coordinator, application)
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=download, download_name=filename)


def _send_application_role_signature(coordinator: AttendanceCoordinator, app_id: int, role: str):
    application, err_code = get_coordinator_application_by_id(coordinator, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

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
        abort(404)
    return send_file(img_buf, mimetype="image/png")


@sections_bp.route("/applications/<int:app_id>/mentor-signature")
@coordinator_required
def application_mentor_signature(app_id):
    return _send_application_role_signature(g.current_coordinator, app_id, "mentor")


@sections_bp.route("/applications/<int:app_id>/hod-signature")
@coordinator_required
def application_hod_signature(app_id):
    return _send_application_role_signature(g.current_coordinator, app_id, "hod")


@sections_bp.route("/applications/<int:app_id>/coordinator-signature")
@coordinator_required
def application_coordinator_signature(app_id):
    return _send_application_role_signature(g.current_coordinator, app_id, "coordinator")


@sections_bp.route("/documents/<int:doc_id>")
@coordinator_required
def view_or_download_document(doc_id):
    coordinator = g.current_coordinator
    doc = db.session.get(LeaveDocument, doc_id)
    if not doc or not doc.application:
        abort(404)
    if (
        not doc.application.student
        or doc.application.student.department != coordinator.department
        or not doc.application.is_step2_unlocked
    ):
        abort(403)
    file_path = resolve_shared_document_path(doc)
    if not file_path:
        abort(404)
    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=doc.mime_type,
        as_attachment=download,
        download_name=doc.original_filename,
    )


@sections_bp.route("/reports/")
@coordinator_required
def reports():
    coordinator = g.current_coordinator
    summary = get_department_dashboard_summary(coordinator)
    return render_template(
        "sections/reports.html",
        coordinator=coordinator,
        summary=summary,
    )


@sections_bp.route("/profile/", methods=["GET", "POST"])
@coordinator_required
def profile():
    coordinator = g.current_coordinator
    if request.method == "POST":
        ok, msg = update_coordinator_profile(coordinator, request.form.to_dict())
        if ok:
            db.session.commit()
            flash(msg, "success")
        else:
            db.session.rollback()
            flash(msg, "danger")
        return redirect(url_for("sections.profile"))

    dept_history = (
        AttendanceCoordinator.query.filter_by(department=coordinator.department)
        .order_by(AttendanceCoordinator.created_at.desc())
        .all()
    )
    return render_template(
        "sections/profile.html",
        coordinator=coordinator,
        department_history=dept_history,
    )


@sections_bp.route("/profile/password", methods=["POST"])
@coordinator_required
def update_password():
    coordinator = g.current_coordinator
    ok, msg = change_coordinator_password(
        coordinator,
        current_pw=request.form.get("current_password") or "",
        new_pw=request.form.get("new_password") or "",
        confirm_pw=request.form.get("confirm_password") or "",
    )
    if ok:
        db.session.commit()
        flash(msg, "success")
    else:
        db.session.rollback()
        flash(msg, "danger")
    return redirect(url_for("sections.profile"))


@sections_bp.route("/profile/reassign", methods=["POST"])
@coordinator_required
def reassign_coordinator():
    coordinator = g.current_coordinator
    signature_file = (
        request.files.get("signature_file")
        or request.files.get("signature_pdf")
        or request.files.get("signature")
    )
    new_coord, err_msg, _code = reassign_department_coordinator(
        coordinator, request.form.to_dict(), signature_file=signature_file
    )
    if not new_coord:
        db.session.rollback()
        flash(err_msg, "danger")
        return redirect(url_for("sections.profile"))

    db.session.commit()
    logout_coordinator_session()
    flash(
        f"Department coordinator reassigned cleanly to {new_coord.full_name} ({new_coord.coordinator_id}). Please sign in with the new credentials.",
        "info",
    )
    return redirect(url_for("auth.login", coordinator_id=new_coord.coordinator_id))

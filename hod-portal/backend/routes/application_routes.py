"""HOD leave application queue, examination, decision, and supporting document routes."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for

from backend.middleware.auth_middleware import hod_required
from backend.models import LeaveDocument, db
from backend.services.hod_review_service import (
    apply_hod_decision,
    generate_hod_leave_letter_pdf,
    get_hod_application_by_id,
    get_hod_applications,
    resolve_shared_document_path,
    resolve_shared_signed_pdf_path,
)
from backend.services.signature_service import (
    render_signature_pdf_to_png_bytes,
    resolve_hod_signature_path,
)

application_bp = Blueprint("applications", __name__)


@application_bp.route("/applications/")
@hod_required
def list_applications():
    """List mentor-approved leave applications strictly within the HOD's department."""
    hod = g.current_hod
    status_filter = (request.args.get("status") or "").strip()
    search_query = (request.args.get("q") or "").strip()

    apps = get_hod_applications(hod, status_filter=status_filter or None, search_query=search_query)
    return render_template(
        "applications/list.html",
        hod=hod,
        applications=apps,
        status_filter=status_filter,
        search_query=search_query,
    )


@application_bp.route("/applications/pending")
@hod_required
def pending_applications():
    """List pending mentor-approved applications awaiting HOD final decision."""
    hod = g.current_hod
    search_query = (request.args.get("q") or "").strip()
    apps = get_hod_applications(hod, status_filter="Pending", search_query=search_query)
    return render_template(
        "applications/list.html",
        hod=hod,
        applications=apps,
        status_filter="Pending",
        search_query=search_query,
    )


@application_bp.route("/applications/<int:app_id>")
@hod_required
def examine(app_id):
    """Examine full student details, leave application, mentor remarks, and supporting documents."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    return render_template(
        "applications/detail.html",
        hod=hod,
        application=application,
        student=application.student,
    )


@application_bp.route("/applications/<int:app_id>/decision", methods=["POST"])
@hod_required
def decide(app_id):
    """Handle Approve Leave, Reject Leave, or Add Remarks."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    action = (request.form.get("action") or "").strip().lower()
    remarks = request.form.get("remarks") or ""

    ok, msg, _code = apply_hod_decision(hod, application, action, remarks=remarks)
    if ok:
        db.session.commit()
        flash(msg, "success")
    else:
        db.session.rollback()
        flash(msg, "danger")

    return redirect(url_for("applications.examine", app_id=application.id))


@application_bp.route("/documents/<int:doc_id>")
@hod_required
def view_or_download_document(doc_id):
    """Preview or download a supporting document strictly for the HOD's department."""
    hod = g.current_hod
    document = db.session.get(LeaveDocument, doc_id)
    if not document or not document.application:
        abort(404)

    app_obj = document.application
    if not app_obj.student or app_obj.student.department != hod.department:
        abort(403)
    if not app_obj.is_forwarded_to_hod:
        abort(403)
    if app_obj.hod_id and app_obj.hod_id != hod.hod_id:
        abort(403)

    file_path = resolve_shared_document_path(document)
    if not file_path:
        abort(404)

    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=document.mime_type,
        as_attachment=download,
        download_name=document.original_filename,
    )


@application_bp.route("/applications/<int:app_id>/hod-signature")
@hod_required
def application_hod_signature(app_id):
    """Serve attached HOD signature image ONLY when application is Approved by HOD."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)
    if application.hod_status != "Approved" or not application.hod_signature_path:
        abort(404)

    sig_path = resolve_hod_signature_path(application.hod_signature_path)
    if not sig_path:
        abort(404)
    if request.args.get("preview") == "png":
        png_buf = render_signature_pdf_to_png_bytes(sig_path)
        if png_buf:
            mime = "image/jpeg" if sig_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
            return send_file(png_buf, mimetype=mime, as_attachment=False)
    ext = sig_path.suffix.lower()
    mime = (
        "image/png"
        if ext == ".png"
        else ("image/jpeg" if ext in {".jpg", ".jpeg"} else "application/pdf")
    )
    return send_file(sig_path, mimetype=mime, as_attachment=False)


@application_bp.route("/applications/<int:app_id>/mentor-signed.pdf")
@hod_required
def mentor_signed_pdf(app_id):
    """Serve the Mentor-signed PDF forwarded to the HOD for review."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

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


@application_bp.route("/applications/<int:app_id>/letter.pdf")
@hod_required
def letter_pdf(app_id):
    """Render leave application PDF (includes attached HOD signature only after HOD approval)."""
    hod = g.current_hod
    application, err_code = get_hod_application_by_id(hod, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    download = request.args.get("download") == "1"
    if application.hod_status == "Approved" and application.final_signed_pdf_path:
        stored_final = resolve_shared_signed_pdf_path(application.final_signed_pdf_path)
        if stored_final:
            return send_file(
                stored_final,
                mimetype="application/pdf",
                as_attachment=download,
                download_name=f"{application.application_code}_{application.student.usn}_Final_Approved_Letter.pdf",
            )
    pdf_buf = generate_hod_leave_letter_pdf(hod, application)
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=download,
        download_name=f"{application.application_code}_{application.student.usn}_HOD_Record.pdf",
    )

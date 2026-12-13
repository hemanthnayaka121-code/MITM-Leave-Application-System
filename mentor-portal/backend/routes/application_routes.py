"""Mentor leave application queue, detail review, letter preview, document access, and decision routes."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for

from backend.middleware.auth_middleware import mentor_required
from backend.models import LeaveDocument, db
from backend.services.audit_service import record_audit_log
from backend.services.notification_service import sync_mentor_notifications
from backend.services.review_service import (
    forward_application_to_hod,
    generate_leave_letter_pdf,
    get_mentor_application_by_id,
    get_mentor_applications,
    resolve_shared_document_path,
    resolve_shared_signed_pdf_path,
    update_application_status_by_mentor,
)

application_bp = Blueprint("applications", __name__)


@application_bp.route("/applications/pending")
@mentor_required
def pending():
    """Dedicated view for Pending and Under Review leave applications assigned to this mentor."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    search_query = (request.args.get("q") or "").strip()
    apps = get_mentor_applications(mentor, status_filter="pending_queue", search_query=search_query)

    return render_template(
        "applications/list.html",
        mentor=mentor,
        applications=apps,
        page_heading="Pending Leave Applications",
        page_subtitle="Review incoming student leave requests, inspect supporting documents, and issue decisions.",
        status_filter="pending_queue",
        search_query=search_query,
        is_pending_page=True,
    )


@application_bp.route("/applications/approved")
@mentor_required
def approved():
    """Dedicated Approved Applications section where mentors forward signed letters to HOD."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    search_query = (request.args.get("q") or "").strip()
    apps = get_mentor_applications(mentor, status_filter="Approved", search_query=search_query)

    return render_template(
        "applications/list.html",
        mentor=mentor,
        applications=apps,
        page_heading="Approved Applications & Send to HOD",
        page_subtitle="Mentor-signed applications ready to forward to the Department HOD or tracking HOD progress.",
        status_filter="Approved",
        search_query=search_query,
        is_pending_page=False,
        is_approved_page=True,
    )


@application_bp.route("/applications/")
@mentor_required
def all_applications():
    """List all leave applications assigned to the authenticated mentor."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    status_filter = (request.args.get("status") or "").strip()
    search_query = (request.args.get("q") or "").strip()
    apps = get_mentor_applications(mentor, status_filter=status_filter or None, search_query=search_query)

    return render_template(
        "applications/list.html",
        mentor=mentor,
        applications=apps,
        page_heading="All Leave Applications",
        page_subtitle="Complete history of student leave applications routed to your Mentor ID.",
        status_filter=status_filter,
        search_query=search_query,
        is_pending_page=False,
    )


@application_bp.route("/applications/<int:app_id>")
@mentor_required
def detail(app_id):
    """Detailed application review page with leave letter preview, documents, and decision panel."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    return render_template(
        "applications/detail.html",
        mentor=mentor,
        application=application,
        student=application.student,
    )


@application_bp.route("/applications/<int:app_id>/status", methods=["POST"])
@mentor_required
def update_status(app_id):
    """Apply a mentor's review decision (Under Review, Approved, Rejected, Resubmission Required)."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    new_status = (request.form.get("status") or "").strip()
    remarks = request.form.get("remarks") or ""

    ok, msg, _code = update_application_status_by_mentor(
        mentor=mentor,
        application=application,
        new_status=new_status,
        remarks=remarks,
    )
    if ok:
        db.session.commit()
        flash(msg, "success")
    else:
        db.session.rollback()
        flash(msg, "danger")

    return redirect(url_for("applications.detail", app_id=application.id))


@application_bp.route("/applications/<int:app_id>/send-to-hod", methods=["POST"])
@mentor_required
def send_to_hod(app_id):
    """Forward a mentor-approved application and mentor-signed PDF to the Department HOD."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    ok, msg, _code = forward_application_to_hod(mentor, application)
    if ok:
        db.session.commit()
        flash(msg, "success")
    else:
        db.session.rollback()
        flash(msg, "warning")

    return redirect(request.referrer or url_for("applications.detail", app_id=application.id))


@application_bp.route("/applications/<int:app_id>/letter.pdf")
@mentor_required
def letter_pdf(app_id):
    """Preview or download the formal ReportLab PDF leave letter for an assigned application."""
    mentor = g.current_mentor
    application, err_code = get_mentor_application_by_id(mentor, app_id)
    if err_code == 404:
        abort(404)
    if err_code == 403:
        abort(403)

    copy_mode = (request.args.get("copy") or "").strip().lower()
    if copy_mode == "mentor" and application.status == "Approved":
        stored = resolve_shared_signed_pdf_path(application.mentor_signed_pdf_path)
        if stored:
            download = request.args.get("download") == "1"
            return send_file(
                stored,
                mimetype="application/pdf",
                as_attachment=download,
                download_name=f"{application.application_code}_{application.student.usn}_Mentor_Signed_Letter.pdf",
            )
        pdf_buf = generate_leave_letter_pdf(application, include_hod=False)
    else:
        if application.hod_status == "Approved" and application.final_signed_pdf_path:
            stored_final = resolve_shared_signed_pdf_path(application.final_signed_pdf_path)
            if stored_final:
                download = request.args.get("download") == "1"
                return send_file(
                    stored_final,
                    mimetype="application/pdf",
                    as_attachment=download,
                    download_name=f"{application.application_code}_{application.student.usn}_Final_Approved_Letter.pdf",
                )
        pdf_buf = generate_leave_letter_pdf(application)
    download = request.args.get("download") == "1"
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=download,
        download_name=f"{application.application_code}_{application.student.usn}_Leave_Letter.pdf",
    )


@application_bp.route("/documents/<int:doc_id>")
@mentor_required
def view_or_download_document(doc_id):
    """Serve a student's supporting document solely to their assigned mentor."""
    mentor = g.current_mentor
    document = db.session.get(LeaveDocument, doc_id)
    if not document:
        abort(404)
    if not document.application or document.application.mentor_id != mentor.mentor_id:
        abort(403)

    file_path = resolve_shared_document_path(document)
    if not file_path:
        abort(404)

    download = request.args.get("download") == "1"
    if download:
        record_audit_log(
            actor_id=mentor.mentor_id,
            actor_role="mentor",
            action="DOCUMENT_DOWNLOADED",
            target_type="leave_document",
            target_id=str(document.id),
            details=f"Downloaded {document.original_filename} for {document.application.application_code}.",
        )
        db.session.commit()

    return send_file(
        file_path,
        mimetype=document.mime_type,
        as_attachment=download,
        download_name=document.original_filename,
    )

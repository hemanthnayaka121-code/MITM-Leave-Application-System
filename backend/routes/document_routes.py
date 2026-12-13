"""Authenticated document download, preview, deletion, and private avatar routes."""

from flask import Blueprint, abort, flash, g, redirect, request, send_file, url_for

from backend.models import EventCertificate, LeaveDocument, db
from backend.services.auth_service import student_required
from backend.services.certificate_service import delete_stored_certificate
from backend.services.document_service import (
    delete_stored_document,
    resolve_private_upload_path,
)

document_bp = Blueprint("documents", __name__)


@document_bp.route("/documents/<int:doc_id>")
@student_required
def view_or_download(doc_id):
    """Serve a private leave supporting document only to its owning student."""
    student = g.current_student
    document = LeaveDocument.query.filter_by(id=doc_id).first_or_404()
    if document.student_id != student.id:
        abort(403)

    file_path = resolve_private_upload_path(document.storage_rel_path)
    if not file_path:
        abort(404)

    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=document.mime_type,
        as_attachment=download,
        download_name=document.original_filename,
    )


@document_bp.route("/documents/<int:doc_id>/delete", methods=["POST"])
@student_required
def delete_document(doc_id):
    """Remove an uploaded document when the application is editable (Resubmission Required)."""
    student = g.current_student
    document = LeaveDocument.query.filter_by(id=doc_id).first_or_404()
    if document.student_id != student.id:
        abort(403)

    application = document.application
    if not application or not application.can_resubmit:
        flash("Documents can only be removed before submission or during resubmission.", "warning")
        return redirect(url_for("leave.detail", app_id=document.application_id))

    app_id = application.id
    delete_stored_document(document)
    db.session.commit()
    flash("Document removed from application.", "info")
    return redirect(url_for("leave.detail", app_id=app_id))


@document_bp.route("/profile/avatar")
@student_required
def profile_avatar():
    """Serve the authenticated student's private profile picture."""
    student = g.current_student
    if not student.profile_picture:
        abort(404)
    file_path = resolve_private_upload_path(student.profile_picture)
    if not file_path:
        abort(404)
    return send_file(file_path, as_attachment=False)


@document_bp.route("/certificates/<int:cert_id>")
@student_required
def view_or_download_certificate(cert_id):
    """Serve a Step 2 event certificate privately to its owning student."""
    student = g.current_student
    cert = EventCertificate.query.filter_by(id=cert_id).first_or_404()
    if cert.student_id != student.id:
        abort(403)

    file_path = resolve_private_upload_path(cert.storage_rel_path)
    if not file_path:
        abort(404)

    download = request.args.get("download") == "1"
    return send_file(
        file_path,
        mimetype=cert.mime_type,
        as_attachment=download,
        download_name=cert.original_filename,
    )


@document_bp.route("/certificates/<int:cert_id>/delete", methods=["POST"])
@student_required
def delete_certificate(cert_id):
    """Allow owning student to remove a Step 2 certificate."""
    student = g.current_student
    cert = EventCertificate.query.filter_by(id=cert_id).first_or_404()
    if cert.student_id != student.id:
        abort(403)

    app_id = cert.application_id
    delete_stored_certificate(cert)
    db.session.commit()
    flash("Certificate removed.", "info")
    return redirect(request.referrer or url_for("leave.detail", app_id=app_id))

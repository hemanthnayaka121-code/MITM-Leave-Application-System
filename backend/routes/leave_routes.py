"""Leave application, preview PDF, my applications, tracking, and cancellation routes."""

from datetime import date, datetime
from types import SimpleNamespace

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from backend.models import ApplicationStatusHistory, EventCertificate, LeaveApplication, db
from backend.services.auth_service import student_required
from backend.services.certificate_service import (
    CERTIFICATE_CATEGORIES,
    validate_and_save_event_certificates,
)
from backend.services.document_service import DOCUMENT_CATEGORIES, save_leave_documents
from backend.services.leave_service import (
    HALF_DAY_SESSIONS,
    LEAVE_DURATIONS,
    LEAVE_TYPES,
    PREDEFINED_REASONS,
    build_default_letter_body,
    calculate_leave_days,
    cancel_pending_application,
    get_tracking_timeline,
    utcnow,
    validate_and_create_leave_application,
)
from backend.services.notification_service import create_notification
from backend.services.pdf_service import generate_leave_letter_pdf, resolve_shared_signed_pdf_path

leave_bp = Blueprint("leave", __name__, url_prefix="/leave")


@leave_bp.route("/apply", methods=["GET", "POST"])
@student_required
def apply():
    """Dedicated Apply for Leave form with database-populated student info and document uploads."""
    student = g.current_student
    form_data = {}

    if request.method == "POST":
        form_data = request.form.to_dict()
        application, errors = validate_and_create_leave_application(student, form_data)

        if errors:
            db.session.rollback()
            for err in errors:
                flash(err, "danger")
            return render_template(
                "leave/apply.html",
                student=student,
                form_data=form_data,
                leave_types=LEAVE_TYPES,
                leave_durations=LEAVE_DURATIONS,
                half_day_sessions=HALF_DAY_SESSIONS,
                predefined_reasons=PREDEFINED_REASONS,
                document_categories=DOCUMENT_CATEGORIES,
                today_iso=date.today().isoformat(),
            )

        uploaded_files = request.files.getlist("documents")
        categories = request.form.getlist("document_categories")
        _, doc_errors = save_leave_documents(uploaded_files, categories, application, student)
        if doc_errors:
            db.session.rollback()
            for err in doc_errors:
                flash(err, "danger")
            return render_template(
                "leave/apply.html",
                student=student,
                form_data=form_data,
                leave_types=LEAVE_TYPES,
                leave_durations=LEAVE_DURATIONS,
                half_day_sessions=HALF_DAY_SESSIONS,
                predefined_reasons=PREDEFINED_REASONS,
                document_categories=DOCUMENT_CATEGORIES,
                today_iso=date.today().isoformat(),
            )

        db.session.commit()
        flash(
            f"Leave application {application.application_code} submitted successfully!",
            "success",
        )
        return redirect(url_for("leave.detail", app_id=application.id))

    return render_template(
        "leave/apply.html",
        student=student,
        form_data=form_data,
        leave_types=LEAVE_TYPES,
        leave_durations=LEAVE_DURATIONS,
        half_day_sessions=HALF_DAY_SESSIONS,
        predefined_reasons=PREDEFINED_REASONS,
        document_categories=DOCUMENT_CATEGORIES,
        today_iso=date.today().isoformat(),
    )


@leave_bp.route("/preview-pdf", methods=["POST"])
@student_required
def preview_pdf():
    """Generate a live ReportLab PDF from unsaved Apply form values for Preview/Download."""
    student = g.current_student
    leave_type = (request.form.get("leave_type") or "Personal Leave").strip()
    leave_duration = (request.form.get("leave_duration") or "Full Day").strip()
    half_day_session = (request.form.get("half_day_session") or "").strip() or None
    reason_text = (request.form.get("reason_text") or "Leave requested for personal/academic reasons.").strip()
    letter_recipient = (request.form.get("letter_recipient") or "The Class Mentor").strip()
    letter_subject = (request.form.get("letter_subject") or "Request for Leave").strip()
    letter_body = (request.form.get("letter_body") or "").strip()

    try:
        start_date = date.fromisoformat((request.form.get("start_date") or "").strip())
    except ValueError:
        start_date = date.today()
    try:
        end_date = date.fromisoformat((request.form.get("end_date") or "").strip())
    except ValueError:
        end_date = start_date

    if end_date < start_date:
        end_date = start_date

    _, total_days, err = calculate_leave_days(
        leave_duration if leave_duration in LEAVE_DURATIONS else "Full Day",
        start_date,
        end_date,
        half_day_session if half_day_session in HALF_DAY_SESSIONS else "Morning",
    )
    if err or total_days is None:
        span = (end_date - start_date).days + 1
        total_days = 0.5 if leave_duration == "Half Day" else float(max(span, 1))

    if not letter_body:
        letter_body = build_default_letter_body(
            student=student,
            leave_type=leave_type,
            leave_duration=leave_duration,
            start_date=start_date,
            end_date=end_date,
            total_days=total_days,
            reason_text=reason_text,
            half_day_session=half_day_session,
        )

    days_num = float(total_days)
    formatted_days = (
        f"{int(days_num)} Day"
        if days_num.is_integer() and int(days_num) == 1
        else (f"{int(days_num)} Days" if days_num.is_integer() else f"{days_num:.1f} Days")
    )

    draft_app = SimpleNamespace(
        application_code="DRAFT-PREVIEW",
        leave_type=leave_type,
        leave_duration=leave_duration,
        start_date=start_date,
        end_date=end_date,
        total_days=total_days,
        formatted_days=formatted_days,
        half_day_session=half_day_session if leave_duration == "Half Day" else None,
        reason_text=reason_text,
        letter_recipient=letter_recipient,
        letter_subject=letter_subject,
        letter_body=letter_body,
        status="Draft Preview",
        mentor_id=student.mentor_id,
        mentor=student.mentor,
        mentor_remarks=None,
        submitted_at=datetime.now(),
        created_at=datetime.now(),
        documents=[],
    )

    pdf_buffer = generate_leave_letter_pdf(student, draft_app)
    download_flag = request.form.get("download") == "1"
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=download_flag,
        download_name=f"Leave_Letter_Preview_{student.usn}.pdf",
    )


@leave_bp.route("/applications")
@student_required
def my_applications():
    """Display all leave applications belonging to the authenticated student."""
    student = g.current_student
    status_filter = (request.args.get("status") or "").strip()
    search_query = (request.args.get("q") or "").strip()

    query = LeaveApplication.query.filter_by(student_id=student.id)
    if status_filter and status_filter in {
        "Pending",
        "Under Review",
        "Approved",
        "Rejected",
        "Resubmission Required",
        "Cancelled",
    }:
        query = query.filter_by(status=status_filter)

    if search_query:
        like_term = f"%{search_query}%"
        query = query.filter(
            (LeaveApplication.application_code.ilike(like_term))
            | (LeaveApplication.leave_type.ilike(like_term))
            | (LeaveApplication.reason_text.ilike(like_term))
        )

    applications = query.order_by(LeaveApplication.submitted_at.desc()).all()
    return render_template(
        "leave/my_applications.html",
        student=student,
        applications=applications,
        status_filter=status_filter,
        search_query=search_query,
    )


@leave_bp.route("/applications/<int:app_id>")
@student_required
def detail(app_id):
    """Display detailed application view, tracking timeline, letter, and supporting docs."""
    student = g.current_student
    application = LeaveApplication.query.filter_by(id=app_id).first_or_404()
    if application.student_id != student.id:
        abort(403)

    timeline = get_tracking_timeline(application)
    return render_template(
        "leave/detail.html",
        student=student,
        application=application,
        timeline=timeline,
        document_categories=DOCUMENT_CATEGORIES,
        certificate_categories=CERTIFICATE_CATEGORIES,
        today_iso=date.today().isoformat(),
    )


@leave_bp.route("/certificates")
@student_required
def certificates_hub():
    """Dedicated Step 2 Certificate Submission page showing locked/unlocked applications and history."""
    student = g.current_student
    applications = (
        LeaveApplication.query.filter_by(student_id=student.id)
        .order_by(LeaveApplication.submitted_at.desc())
        .all()
    )
    unlocked_apps = [a for a in applications if a.is_step2_unlocked]
    certificates = (
        EventCertificate.query.filter_by(student_id=student.id)
        .order_by(EventCertificate.uploaded_at.desc())
        .all()
    )
    return render_template(
        "leave/certificates.html",
        student=student,
        applications=applications,
        unlocked_apps=unlocked_apps,
        certificates=certificates,
        certificate_categories=CERTIFICATE_CATEGORIES,
        today_iso=date.today().isoformat(),
    )


@leave_bp.route("/applications/<int:app_id>/certificates", methods=["POST"])
@student_required
def upload_certificates(app_id):
    """Upload Step 2 event/activity certificates only after BOTH Mentor and HOD approvals."""
    student = g.current_student
    application = LeaveApplication.query.filter_by(id=app_id).first_or_404()
    if application.student_id != student.id:
        abort(403)

    if not application.is_step2_unlocked:
        abort(403)

    uploaded_files = request.files.getlist("certificates")
    certs, errors, _code = validate_and_save_event_certificates(
        application=application,
        student=student,
        form_data=request.form.to_dict(),
        files=uploaded_files,
    )
    if errors:
        db.session.rollback()
        for err in errors:
            flash(err, "danger")
        return redirect(request.referrer or url_for("leave.detail", app_id=application.id))

    db.session.commit()
    flash(
        f"Step 2 complete: {len(certs)} certificate(s) uploaded for {application.application_code}!",
        "success",
    )
    return redirect(request.referrer or url_for("leave.detail", app_id=application.id))


@leave_bp.route("/applications/<int:app_id>/cancel", methods=["POST"])
@student_required
def cancel(app_id):
    """Cancel a leave application only while it is Pending."""
    student = g.current_student
    application = LeaveApplication.query.filter_by(id=app_id).first_or_404()
    if application.student_id != student.id:
        abort(403)

    ok, msg = cancel_pending_application(application, student)
    if ok:
        db.session.commit()
        flash(msg, "success")
    else:
        db.session.rollback()
        flash(msg, "warning")

    return redirect(request.referrer or url_for("leave.detail", app_id=application.id))


@leave_bp.route("/applications/<int:app_id>/resubmit", methods=["POST"])
@student_required
def resubmit(app_id):
    """Allow student to update details & upload additional proof when Resubmission Required."""
    student = g.current_student
    application = LeaveApplication.query.filter_by(id=app_id).first_or_404()
    if application.student_id != student.id:
        abort(403)

    if not application.can_resubmit:
        flash("Only applications marked 'Resubmission Required' can be resubmitted.", "warning")
        return redirect(url_for("leave.detail", app_id=application.id))

    reason_text = (request.form.get("reason_text") or "").strip()
    letter_body = (request.form.get("letter_body") or "").strip()
    if len(reason_text) < 10:
        flash("Please provide an updated detailed reason (at least 10 characters).", "danger")
        return redirect(url_for("leave.detail", app_id=application.id))

    application.reason_text = reason_text
    if letter_body:
        application.letter_body = letter_body

    uploaded_files = request.files.getlist("documents")
    categories = request.form.getlist("document_categories")
    _, doc_errors = save_leave_documents(uploaded_files, categories, application, student)
    if doc_errors:
        db.session.rollback()
        for err in doc_errors:
            flash(err, "danger")
        return redirect(url_for("leave.detail", app_id=application.id))

    now = utcnow()
    application.status = "Pending"
    application.status_updated_at = now
    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            stage="Application Submitted",
            remarks="Student updated details/documents and resubmitted for mentor review.",
            changed_by=student.full_name,
            created_at=now,
        )
    )
    create_notification(
        student=student,
        application=application,
        title=f"Application {application.application_code} Resubmitted",
        message="Your updated leave application and documents have been resubmitted to your Class Mentor.",
        notification_type="submitted",
    )
    db.session.commit()
    flash("Application resubmitted successfully!", "success")
    return redirect(url_for("leave.detail", app_id=application.id))


def _serve_latest_signed_pdf(student, application, inline: bool = False):
    """Automatically resolve and stream the latest signed PDF version for an application."""
    # Case 3: Mentor + HOD + Attendance Coordinator verified (3 signatures)
    if application.is_coordinator_verified:
        filename = f"{application.application_code}_{student.usn}_Signed_Copy.pdf"
        stored = resolve_shared_signed_pdf_path(application.coordinator_signed_pdf_path)
        if stored:
            return send_file(
                stored,
                mimetype="application/pdf",
                as_attachment=not inline,
                download_name=filename,
            )
        pdf_buffer = generate_leave_letter_pdf(student, application, include_hod=True, include_coordinator=True)
        return send_file(pdf_buffer, mimetype="application/pdf", as_attachment=not inline, download_name=filename)

    # Case 2: Mentor + HOD approved (2 signatures)
    if application.is_step2_unlocked:
        filename = f"{application.application_code}_{student.usn}_Signed_Copy.pdf"
        stored = resolve_shared_signed_pdf_path(application.final_signed_pdf_path)
        if stored:
            return send_file(
                stored,
                mimetype="application/pdf",
                as_attachment=not inline,
                download_name=filename,
            )
        pdf_buffer = generate_leave_letter_pdf(student, application, include_hod=True, include_coordinator=False)
        return send_file(pdf_buffer, mimetype="application/pdf", as_attachment=not inline, download_name=filename)

    # Case 1: Only Mentor approved (1 signature)
    filename = f"{application.application_code}_{student.usn}_Signed_Copy.pdf"
    stored = resolve_shared_signed_pdf_path(application.mentor_signed_pdf_path)
    if stored:
        return send_file(
            stored,
            mimetype="application/pdf",
            as_attachment=not inline,
            download_name=filename,
        )
    pdf_buffer = generate_leave_letter_pdf(student, application, include_hod=False, include_coordinator=False)
    return send_file(pdf_buffer, mimetype="application/pdf", as_attachment=not inline, download_name=filename)


@leave_bp.route("/applications/<int:app_id>/signed-copy.pdf")
@student_required
def download_signed_copy(app_id):
    """Unified single endpoint: serves latest signed PDF version, strictly blocked if unapproved."""
    student = g.current_student
    application = LeaveApplication.query.filter_by(id=app_id).first_or_404()
    if application.student_id != student.id:
        abort(403)

    # Case 4: No approval yet -> deny signed PDF download
    if not application.has_any_signed_copy:
        abort(403)

    inline = request.args.get("inline") == "1"
    return _serve_latest_signed_pdf(student, application, inline=inline)


@leave_bp.route("/applications/<int:app_id>/letter.pdf")
@student_required
def download_letter(app_id):
    """Stream latest signed PDF when approved, or unsigned draft letter before approval."""
    student = g.current_student
    application = LeaveApplication.query.filter_by(id=app_id).first_or_404()
    if application.student_id != student.id:
        abort(403)

    inline = request.args.get("inline") == "1"
    if application.has_any_signed_copy:
        return _serve_latest_signed_pdf(student, application, inline=inline)

    filename = f"{application.application_code}_{student.usn}_Leave_Letter.pdf"
    pdf_buffer = generate_leave_letter_pdf(student, application, include_hod=False, include_coordinator=False)
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=not inline,
        download_name=filename,
    )

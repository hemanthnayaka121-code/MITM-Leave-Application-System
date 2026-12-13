"""Step 2 certificate verification, document security, and 3-signature PDF generation service."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from flask import current_app
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import or_

from backend.models import (
    HOD,
    ApplicationStatusHistory,
    AttendanceCoordinator,
    EventCertificate,
    LeaveApplication,
    LeaveDocument,
    Notification,
    Student,
    db,
)
from backend.services.coordinator_auth_service import record_coordinator_audit, utcnow
from backend.services.signature_service import (
    render_signature_image_bytes,
    resolve_protected_signature_path,
)


def get_department_certificate_applications(coordinator: AttendanceCoordinator, scope: str = "pending"):
    """Return Step 2 unlocked applications with certificates strictly in the coordinator's department."""
    base_q = (
        LeaveApplication.query.join(Student, LeaveApplication.student_id == Student.id)
        .filter(
            Student.department == coordinator.department,
            LeaveApplication.status == "Approved",
            LeaveApplication.hod_status == "Approved",
        )
        .filter(LeaveApplication.certificates.any())
    )

    if scope == "pending":
        base_q = base_q.filter(
            or_(
                LeaveApplication.coordinator_status.is_(None),
                LeaveApplication.coordinator_status == "Pending",
                LeaveApplication.certificates.any(EventCertificate.verification_status == "Pending"),
            )
        )
    elif scope == "verified":
        base_q = base_q.filter(LeaveApplication.coordinator_status == "Verified")
    elif scope == "rejected":
        base_q = base_q.filter(LeaveApplication.coordinator_status == "Rejected")

    return base_q.order_by(LeaveApplication.status_updated_at.desc(), LeaveApplication.submitted_at.desc()).all()


def get_coordinator_application_by_id(coordinator: AttendanceCoordinator, application_id: int):
    """Fetch application and enforce strict department + Step 2 unlocked access control."""
    application = db.session.get(LeaveApplication, application_id)
    if not application:
        return None, 404
    if not application.student or application.student.department != coordinator.department:
        return None, 403
    if not application.is_step2_unlocked:
        return None, 403
    return application, None


def resolve_shared_certificate_path(certificate: EventCertificate):
    """Safely resolve a Step 2 certificate file inside SHARED_UPLOAD_ROOT."""
    if not certificate or not certificate.storage_rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / certificate.storage_rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def resolve_shared_document_path(document: LeaveDocument):
    """Safely resolve a Step 1 LeaveDocument file inside SHARED_UPLOAD_ROOT."""
    if not document or not document.storage_rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / document.storage_rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def get_application_hod_record(application: LeaveApplication) -> HOD | None:
    """Return the HOD profile matching application.hod_id or the student's department."""
    if application.hod_id:
        hod_rec = HOD.query.filter_by(hod_id=application.hod_id).first()
        if hod_rec:
            return hod_rec
    if application.student and application.student.department:
        return HOD.query.filter_by(department=application.student.department).first()
    return None


def render_signature_png_bytes(rel_path: str | None) -> BytesIO | None:
    """Resolve a protected signature path and return PNG bytes ready for inline display."""
    if not rel_path:
        return None
    sig_path = resolve_protected_signature_path(rel_path)
    if not sig_path:
        return None
    return render_signature_image_bytes(sig_path)


def resolve_shared_signed_pdf_path(rel_path: str):
    """Safely resolve a stored signed PDF inside SHARED_UPLOAD_ROOT."""
    if not rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def save_coordinator_signed_pdf(coordinator: AttendanceCoordinator, application: LeaveApplication) -> str | None:
    """Generate and persist the 3-signature signed PDF in protected SHARED_UPLOAD_ROOT."""
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    target_dir = (shared_root / "signed_letters" / "coordinator").resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_code = "".join(ch for ch in (application.application_code or str(application.id)) if ch.isalnum() or ch in "-_")
    dest_path = (target_dir / f"{safe_code}_coordinator_signed.pdf").resolve()
    if shared_root not in dest_path.parents:
        return None

    pdf_buf = generate_coordinator_signed_pdf(coordinator, application)
    dest_path.write_bytes(pdf_buf.getvalue())
    rel_path = dest_path.relative_to(shared_root).as_posix()
    application.coordinator_signed_pdf_path = rel_path
    return rel_path


def verify_or_reject_step2_submission(
    coordinator: AttendanceCoordinator,
    application: LeaveApplication,
    action: str,
    remarks: str = "",
):
    """Verify or reject a student's Step 2 certificate submission, preserving Mentor & HOD signatures."""
    if not application.student or application.student.department != coordinator.department:
        return False, "Forbidden: you cannot verify applications outside your department.", 403

    if not application.is_step2_unlocked:
        return False, "Forbidden: Step 2 is locked until both Mentor and HOD approve Step 1.", 403

    if not application.certificates:
        return False, "Cannot verify: the student has not uploaded any Step 2 certificates yet.", 400

    cleaned_remarks = (remarks or "").strip()
    now = utcnow()

    if action == "verify":
        if not coordinator.signature_path:
            return False, "Cannot verify: no registered digital signature found for your coordinator account.", 400

        for cert in application.certificates:
            if cert.verification_status != "Rejected":
                cert.verification_status = "Verified"
                cert.verified_by_coordinator_id = coordinator.coordinator_id
                if cleaned_remarks:
                    cert.verification_remarks = cleaned_remarks
                cert.verified_at = now

        application.coordinator_id = coordinator.coordinator_id
        application.coordinator_status = "Verified"
        if cleaned_remarks:
            application.coordinator_remarks = cleaned_remarks
        application.coordinator_reviewed_at = now
        # Preserve mentor_signature_path and hod_signature_path untouched
        application.coordinator_signature_path = coordinator.signature_path
        application.status_updated_at = now

        save_coordinator_signed_pdf(coordinator, application)

        note = cleaned_remarks or (
            f"Step 2 documents verified and digitally signed by Attendance Coordinator "
            f"{coordinator.full_name} ({coordinator.coordinator_id})."
        )
        db.session.add(
            ApplicationStatusHistory(
                application_id=application.id,
                mentor_id=application.mentor_id,
                stage="Attendance Coordinator Verified",
                previous_status="HOD Approved",
                new_status="Coordinator Verified",
                remarks=note,
                changed_by=f"{coordinator.full_name} ({coordinator.coordinator_id})",
                created_at=now,
            )
        )
        db.session.add(
            Notification(
                student_id=application.student_id,
                application_id=application.id,
                title=f"Step 2 Verified: {application.application_code}",
                message=(
                    f"Attendance Coordinator {coordinator.full_name} ({coordinator.coordinator_id}) verified your "
                    "Step 2 certificates and applied the final coordinator digital signature. "
                    "Your updated Download Signed Copy PDF now includes Mentor, HOD, and Coordinator signatures."
                ),
                mentor_remarks=cleaned_remarks or None,
                notification_type="approved",
                is_read=False,
                created_at=now,
            )
        )
        record_coordinator_audit(
            actor_id=coordinator.coordinator_id,
            actor_role="attendance_coordinator",
            action="STEP2_CERTIFICATES_VERIFIED",
            target_type="leave_application",
            target_id=application.application_code,
            details=f"Verified {len(application.certificates)} Step 2 certificate(s) and generated 3-signature PDF.",
        )
        return True, f"Step 2 verified and signed PDF generated for {application.application_code}.", 200

    if action == "reject":
        if not cleaned_remarks:
            return False, "Please provide rejection remarks explaining why the Step 2 certificates were rejected.", 400

        for cert in application.certificates:
            cert.verification_status = "Rejected"
            cert.verified_by_coordinator_id = coordinator.coordinator_id
            cert.verification_remarks = cleaned_remarks
            cert.verified_at = now

        application.coordinator_id = coordinator.coordinator_id
        application.coordinator_status = "Rejected"
        application.coordinator_remarks = cleaned_remarks
        application.coordinator_reviewed_at = now
        application.coordinator_signature_path = None
        application.coordinator_signed_pdf_path = None
        application.status_updated_at = now

        db.session.add(
            ApplicationStatusHistory(
                application_id=application.id,
                mentor_id=application.mentor_id,
                stage="Coordinator Rejected",
                previous_status="HOD Approved",
                new_status="Coordinator Rejected",
                remarks=f"Attendance Coordinator Rejected ({coordinator.coordinator_id}): {cleaned_remarks}",
                changed_by=f"{coordinator.full_name} ({coordinator.coordinator_id})",
                created_at=now,
            )
        )
        db.session.add(
            Notification(
                student_id=application.student_id,
                application_id=application.id,
                title=f"Step 2 Documents Rejected: {application.application_code}",
                message=(
                    f"Attendance Coordinator {coordinator.full_name} ({coordinator.coordinator_id}) rejected your "
                    f"Step 2 submission for {application.application_code}. Reason: {cleaned_remarks}"
                ),
                mentor_remarks=cleaned_remarks,
                notification_type="rejected",
                is_read=False,
                created_at=now,
            )
        )
        record_coordinator_audit(
            actor_id=coordinator.coordinator_id,
            actor_role="attendance_coordinator",
            action="STEP2_CERTIFICATES_REJECTED",
            target_type="leave_application",
            target_id=application.application_code,
            details=f"Rejected Step 2 submission. Reason: {cleaned_remarks}",
        )
        return True, f"Step 2 documents marked Rejected for {application.application_code}.", 200

    return False, "Invalid action specified.", 400


def _append_sig_box(elements: list, sig_rel_path: str | None, lines_html: str, val_style: ParagraphStyle):
    if sig_rel_path:
        sig_path = resolve_protected_signature_path(sig_rel_path)
        if sig_path:
            img_buf = render_signature_image_bytes(sig_path)
            if img_buf:
                try:
                    elements.append(Image(img_buf, width=36 * mm, height=13 * mm, kind="proportional", hAlign="LEFT"))
                    elements.append(Spacer(1, 3))
                except Exception:
                    pass
    elements.append(Paragraph(lines_html, val_style))


def generate_coordinator_signed_pdf(coordinator: AttendanceCoordinator, application: LeaveApplication) -> BytesIO:
    """Generate final A4 PDF containing Student details, verified Step 2 certificates, and ALL 3 signatures."""
    student = application.student
    mentor = application.mentor
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=11 * mm,
        bottomMargin=11 * mm,
        title=f"Signed Leave & Verification Record - {application.application_code}",
        author=student.full_name,
    )

    navy = colors.HexColor("#0F294A")
    slate = colors.HexColor("#334155")
    muted = colors.HexColor("#64748B")
    light_bg = colors.HexColor("#F1F6FC")
    border = colors.HexColor("#CBD5E1")

    styles = getSampleStyleSheet()
    college_style = ParagraphStyle("CollegeH", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=14, leading=17, textColor=navy, alignment=TA_CENTER, spaceAfter=1)
    sub_style = ParagraphStyle("SubH", parent=styles["Normal"], fontName="Helvetica", fontSize=9, leading=11.5, textColor=muted, alignment=TA_CENTER, spaceAfter=4)
    title_style = ParagraphStyle("DocT", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=10.5, leading=13, textColor=navy, alignment=TA_CENTER, spaceBefore=3, spaceAfter=6)
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontName="Helvetica", fontSize=9, leading=12.5, textColor=colors.HexColor("#1E293B"), alignment=TA_LEFT, spaceAfter=3)
    justified_style = ParagraphStyle("Just", parent=body_style, alignment=TA_JUSTIFY)
    right_style = ParagraphStyle("Right", parent=body_style, alignment=TA_RIGHT, fontSize=8.5, textColor=slate)
    t_label = ParagraphStyle("TLabel", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=navy)
    t_val = ParagraphStyle("TVal", parent=styles["Normal"], fontName="Helvetica", fontSize=8, leading=10.5, textColor=colors.HexColor("#0F172A"))

    app_date_str = application.submitted_at.strftime("%d %B %Y") if application.submitted_at else ""
    from_str = application.start_date.strftime("%d %B %Y")
    to_str = application.end_date.strftime("%d %B %Y")
    date_range = from_str if application.start_date == application.end_date else f"{from_str} to {to_str}"

    story = [
        Paragraph(escape(student.college_name.upper()), college_style),
        Paragraph(f"Department of {escape(student.department)} &bull; Official Leave &amp; Step 2 Verification Record", sub_style),
        HRFlowable(width="100%", thickness=1.5, color=navy, spaceAfter=5),
        Paragraph("STUDENT LEAVE APPLICATION", title_style),
        Paragraph(
            f"<b>Application ID:</b> {escape(application.application_code)} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Date:</b> {escape(app_date_str)}",
            right_style,
        ),
        Spacer(1, 4),
    ]

    summary_table = Table(
        [
            [Paragraph("Student Name", t_label), Paragraph(escape(student.full_name), t_val), Paragraph("USN", t_label), Paragraph(escape(student.usn), t_val)],
            [Paragraph("Department", t_label), Paragraph(escape(student.department), t_val), Paragraph("Semester & Sec", t_label), Paragraph(f"{escape(student.semester)} Sem - Sec {escape(student.section)}", t_val)],
            [Paragraph("Leave Type", t_label), Paragraph(escape(application.leave_type), t_val), Paragraph("Duration", t_label), Paragraph(f"{escape(application.leave_duration)} ({escape(application.formatted_days)})", t_val)],
            [Paragraph("Leave Dates", t_label), Paragraph(escape(date_range), t_val), Paragraph("Verification", t_label), Paragraph(escape("Verified & Signed" if application.coordinator_status == "Verified" else (application.coordinator_status or "Pending")), t_val)],
        ],
        colWidths=[31 * mm, 60 * mm, 31 * mm, 60 * mm],
    )
    summary_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), light_bg),
            ("BACKGROUND", (2, 0), (2, -1), light_bg),
            ("GRID", (0, 0), (-1, -1), 0.6, border),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ])
    )
    story.append(summary_table)
    story.append(Spacer(1, 5))
    story.append(Paragraph(f"<b>To:</b> {escape(application.letter_recipient or 'The Class Mentor')}", body_style))
    story.append(Paragraph(f"<b>Subject:</b> {escape(application.letter_subject or 'Request for Leave')}", body_style))
    for para in (application.letter_body or "").splitlines():
        cleaned_para = para.strip()
        if cleaned_para:
            story.append(Paragraph(escape(cleaned_para), justified_style))
    story.append(Paragraph(f"<b>Stated Reason:</b> {escape(application.reason_text)}", justified_style))

    if application.documents:
        doc_names = ", ".join(f"{doc.original_filename} ({doc.document_category})" for doc in application.documents)
        story.append(Paragraph(f"<b>Supporting Documents:</b> {escape(doc_names)}", body_style))

    if application.certificates:
        story.append(Spacer(1, 4))
        story.append(Paragraph("<b>VERIFIED STEP 2 CERTIFICATES</b>", t_label))
        story.append(Spacer(1, 2))
        cert_rows = [[
            Paragraph("Event Name", t_label),
            Paragraph("Category", t_label),
            Paragraph("Event Date", t_label),
            Paragraph("File & Status", t_label),
        ]]
        for cert in application.certificates[:5]:
            cert_rows.append([
                Paragraph(escape(cert.event_name), t_val),
                Paragraph(escape(cert.certificate_category), t_val),
                Paragraph(cert.event_date.strftime("%d %b %Y"), t_val),
                Paragraph(f"{escape(cert.original_filename)} ({escape(cert.verification_status)})", t_val),
            ])
        cert_table = Table(cert_rows, colWidths=[56 * mm, 44 * mm, 26 * mm, 56 * mm])
        cert_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), light_bg),
                ("GRID", (0, 0), (-1, -1), 0.5, border),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(cert_table)

    story.append(Spacer(1, 6))

    # 1. Mentor Block
    mentor_name_str = mentor.mentor_name if mentor else application.mentor_id
    mentor_dept_str = mentor.department if mentor else student.department
    m_time = application.reviewed_at.strftime("%d %b %Y, %I:%M %p") if application.reviewed_at else "Recorded"
    mentor_elems = [Paragraph("<b>MENTOR APPROVAL</b>", t_label), Spacer(1, 2)]
    _append_sig_box(
        mentor_elems,
        application.mentor_signature_path,
        f"<b>Mentor Name:</b> {escape(mentor_name_str)}<br/>"
        f"<b>Mentor ID:</b> {escape(application.mentor_id)}<br/>"
        f"<b>Department:</b> {escape(mentor_dept_str)}<br/>"
        f"<b>Approved Date:</b> {escape(m_time)}<br/>"
        f"<b>Status:</b> APPROVED",
        t_val,
    )

    # 2. HOD Block
    hod_rec = HOD.query.filter_by(hod_id=application.hod_id).first() if application.hod_id else None
    hod_name_str = hod_rec.full_name if hod_rec else (application.hod_id or "Department HOD")
    h_time = application.hod_reviewed_at.strftime("%d %b %Y, %I:%M %p") if application.hod_reviewed_at else "Recorded"
    hod_elems = [Paragraph("<b>HOD APPROVAL</b>", t_label), Spacer(1, 2)]
    _append_sig_box(
        hod_elems,
        application.hod_signature_path,
        f"<b>HOD Name:</b> {escape(hod_name_str)}<br/>"
        f"<b>HOD ID:</b> {escape(application.hod_id or '')}<br/>"
        f"<b>Department:</b> {escape(student.department)}<br/>"
        f"<b>Approved Date:</b> {escape(h_time)}<br/>"
        f"<b>Status:</b> APPROVED",
        t_val,
    )

    # 3. Attendance Coordinator Block (signature applied ONLY when Verified)
    coord_elems = [Paragraph("<b>ATTENDANCE COORDINATOR</b>", t_label), Spacer(1, 2)]
    if application.coordinator_status == "Verified":
        c_time = (
            application.coordinator_reviewed_at.strftime("%d %b %Y, %I:%M %p")
            if application.coordinator_reviewed_at
            else "Recorded"
        )
        _append_sig_box(
            coord_elems,
            application.coordinator_signature_path,
            f"<b>Coordinator Name:</b> {escape(coordinator.full_name)}<br/>"
            f"<b>Coordinator ID:</b> {escape(coordinator.coordinator_id)}<br/>"
            f"<b>Department:</b> {escape(coordinator.department)}<br/>"
            f"<b>Approved Date:</b> {escape(c_time)}<br/>"
            f"<b>Status:</b> VERIFIED",
            t_val,
        )
    else:
        coord_elems.append(
            Paragraph(
                f"<b>Department:</b> {escape(coordinator.department)}<br/>"
                f"<b>Status:</b> {escape(application.coordinator_status or 'Pending')}",
                t_val,
            )
        )

    sig_table = Table([[mentor_elems, hod_elems, coord_elems]], colWidths=[60.6 * mm, 60.7 * mm, 60.7 * mm])
    sig_table.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("BOX", (0, 0), (-1, -1), 0.6, border),
            ("INNERGRID", (0, 0), (-1, -1), 0.6, border),
        ])
    )
    story.append(sig_table)
    doc.build(story)
    buffer.seek(0)
    return buffer

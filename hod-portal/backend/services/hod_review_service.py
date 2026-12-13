"""Department-scoped HOD leave review, dashboard stats, document preview, and notification sync."""

import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from flask import current_app, has_request_context, request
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
    Department,
    HodAuditLog,
    HodNotification,
    LeaveApplication,
    LeaveDocument,
    MentorNotification,
    Notification,
    Student,
    db,
)
from backend.services.signature_service import (
    render_signature_pdf_to_png_bytes,
    resolve_hod_signature_path,
)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _send_email_if_configured(recipient_email: str, subject: str, body_text: str) -> bool:
    cfg = current_app.config
    if not recipient_email or not (cfg.get("SMTP_HOST") and cfg.get("SMTP_USERNAME") and cfg.get("SMTP_PASSWORD")):
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("SMTP_FROM_EMAIL") or cfg.get("SMTP_USERNAME")
    msg["To"] = recipient_email
    msg.set_content(body_text)
    try:
        with smtplib.SMTP(cfg["SMTP_HOST"], int(cfg["SMTP_PORT"]), timeout=10) as server:
            if cfg.get("SMTP_USE_TLS", True):
                server.starttls()
            server.login(cfg["SMTP_USERNAME"], cfg["SMTP_PASSWORD"])
            server.send_message(msg)
        return True
    except Exception as exc:
        current_app.logger.warning("SMTP dispatch skipped/failed: %s", exc)
        return False


def record_hod_audit_log(
    actor_id: str,
    actor_role: str,
    action: str,
    target_type: str = None,
    target_id: str = None,
    details: str = None,
):
    """Append an immutable HOD security & decision audit log entry."""
    ip_address = None
    if has_request_context():
        ip_address = (request.remote_addr or "")[:64] or None
    entry = HodAuditLog(
        actor_id=str(actor_id)[:64],
        actor_role=str(actor_role)[:30],
        action=str(action)[:80],
        target_type=str(target_type)[:50] if target_type else None,
        target_id=str(target_id)[:64] if target_id else None,
        ip_address=ip_address,
        details=details,
    )
    db.session.add(entry)
    return entry


def sync_department_mentor_approved_applications(hod: HOD):
    """Explicit forwarding mode: HOD queue only receives Mentor-forwarded applications."""
    return 0


def get_hod_applications(hod: HOD, status_filter: str = None, search_query: str = None):
    """Return ONLY forwarded mentor-approved applications strictly in the HOD's department."""
    query = (
        LeaveApplication.query.join(Student, LeaveApplication.student_id == Student.id)
        .filter(
            Student.department == hod.department,
            or_(
                LeaveApplication.forwarded_to_hod_at.isnot(None),
                LeaveApplication.hod_status.isnot(None),
            ),
            or_(
                LeaveApplication.hod_id == hod.hod_id,
                LeaveApplication.hod_id.is_(None),
            ),
        )
    )

    if status_filter == "Pending":
        query = query.filter(
            LeaveApplication.status == "Approved",
            or_(LeaveApplication.hod_status.is_(None), LeaveApplication.hod_status == "Pending"),
        )
    elif status_filter in {"Approved", "Rejected"}:
        query = query.filter(LeaveApplication.hod_status == status_filter)

    if search_query:
        like_term = f"%{search_query.strip()}%"
        query = query.filter(
            or_(
                LeaveApplication.application_code.ilike(like_term),
                LeaveApplication.leave_type.ilike(like_term),
                Student.full_name.ilike(like_term),
                Student.usn.ilike(like_term),
            )
        )

    return query.order_by(
        LeaveApplication.forwarded_to_hod_at.desc(),
        LeaveApplication.submitted_at.desc(),
    ).all()


def get_hod_dashboard_stats(hod: HOD) -> dict:
    """Compute real-time dashboard card counts strictly for the HOD's department."""
    apps = get_hod_applications(hod)
    total = len(apps)
    pending = sum(1 for a in apps if a.is_hod_pending)
    approved = sum(1 for a in apps if a.hod_status == "Approved")
    rejected = sum(1 for a in apps if a.hod_status == "Rejected")

    return {
        "total": total,
        "pending": pending,
        "approved": approved,
        "rejected": rejected,
        "recent_applications": apps[:8],
    }


def get_hod_application_by_id(hod: HOD, application_id: int):
    """Fetch application and enforce strict department + forwarded-to-HOD access control."""
    application = db.session.get(LeaveApplication, application_id)
    if not application:
        return None, 404
    if not application.student or application.student.department != hod.department:
        return None, 403
    if not application.is_forwarded_to_hod:
        return None, 403
    if application.hod_id and application.hod_id != hod.hod_id:
        return None, 403
    return application, None


def resolve_shared_signed_pdf_path(rel_path: str):
    """Safely resolve a stored Mentor/Final signed PDF inside SHARED_UPLOAD_ROOT."""
    if not rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def save_final_approved_pdf(hod: HOD, application: LeaveApplication) -> str | None:
    """Generate and persist the final dual-signed PDF inside protected SHARED_UPLOAD_ROOT."""
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    target_dir = (shared_root / "signed_letters" / "final").resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_code = "".join(ch for ch in (application.application_code or str(application.id)) if ch.isalnum() or ch in "-_")
    dest_path = (target_dir / f"{safe_code}_final_approved.pdf").resolve()
    if shared_root not in dest_path.parents:
        return None

    pdf_buf = generate_hod_leave_letter_pdf(hod, application, include_hod=True)
    dest_path.write_bytes(pdf_buf.getvalue())
    rel_path = dest_path.relative_to(shared_root).as_posix()
    application.final_signed_pdf_path = rel_path
    return rel_path


def resolve_shared_document_path(document: LeaveDocument):
    """Safely resolve a supporting document from the shared Student Portal upload root."""
    if not document or not document.storage_rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / document.storage_rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def apply_hod_decision(hod: HOD, application: LeaveApplication, action: str, remarks: str = ""):
    """Execute Approve Leave, Reject Leave, or Add Remarks with full history & portal notifications."""
    if not application.student or application.student.department != hod.department:
        return False, "Forbidden: you cannot access applications outside your department.", 403

    if not application.is_forwarded_to_hod:
        return False, "Application must be approved and forwarded by the Mentor before HOD examination.", 403

    cleaned_remarks = (remarks or "").strip()
    now = utcnow()

    if action == "remarks":
        if not cleaned_remarks:
            return False, "Please enter remarks before saving.", 400
        application.hod_id = hod.hod_id
        application.hod_remarks = cleaned_remarks
        if application.hod_status is None:
            application.hod_status = "Pending"
        db.session.add(
            ApplicationStatusHistory(
                application_id=application.id,
                mentor_id=application.mentor_id,
                stage="HOD Remarks",
                previous_status=application.status,
                new_status=application.status,
                remarks=f"HOD Remarks ({hod.full_name} - {hod.hod_id}): {cleaned_remarks}",
                changed_by=f"{hod.full_name} ({hod.hod_id})",
                created_at=now,
            )
        )
        record_hod_audit_log(
            actor_id=hod.hod_id,
            actor_role="hod",
            action="HOD_REMARKS_ADDED",
            target_type="leave_application",
            target_id=application.application_code,
            details=cleaned_remarks,
        )
        return True, f"HOD remarks saved for {application.application_code}.", 200

    if application.hod_status in {"Approved", "Rejected"}:
        return False, f"Application {application.application_code} has already been finalized ({application.hod_status}).", 400

    if action == "approve":
        if not hod.signature_path:
            return False, "Cannot approve: no registered digital signature found for your HOD account.", 400
        if application.mentor and application.mentor.department != hod.department:
            return False, "Forbidden: mentor department mismatch with HOD department.", 403

        dept = Department.get_or_create(hod.department, hod_id=hod.hod_id)
        if dept:
            application.department_id = dept.id
        application.hod_id = hod.hod_id
        application.hod_status = "Approved"
        if cleaned_remarks:
            application.hod_remarks = cleaned_remarks
        application.hod_reviewed_at = now
        # Preserve mentor_signature_path untouched and attach authenticated HOD's registered signature
        application.hod_signature_path = hod.signature_path
        application.status = "Approved"
        application.status_updated_at = now
        save_final_approved_pdf(hod, application)

        HodNotification.query.filter_by(
            hod_id=hod.hod_id, application_id=application.id, is_read=False
        ).update({"is_read": True})

        remark_note = cleaned_remarks or f"Final leave approval granted by HOD {hod.full_name} ({hod.hod_id})."
        db.session.add(
            ApplicationStatusHistory(
                application_id=application.id,
                mentor_id=application.mentor_id,
                stage="HOD Approved",
                previous_status="Sent to HOD",
                new_status="HOD Approved",
                remarks=remark_note,
                changed_by=f"{hod.full_name} ({hod.hod_id})",
                created_at=now,
            )
        )
        db.session.add(
            ApplicationStatusHistory(
                application_id=application.id,
                mentor_id=application.mentor_id,
                stage="Final Signed PDF Available",
                previous_status="HOD Approved",
                new_status="Final Signed PDF Available",
                remarks="Dual-signed leave PDF with Mentor and HOD signatures generated.",
                changed_by=f"{hod.full_name} ({hod.hod_id})",
                created_at=now,
            )
        )
        record_hod_audit_log(
            actor_id=hod.hod_id,
            actor_role="hod",
            action="HOD_APPLICATION_APPROVED",
            target_type="leave_application",
            target_id=application.application_code,
            details=f"Approved by {hod.full_name} ({hod.hod_id}) with dual-signed PDF.",
        )

        # Student Portal notification
        student = application.student
        student_msg = (
            f"Your {application.leave_type} application ({application.start_date.strftime('%d %b %Y')} to "
            f"{application.end_date.strftime('%d %b %Y')}) has received final approval from "
            f"HOD {hod.full_name} ({hod.hod_id}). Your final signed leave PDF is now available for download."
        )
        email_sent = _send_email_if_configured(
            student.college_email,
            f"[Smart Student Leave Portal] Final HOD Approval - {application.application_code}",
            f"Hello {student.full_name} ({student.usn}),\n\n{student_msg}\n",
        )
        db.session.add(
            Notification(
                student_id=student.id,
                application_id=application.id,
                title=f"Application {application.application_code}: Final Approval by HOD",
                message=student_msg,
                mentor_remarks=cleaned_remarks or application.mentor_remarks,
                notification_type="approved",
                is_read=False,
                email_sent=email_sent,
                created_at=now,
            )
        )

        # Mentor Portal notification
        if application.mentor and application.mentor.notify_in_app:
            db.session.add(
                MentorNotification(
                    mentor_id=application.mentor_id,
                    application_id=application.id,
                    student_id=student.id,
                    event_key=f"hod_decision:{application.id}:approved",
                    title=f"HOD Approved: {application.application_code}",
                    message=f"HOD {hod.full_name} ({hod.hod_id}) granted final approval to {student.full_name}'s leave.",
                    notification_type="info",
                    is_read=False,
                    created_at=now,
                )
            )
        return True, f"Application {application.application_code} approved by HOD.", 200

    if action == "reject":
        if not cleaned_remarks:
            return False, "A rejection reason is required when rejecting a leave application.", 400

        prev_mentor_remark = (application.mentor_remarks or "").strip()
        combined_remark = (
            f"{prev_mentor_remark} | HOD Rejected ({hod.hod_id}): {cleaned_remarks}"
            if prev_mentor_remark
            else f"HOD Rejected ({hod.hod_id}): {cleaned_remarks}"
        )

        application.hod_id = hod.hod_id
        application.hod_status = "Rejected"
        application.hod_remarks = cleaned_remarks
        application.hod_reviewed_at = now
        application.hod_signature_path = None
        application.final_signed_pdf_path = None
        application.status = "Rejected"
        application.mentor_remarks = combined_remark
        application.status_updated_at = now
        record_hod_audit_log(
            actor_id=hod.hod_id,
            actor_role="hod",
            action="HOD_APPLICATION_REJECTED",
            target_type="leave_application",
            target_id=application.application_code,
            details=f"Rejected by {hod.full_name} ({hod.hod_id}). Reason: {cleaned_remarks}",
        )

        HodNotification.query.filter_by(
            hod_id=hod.hod_id, application_id=application.id, is_read=False
        ).update({"is_read": True})

        db.session.add(
            ApplicationStatusHistory(
                application_id=application.id,
                mentor_id=application.mentor_id,
                stage="Rejected",
                previous_status="Approved",
                new_status="Rejected",
                remarks=f"HOD Rejected ({hod.hod_id}): {cleaned_remarks}",
                changed_by=f"{hod.full_name} ({hod.hod_id})",
                created_at=now,
            )
        )

        student = application.student
        student_msg = (
            f"Your {application.leave_type} application ({application.start_date.strftime('%d %b %Y')} to "
            f"{application.end_date.strftime('%d %b %Y')}) was rejected by HOD {hod.full_name} ({hod.hod_id}). "
            f"Reason: {cleaned_remarks}"
        )
        email_sent = _send_email_if_configured(
            student.college_email,
            f"[Smart Student Leave Portal] Rejected by HOD - {application.application_code}",
            f"Hello {student.full_name} ({student.usn}),\n\n{student_msg}\n",
        )
        db.session.add(
            Notification(
                student_id=student.id,
                application_id=application.id,
                title=f"Application {application.application_code}: Rejected by HOD",
                message=student_msg,
                mentor_remarks=cleaned_remarks,
                notification_type="rejected",
                is_read=False,
                email_sent=email_sent,
                created_at=now,
            )
        )

        if application.mentor and application.mentor.notify_in_app:
            db.session.add(
                MentorNotification(
                    mentor_id=application.mentor_id,
                    application_id=application.id,
                    student_id=student.id,
                    event_key=f"hod_decision:{application.id}:rejected",
                    title=f"HOD Rejected: {application.application_code}",
                    message=f"HOD {hod.full_name} ({hod.hod_id}) rejected {application.application_code}. Reason: {cleaned_remarks}",
                    notification_type="info",
                    is_read=False,
                    created_at=now,
                )
            )
        return True, f"Application {application.application_code} rejected by HOD.", 200

    return False, "Invalid HOD action specified.", 400


def generate_hod_leave_letter_pdf(hod: HOD, application: LeaveApplication, include_hod: bool = True) -> BytesIO:
    """Render formal leave application PDF; embeds HOD signature ONLY when HOD Approved and include_hod=True."""
    student = application.student
    mentor = application.mentor
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Leave Application - {application.application_code}",
        author=student.full_name,
    )

    navy = colors.HexColor("#0F294A")
    slate = colors.HexColor("#334155")
    muted = colors.HexColor("#64748B")
    light_bg = colors.HexColor("#F1F6FC")
    border = colors.HexColor("#CBD5E1")

    styles = getSampleStyleSheet()
    college_style = ParagraphStyle(
        "CollegeH", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=navy, alignment=TA_CENTER, spaceAfter=2
    )
    sub_style = ParagraphStyle(
        "SubH", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, textColor=muted, alignment=TA_CENTER, spaceAfter=6
    )
    title_style = ParagraphStyle(
        "DocT", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=navy, alignment=TA_CENTER, spaceBefore=6, spaceAfter=10
    )
    body_style = ParagraphStyle(
        "Body", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=colors.HexColor("#1E293B"), alignment=TA_LEFT, spaceAfter=4
    )
    justified_style = ParagraphStyle("Just", parent=body_style, alignment=TA_JUSTIFY)
    bold_style = ParagraphStyle("Bold", parent=body_style, fontName="Helvetica-Bold", textColor=navy)
    right_style = ParagraphStyle("Right", parent=body_style, alignment=TA_RIGHT, fontSize=9, textColor=slate)
    t_label = ParagraphStyle("TLabel", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=navy)
    t_val = ParagraphStyle("TVal", parent=styles["Normal"], fontName="Helvetica", fontSize=9, leading=11.5, textColor=colors.HexColor("#0F172A"))

    app_date_str = application.submitted_at.strftime("%d %B %Y") if application.submitted_at else ""
    from_str = application.start_date.strftime("%d %B %Y")
    to_str = application.end_date.strftime("%d %B %Y")
    date_range = from_str if application.start_date == application.end_date else f"{from_str} to {to_str}"

    story = [
        Paragraph(escape(student.college_name.upper()), college_style),
        Paragraph(f"Department of {escape(student.department)} &bull; Official Leave Record", sub_style),
        HRFlowable(width="100%", thickness=1.5, color=navy, spaceAfter=6),
        Paragraph("STUDENT LEAVE APPLICATION", title_style),
        Paragraph(
            f"<b>Application ID:</b> {escape(application.application_code)} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Date:</b> {escape(app_date_str)}",
            right_style,
        ),
        Spacer(1, 6),
    ]

    summary_table = Table(
        [
            [Paragraph("Student Name", t_label), Paragraph(escape(student.full_name), t_val), Paragraph("USN", t_label), Paragraph(escape(student.usn), t_val)],
            [Paragraph("Department", t_label), Paragraph(escape(student.department), t_val), Paragraph("Semester & Sec", t_label), Paragraph(f"{escape(student.semester)} Sem - Sec {escape(student.section)}", t_val)],
            [Paragraph("Leave Type", t_label), Paragraph(escape(application.leave_type), t_val), Paragraph("Duration", t_label), Paragraph(f"{escape(application.leave_duration)} ({escape(application.formatted_days)})", t_val)],
            [Paragraph("Leave Dates", t_label), Paragraph(escape(date_range), t_val), Paragraph("Final Status", t_label), Paragraph(escape(application.effective_hod_status), t_val)],
        ],
        colWidths=[32 * mm, 55 * mm, 33 * mm, 50 * mm],
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), light_bg),
                ("BACKGROUND", (2, 0), (2, -1), light_bg),
                ("GRID", (0, 0), (-1, -1), 0.6, border),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 6))
    story.append(Paragraph(f"<b>Subject:</b> {escape(application.letter_subject or 'Request for Leave')}", bold_style))
    for para in [p.strip() for p in application.letter_body.split("\n") if p.strip()]:
        story.append(Paragraph(escape(para), justified_style))
    story.append(Paragraph(f"<b>Reason:</b> {escape(application.reason_text)}", justified_style))
    story.append(Spacer(1, 6))

    story.append(
        Paragraph(
            f"Yours sincerely,<br/><b>{escape(student.full_name)}</b> &bull; "
            f"USN: {escape(student.usn)} ({escape(student.semester)} Sem, Sec {escape(student.section)})",
            body_style,
        )
    )
    story.append(Spacer(1, 6))

    mentor_approved_at_str = (
        application.reviewed_at.strftime("%d %B %Y, %I:%M %p")
        if application.reviewed_at
        else "Recorded"
    )
    mentor_dept_str = mentor.department if mentor else student.department
    mentor_name_str = mentor.mentor_name if mentor else application.mentor_id
    mentor_elements = [Paragraph("<b>MENTOR APPROVAL</b>", t_label), Spacer(1, 3)]
    if application.status == "Approved" or application.hod_status in {"Pending", "Approved", "Rejected"}:
        m_sig_rel = application.mentor_signature_path
        m_sig_path = resolve_hod_signature_path(m_sig_rel) if m_sig_rel else None
        if m_sig_path:
            m_sig_img = render_signature_pdf_to_png_bytes(m_sig_path)
            if m_sig_img:
                try:
                    mentor_elements.append(
                        Image(m_sig_img, width=42 * mm, height=16 * mm, kind="proportional", hAlign="LEFT")
                    )
                    mentor_elements.append(Spacer(1, 4))
                except Exception:
                    pass
        mentor_elements.append(
            Paragraph(
                f"<b>Mentor Name:</b> {escape(mentor_name_str)}<br/>"
                f"<b>Mentor ID:</b> {escape(application.mentor_id)}<br/>"
                f"<b>Department:</b> {escape(mentor_dept_str)}<br/>"
                f"<b>Approved Date:</b> {escape(mentor_approved_at_str)}<br/>"
                f"<b>Status:</b> APPROVED",
                t_val,
            )
        )
    else:
        mentor_elements.append(
            Paragraph(
                f"<b>Mentor Name:</b> {escape(mentor_name_str)}<br/>"
                f"<b>Mentor ID:</b> {escape(application.mentor_id)}<br/>"
                f"<b>Department:</b> {escape(mentor_dept_str)}<br/>"
                f"<b>Status:</b> {escape(application.status)}",
                t_val,
            )
        )
    mentor_block = mentor_elements

    # HOD signature block appears ONLY after HOD approval
    if include_hod and application.hod_status == "Approved":
        sig_path = resolve_hod_signature_path(application.hod_signature_path) if application.hod_signature_path else None
        approved_date_str = (
            application.hod_reviewed_at.strftime("%d %B %Y, %I:%M %p")
            if application.hod_reviewed_at
            else "Recorded"
        )
        hod_elements = [Paragraph("<b>HOD APPROVAL</b>", t_label), Spacer(1, 3)]
        if sig_path:
            sig_png = render_signature_pdf_to_png_bytes(sig_path)
            if sig_png:
                try:
                    hod_elements.append(
                        Image(sig_png, width=42 * mm, height=16 * mm, kind="proportional", hAlign="LEFT")
                    )
                    hod_elements.append(Spacer(1, 4))
                except Exception:
                    pass
        hod_elements.append(
            Paragraph(
                f"<b>HOD Name:</b> {escape(hod.full_name)}<br/>"
                f"<b>HOD ID:</b> {escape(hod.hod_id)}<br/>"
                f"<b>Department:</b> {escape(hod.department)}<br/>"
                f"<b>Approved Date:</b> {escape(approved_date_str)}<br/>"
                f"<b>Status:</b> APPROVED",
                t_val,
            )
        )
        hod_block = hod_elements
    else:
        hod_block = [
            Paragraph("<b>HOD APPROVAL</b>", t_label),
            Spacer(1, 3),
            Paragraph(
                f"<b>Department:</b> {escape(hod.department)}<br/>"
                f"<b>Status:</b> {escape(application.effective_hod_status)}",
                t_val,
            ),
        ]

    footer_table = Table([[mentor_block, hod_block]], colWidths=[85 * mm, 85 * mm])
    footer_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("BOX", (0, 0), (-1, -1), 0.6, border),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, border),
            ]
        )
    )
    story.append(footer_table)

    doc.build(story)
    buffer.seek(0)
    return buffer

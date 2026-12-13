"""ReportLab PDF generation service for formal college leave letters."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from flask import current_app, has_app_context
from sqlalchemy.orm import object_session
from backend.models import AttendanceCoordinator, HOD
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _resolve_protected_signature_path(rel_path: str):
    """Safely resolve a Mentor or HOD signature stored in protected backend upload directories."""
    if not rel_path:
        return None
    candidate_roots = []
    if has_app_context():
        for key in (
            "UPLOAD_ROOT",
            "SHARED_UPLOAD_ROOT",
            "MENTOR_UPLOAD_ROOT",
            "HOD_UPLOAD_ROOT",
            "COORDINATOR_UPLOAD_ROOT",
        ):
            val = current_app.config.get(key)
            if val:
                candidate_roots.append(Path(val).resolve())
    workspace_root = Path(__file__).resolve().parents[2]
    for folder in ("mentor-portal", "hod-portal", "attendance-coordinator-portal"):
        candidate_roots.append((workspace_root / folder / "backend" / "uploads").resolve())

    for root in candidate_roots:
        resolved = (root / rel_path).resolve()
        if root in resolved.parents and resolved.is_file():
            return resolved
    return None


def _render_signature_image_bytes(sig_path: Path):
    """Convert PDF/PNG/JPG signature into RGB PNG bytes ready for ReportLab embedding."""
    if not sig_path or not sig_path.is_file():
        return None
    ext = sig_path.suffix.lower().lstrip(".")
    if ext in {"png", "jpg", "jpeg"}:
        try:
            from PIL import Image as PILImage

            with PILImage.open(sig_path) as im:
                if im.mode in {"RGBA", "LA"} or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = PILImage.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb = bg
                else:
                    rgb = im.convert("RGB")
                out = BytesIO()
                rgb.save(out, format="PNG")
                out.seek(0)
                return out
        except Exception:
            return BytesIO(sig_path.read_bytes())
    if ext == "pdf":
        try:
            import pymupdf

            doc = pymupdf.open(str(sig_path))
            if doc.page_count < 1:
                doc.close()
                return None
            pix = doc[0].get_pixmap(dpi=160, alpha=False)
            png_bytes = pix.tobytes("png")
            doc.close()
            return BytesIO(png_bytes)
        except Exception:
            return None
    return None


NAVY = colors.HexColor("#0F294A")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
LIGHT_BG = colors.HexColor("#F1F6FC")
BORDER = colors.HexColor("#CBD5E1")


def resolve_shared_signed_pdf_path(rel_path: str):
    """Safely resolve a stored signed PDF inside the Student Portal UPLOAD_ROOT."""
    if not rel_path:
        return None
    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    resolved = (upload_root / rel_path).resolve()
    if upload_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def generate_leave_letter_pdf(
    student,
    application,
    include_hod: bool = True,
    include_coordinator: bool = True,
) -> BytesIO:
    """Generate a formal A4 college leave letter PDF with Mentor, HOD, and Coordinator signatures."""
    buffer = BytesIO()
    coord_verified = bool(
        include_coordinator
        and getattr(application, "coordinator_status", None) == "Verified"
        and getattr(application, "hod_status", None) == "Approved"
    )
    side_margin = 14 * mm if coord_verified else 16 * mm
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=side_margin,
        rightMargin=side_margin,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Leave Letter - {application.application_code}",
        author=student.full_name,
    )

    styles = getSampleStyleSheet()
    college_style = ParagraphStyle(
        "CollegeHeader",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=17,
        textColor=NAVY,
        alignment=TA_CENTER,
        spaceAfter=1,
    )
    sub_header_style = ParagraphStyle(
        "SubHeader",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=11.5,
        textColor=MUTED,
        alignment=TA_CENTER,
        spaceAfter=4,
    )
    doc_title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=NAVY,
        alignment=TA_CENTER,
        spaceBefore=4,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "LetterBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor("#1E293B"),
        alignment=TA_LEFT,
        spaceAfter=4,
    )
    justified_style = ParagraphStyle(
        "LetterJustified",
        parent=body_style,
        alignment=TA_JUSTIFY,
    )
    bold_style = ParagraphStyle(
        "LetterBold",
        parent=body_style,
        fontName="Helvetica-Bold",
        textColor=NAVY,
    )
    right_style = ParagraphStyle(
        "LetterRight",
        parent=body_style,
        alignment=TA_RIGHT,
        fontSize=9.5,
        textColor=SLATE,
    )
    table_label = ParagraphStyle(
        "TableLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=NAVY,
    )
    table_val = ParagraphStyle(
        "TableVal",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=11.5,
        textColor=colors.HexColor("#0F172A"),
    )

    app_date_str = (
        application.submitted_at.strftime("%d %B %Y")
        if application.submitted_at
        else application.created_at.strftime("%d %B %Y")
    )
    from_date_str = application.start_date.strftime("%d %B %Y")
    to_date_str = application.end_date.strftime("%d %B %Y")
    date_range_str = (
        from_date_str
        if application.start_date == application.end_date
        else f"{from_date_str} to {to_date_str}"
    )
    if application.half_day_session:
        date_range_str += f" ({application.half_day_session} Session)"

    story = [
        Paragraph(escape(student.college_name.upper()), college_style),
        Paragraph(
            f"Department of {escape(student.department)} &bull; Student Leave Management System",
            sub_header_style,
        ),
        HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=6),
        Paragraph("STUDENT LEAVE APPLICATION", doc_title_style),
        Paragraph(
            f"<b>Application ID:</b> {escape(application.application_code)} &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"<b>Date:</b> {escape(app_date_str)}",
            right_style,
        ),
        Spacer(1, 4),
        Paragraph(
            f"<b>To,</b><br/>"
            f"{escape(application.letter_recipient or 'The Class Mentor')},<br/>"
            f"Department of {escape(student.department)},<br/>"
            f"{escape(student.college_name)}.",
            body_style,
        ),
        Spacer(1, 4),
        Paragraph(
            f"<b>Subject:</b> {escape(application.letter_subject or 'Request for Leave')}",
            bold_style,
        ),
        Spacer(1, 6),
    ]

    # Structured student & leave summary table
    final_status_display = (
        "Final Approved (Mentor & HOD Signed)"
        if getattr(application, "is_step2_unlocked", False)
        else (application.workflow_status_label if hasattr(application, "workflow_status_label") else application.status)
    )
    summary_data = [
        [
            Paragraph("Student Name", table_label),
            Paragraph(escape(student.full_name), table_val),
            Paragraph("USN", table_label),
            Paragraph(escape(student.usn), table_val),
        ],
        [
            Paragraph("Department", table_label),
            Paragraph(escape(student.department), table_val),
            Paragraph("Semester & Section", table_label),
            Paragraph(f"{escape(student.semester)} Sem - Sec {escape(student.section)}", table_val),
        ],
        [
            Paragraph("Leave Type", table_label),
            Paragraph(escape(application.leave_type), table_val),
            Paragraph("Duration", table_label),
            Paragraph(
                f"{escape(application.leave_duration)} ({escape(application.formatted_days)})",
                table_val,
            ),
        ],
        [
            Paragraph("Leave Dates", table_label),
            Paragraph(escape(date_range_str), table_val),
            Paragraph("Final Status", table_label),
            Paragraph(escape(final_status_display), table_val),
        ],
    ]

    summary_table = Table(summary_data, colWidths=[32 * mm, 55 * mm, 33 * mm, 50 * mm])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), LIGHT_BG),
                ("BACKGROUND", (2, 0), (2, -1), LIGHT_BG),
                ("GRID", (0, 0), (-1, -1), 0.6, BORDER),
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

    story.append(Paragraph("Respected Sir / Madam,", body_style))

    # Render letter body paragraphs cleanly
    letter_paragraphs = [p.strip() for p in application.letter_body.split("\n") if p.strip()]
    for para in letter_paragraphs:
        story.append(Paragraph(escape(para), justified_style))

    story.append(
        Paragraph(
            f"<b>Stated Reason:</b> {escape(application.reason_text)}",
            justified_style,
        )
    )

    if application.documents:
        doc_names = ", ".join(escape(d.document_category) for d in application.documents)
        story.append(
            Paragraph(
                f"<b>Attached Supporting Documents ({len(application.documents)}):</b> {doc_names}.",
                body_style,
            )
        )

    story.append(
        Paragraph(
            "I assure you that I will catch up on all missed lectures, laboratory sessions, and "
            "academic responsibilities promptly upon my return. I kindly request you to grant me "
            "leave for the mentioned period.",
            justified_style,
        )
    )
    story.append(Spacer(1, 2))
    story.append(Paragraph("Thanking you,", body_style))
    story.append(Spacer(1, 6))

    story.append(
        Paragraph(
            f"Yours sincerely,<br/><b>{escape(student.full_name)}</b> &bull; "
            f"USN: {escape(student.usn)} ({escape(student.semester)} Sem, Sec {escape(student.section)})",
            body_style,
        )
    )
    story.append(Spacer(1, 6))

    # Official Mentor Approval & HOD Approval boxes at the bottom of the application PDF
    mentor_obj = getattr(application, "mentor", None)
    mentor_approved = getattr(application, "mentor_approval_status", application.status) == "Approved"
    mentor_name_str = mentor_obj.mentor_name if mentor_obj else (application.mentor_id or "Class Mentor")
    mentor_dept_str = mentor_obj.department if mentor_obj else student.department

    mentor_elements = [Paragraph("<b>MENTOR APPROVAL</b>", table_label), Spacer(1, 3)]
    if mentor_approved:
        m_sig_rel = getattr(application, "mentor_signature_path", None)
        m_sig_path = _resolve_protected_signature_path(m_sig_rel) if m_sig_rel else None
        if m_sig_path:
            m_img = _render_signature_image_bytes(m_sig_path)
            if m_img:
                try:
                    mentor_elements.append(
                        Image(m_img, width=42 * mm, height=16 * mm, kind="proportional", hAlign="LEFT")
                    )
                    mentor_elements.append(Spacer(1, 4))
                except Exception:
                    pass
        m_time = (
            application.reviewed_at.strftime("%d %b %Y, %I:%M %p")
            if getattr(application, "reviewed_at", None)
            else "Recorded"
        )
        mentor_elements.append(
            Paragraph(
                f"<b>Mentor Name:</b> {escape(mentor_name_str)}<br/>"
                f"<b>Mentor ID:</b> {escape(application.mentor_id or '')}<br/>"
                f"<b>Department:</b> {escape(mentor_dept_str)}<br/>"
                f"<b>Approved Date:</b> {escape(m_time)}<br/>"
                f"<b>Status:</b> APPROVED",
                table_val,
            )
        )
    else:
        mentor_elements.append(
            Paragraph(
                f"<b>Mentor Name:</b> {escape(mentor_name_str)}<br/>"
                f"<b>Mentor ID:</b> {escape(application.mentor_id or '')}<br/>"
                f"<b>Department:</b> {escape(mentor_dept_str)}<br/>"
                f"<b>Status:</b> {escape(application.status)}",
                table_val,
            )
        )

    hod_approved = include_hod and getattr(application, "hod_status", None) == "Approved"
    hod_elements = [Paragraph("<b>HOD APPROVAL</b>", table_label), Spacer(1, 3)]
    if hod_approved:
        h_sig_rel = getattr(application, "hod_signature_path", None)
        h_sig_path = _resolve_protected_signature_path(h_sig_rel) if h_sig_rel else None
        if h_sig_path:
            h_img = _render_signature_image_bytes(h_sig_path)
            if h_img:
                try:
                    hod_elements.append(
                        Image(h_img, width=42 * mm, height=16 * mm, kind="proportional", hAlign="LEFT")
                    )
                    hod_elements.append(Spacer(1, 4))
                except Exception:
                    pass
        hod_name = None
        if getattr(application, "hod_id", None):
            sess = object_session(application)
            if sess is not None:
                hod_rec = sess.query(HOD).filter_by(hod_id=application.hod_id).first()
                hod_name = hod_rec.full_name if hod_rec else None
        h_time = (
            application.hod_reviewed_at.strftime("%d %b %Y, %I:%M %p")
            if getattr(application, "hod_reviewed_at", None)
            else "Recorded"
        )
        hod_elements.append(
            Paragraph(
                f"<b>HOD Name:</b> {escape(hod_name or application.hod_id or 'Department HOD')}<br/>"
                f"<b>HOD ID:</b> {escape(application.hod_id or '')}<br/>"
                f"<b>Department:</b> {escape(student.department)}<br/>"
                f"<b>Approved Date:</b> {escape(h_time)}<br/>"
                f"<b>Status:</b> APPROVED",
                table_val,
            )
        )
    else:
        hod_elements.append(
            Paragraph(
                f"<b>Department:</b> {escape(student.department)}<br/>"
                f"<b>Status:</b> {escape(getattr(application, 'hod_approval_status', 'Pending'))}",
                table_val,
            )
        )

    # Verified Step 2 certificates summary (shown when Attendance Coordinator verified)
    if coord_verified and getattr(application, "certificates", None):
        story.append(Spacer(1, 3))
        story.append(Paragraph("<b>VERIFIED STEP 2 CERTIFICATES</b>", table_label))
        story.append(Spacer(1, 2))
        cert_rows = [[
            Paragraph("Event Name", table_label),
            Paragraph("Category", table_label),
            Paragraph("Event Date", table_label),
            Paragraph("Status", table_label),
        ]]
        for cert in application.certificates[:4]:
            cert_rows.append([
                Paragraph(escape(cert.event_name), table_val),
                Paragraph(escape(cert.certificate_category), table_val),
                Paragraph(cert.event_date.strftime("%d %b %Y"), table_val),
                Paragraph(escape(getattr(cert, "verification_status", "Verified")), table_val),
            ])
        cert_table = Table(cert_rows, colWidths=[60 * mm, 48 * mm, 30 * mm, 44 * mm])
        cert_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), LIGHT_BG),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ])
        )
        story.append(cert_table)
        story.append(Spacer(1, 4))

    if coord_verified:
        coord_elements = [Paragraph("<b>ATTENDANCE COORDINATOR</b>", table_label), Spacer(1, 3)]
        c_sig_rel = getattr(application, "coordinator_signature_path", None)
        c_sig_path = _resolve_protected_signature_path(c_sig_rel) if c_sig_rel else None
        if c_sig_path:
            c_img = _render_signature_image_bytes(c_sig_path)
            if c_img:
                try:
                    coord_elements.append(
                        Image(c_img, width=36 * mm, height=13 * mm, kind="proportional", hAlign="LEFT")
                    )
                    coord_elements.append(Spacer(1, 3))
                except Exception:
                    pass
        coord_name = None
        if getattr(application, "coordinator_id", None):
            sess = object_session(application)
            if sess is not None:
                c_rec = sess.query(AttendanceCoordinator).filter_by(coordinator_id=application.coordinator_id).first()
                coord_name = c_rec.full_name if c_rec else None
        c_time = (
            application.coordinator_reviewed_at.strftime("%d %b %Y, %I:%M %p")
            if getattr(application, "coordinator_reviewed_at", None)
            else "Recorded"
        )
        coord_elements.append(
            Paragraph(
                f"<b>Coordinator Name:</b> {escape(coord_name or application.coordinator_id or 'Attendance Coordinator')}<br/>"
                f"<b>Coordinator ID:</b> {escape(application.coordinator_id or '')}<br/>"
                f"<b>Department:</b> {escape(student.department)}<br/>"
                f"<b>Approved Date:</b> {escape(c_time)}<br/>"
                f"<b>Status:</b> VERIFIED",
                table_val,
            )
        )
        sig_table = Table(
            [[mentor_elements, hod_elements, coord_elements]],
            colWidths=[60.6 * mm, 60.7 * mm, 60.7 * mm],
        )
    else:
        sig_table = Table(
            [[mentor_elements, hod_elements]],
            colWidths=[85 * mm, 85 * mm],
        )
    sig_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, BORDER),
            ]
        )
    )
    story.append(sig_table)

    doc.build(story)
    buffer.seek(0)
    return buffer

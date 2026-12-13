"""Mentor dashboard analytics, student management, Excel export, PDF preview, and leave review service."""

from datetime import date
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from flask import current_app
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func

from backend.models import (
    ApplicationStatusHistory,
    Department,
    HOD,
    HodNotification,
    LeaveApplication,
    LeaveDocument,
    Mentor,
    MentorNotification,
    Notification,
    Student,
    db,
)
from backend.services.audit_service import record_audit_log
from backend.services.notification_service import (
    create_mentor_notification,
    notify_student_status_update,
    send_email_if_configured,
    utcnow,
)
from backend.services.signature_service import render_signature_image_bytes, resolve_signature_path

MENTOR_ALLOWED_STATUSES = {"Under Review", "Approved", "Rejected", "Resubmission Required"}


def get_mentor_dashboard_stats(mentor: Mentor) -> dict:
    """Compute real-time dashboard statistics, monthly trends, and student activity from shared DB."""
    today = date.today()
    students_q = Student.query.filter_by(mentor_id=mentor.mentor_id)
    apps_q = LeaveApplication.query.filter_by(mentor_id=mentor.mentor_id)

    total_students = students_q.count()
    total_apps = apps_q.count()
    pending_apps = apps_q.filter_by(status="Pending").count()
    under_review_apps = apps_q.filter_by(status="Under Review").count()
    approved_apps = apps_q.filter_by(status="Approved").count()
    ready_for_hod_apps = apps_q.filter(
        LeaveApplication.status == "Approved",
        LeaveApplication.forwarded_to_hod_at.is_(None),
        LeaveApplication.hod_status.is_(None),
    ).count()
    sent_to_hod_apps = apps_q.filter(
        LeaveApplication.status == "Approved",
        LeaveApplication.forwarded_to_hod_at.isnot(None),
    ).count()
    rejected_apps = apps_q.filter_by(status="Rejected").count()
    resubmission_apps = apps_q.filter_by(status="Resubmission Required").count()
    cancelled_apps = apps_q.filter_by(status="Cancelled").count()

    # Monthly application stats over last 6 months
    month_labels = []
    month_counts = []
    month_approved_counts = []
    for offset in range(5, -1, -1):
        ref_year = today.year
        ref_month = today.month - offset
        while ref_month <= 0:
            ref_month += 12
            ref_year -= 1
        month_start = date(ref_year, ref_month, 1)
        if ref_month == 12:
            next_month = date(ref_year + 1, 1, 1)
        else:
            next_month = date(ref_year, ref_month + 1, 1)

        total_m = (
            db.session.query(func.count(LeaveApplication.id))
            .filter(
                LeaveApplication.mentor_id == mentor.mentor_id,
                LeaveApplication.submitted_at >= month_start,
                LeaveApplication.submitted_at < next_month,
            )
            .scalar()
            or 0
        )
        approved_m = (
            db.session.query(func.count(LeaveApplication.id))
            .filter(
                LeaveApplication.mentor_id == mentor.mentor_id,
                LeaveApplication.status == "Approved",
                LeaveApplication.submitted_at >= month_start,
                LeaveApplication.submitted_at < next_month,
            )
            .scalar()
            or 0
        )
        month_labels.append(month_start.strftime("%b %Y"))
        month_counts.append(int(total_m))
        month_approved_counts.append(int(approved_m))

    # Student activity overview (assigned students with leave counts)
    assigned_students = students_q.order_by(Student.full_name.asc()).all()
    student_activity = []
    for st in assigned_students:
        st_apps = LeaveApplication.query.filter_by(student_id=st.id, mentor_id=mentor.mentor_id).all()
        approved_days = sum(float(a.total_days) for a in st_apps if a.status == "Approved")
        pending_for_st = sum(1 for a in st_apps if a.status in {"Pending", "Under Review"})
        latest_app = max(st_apps, key=lambda a: a.submitted_at) if st_apps else None
        student_activity.append(
            {
                "student": st,
                "total_applications": len(st_apps),
                "pending_count": pending_for_st,
                "approved_days": approved_days,
                "latest_application": latest_app,
            }
        )
    student_activity.sort(key=lambda row: (row["pending_count"], row["total_applications"]), reverse=True)

    return {
        "total_students": total_students,
        "total_applications": total_apps,
        "pending": pending_apps,
        "under_review": under_review_apps,
        "pending_actionable": pending_apps + under_review_apps,
        "approved": approved_apps,
        "ready_for_hod": ready_for_hod_apps,
        "sent_to_hod": sent_to_hod_apps,
        "rejected": rejected_apps,
        "resubmission": resubmission_apps,
        "cancelled": cancelled_apps,
        "chart_data": {
            "month_labels": month_labels,
            "month_counts": month_counts,
            "month_approved_counts": month_approved_counts,
            "status_labels": ["Pending", "Under Review", "Approved", "Rejected", "Resubmission", "Cancelled"],
            "status_counts": [
                pending_apps,
                under_review_apps,
                approved_apps,
                rejected_apps,
                resubmission_apps,
                cancelled_apps,
            ],
        },
        "student_activity": student_activity[:8],
    }


def get_assigned_students(mentor: Mentor, search_query: str = "", department: str = "", semester: str = ""):
    """Return strictly students assigned to the authenticated mentor with optional filters."""
    query = Student.query.filter_by(mentor_id=mentor.mentor_id)
    if search_query:
        like_term = f"%{search_query.strip()}%"
        query = query.filter(
            (Student.full_name.ilike(like_term)) | (Student.usn.ilike(like_term))
        )
    if department:
        query = query.filter_by(department=department.strip())
    if semester:
        query = query.filter_by(semester=semester.strip())

    students = query.order_by(Student.full_name.asc()).all()
    results = []
    for st in students:
        st_apps = LeaveApplication.query.filter_by(student_id=st.id, mentor_id=mentor.mentor_id).all()
        results.append(
            {
                "student": st,
                "total_apps": len(st_apps),
                "approved_apps": sum(1 for a in st_apps if a.status == "Approved"),
                "pending_apps": sum(1 for a in st_apps if a.status in {"Pending", "Under Review"}),
                "rejected_apps": sum(1 for a in st_apps if a.status == "Rejected"),
            }
        )
    return results


def export_students_excel(mentor: Mentor, student_rows: list) -> BytesIO:
    """Export assigned students list to a formatted Excel (.xlsx) workbook."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Assigned Students"

    ws.merge_cells("A1:J1")
    ws["A1"] = f"Assigned Students Roster - {mentor.mentor_name} ({mentor.mentor_id})"
    ws["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F294A")
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    headers = [
        "USN",
        "Student Name",
        "Department",
        "Semester",
        "Section",
        "Academic Year",
        "College Email",
        "Mobile Number",
        "Total Leave Apps",
        "Approved Apps",
    ]
    header_fill = PatternFill(start_color="0F294A", end_color="0F294A", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")

    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=3, column=col_idx, value=text)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 20

    for row_idx, item in enumerate(student_rows, start=4):
        st = item["student"]
        values = [
            st.usn,
            st.full_name,
            st.department,
            st.semester,
            st.section,
            st.academic_year,
            st.college_email,
            st.mobile_number,
            item["total_apps"],
            item["approved_apps"],
        ]
        for col_idx, val in enumerate(values, start=1):
            ws.cell(row=row_idx, column=col_idx, value=val)

    widths = [16, 24, 34, 11, 10, 14, 28, 15, 16, 15]
    for col_idx, width in enumerate(widths, start=1):
        col_letter = ws.cell(row=3, column=col_idx).column_letter
        ws.column_dimensions[col_letter].width = width

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def get_mentor_applications(mentor: Mentor, status_filter: str = None, search_query: str = None):
    """Return leave applications assigned strictly to the authenticated mentor."""
    query = LeaveApplication.query.filter_by(mentor_id=mentor.mentor_id)
    if status_filter:
        if status_filter == "pending_queue":
            query = query.filter(LeaveApplication.status.in_(["Pending", "Under Review"]))
        elif status_filter == "ready_for_hod":
            query = query.filter(
                LeaveApplication.status == "Approved",
                LeaveApplication.forwarded_to_hod_at.is_(None),
                LeaveApplication.hod_status.is_(None),
            )
        elif status_filter == "sent_to_hod":
            query = query.filter(
                LeaveApplication.status == "Approved",
                LeaveApplication.forwarded_to_hod_at.isnot(None),
            )
        else:
            query = query.filter_by(status=status_filter)

    if search_query:
        like_term = f"%{search_query.strip()}%"
        query = query.join(Student, LeaveApplication.student_id == Student.id).filter(
            (LeaveApplication.application_code.ilike(like_term))
            | (LeaveApplication.leave_type.ilike(like_term))
            | (Student.full_name.ilike(like_term))
            | (Student.usn.ilike(like_term))
        )

    return query.order_by(LeaveApplication.submitted_at.desc()).all()


def get_mentor_application_by_id(mentor: Mentor, application_id: int):
    """Fetch application and strictly enforce mentor_id ownership."""
    application = db.session.get(LeaveApplication, application_id)
    if not application:
        return None, 404
    if application.mentor_id != mentor.mentor_id:
        return None, 403
    return application, None


def resolve_shared_document_path(document: LeaveDocument):
    """Safely resolve a student supporting document from the shared Student Portal upload root."""
    if not document or not document.storage_rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / document.storage_rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def resolve_shared_signed_pdf_path(rel_path: str):
    """Safely resolve a stored signed PDF inside SHARED_UPLOAD_ROOT."""
    if not rel_path:
        return None
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    resolved = (shared_root / rel_path).resolve()
    if shared_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def save_mentor_signed_pdf(application: LeaveApplication) -> str | None:
    """Generate and persist the Mentor-signed PDF inside protected SHARED_UPLOAD_ROOT."""
    shared_root = Path(current_app.config["SHARED_UPLOAD_ROOT"]).resolve()
    target_dir = (shared_root / "signed_letters" / "mentor").resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_code = "".join(ch for ch in (application.application_code or str(application.id)) if ch.isalnum() or ch in "-_")
    dest_path = (target_dir / f"{safe_code}_mentor_signed.pdf").resolve()
    if shared_root not in dest_path.parents:
        return None

    pdf_buf = generate_leave_letter_pdf(application, include_hod=False)
    dest_path.write_bytes(pdf_buf.getvalue())
    rel_path = dest_path.relative_to(shared_root).as_posix()
    application.mentor_signed_pdf_path = rel_path
    return rel_path


def update_application_status_by_mentor(
    mentor: Mentor,
    application: LeaveApplication,
    new_status: str,
    remarks: str = "",
):
    """Validate ownership & transition, update DB status, record history, notify student, and audit log."""
    if application.mentor_id != mentor.mentor_id:
        return False, "Forbidden: application is not assigned to this mentor.", 403

    if new_status not in MENTOR_ALLOWED_STATUSES:
        return (
            False,
            f"Invalid status '{new_status}'. Allowed: {', '.join(sorted(MENTOR_ALLOWED_STATUSES))}.",
            400,
        )

    if application.status == "Cancelled":
        return False, "Cancelled applications cannot be modified.", 400

    if application.is_forwarded_to_hod:
        return False, "Applications already sent to HOD cannot be modified by the mentor.", 400

    if new_status == "Approved" and not mentor.signature_path:
        return False, "Cannot approve: no registered digital signature found for your mentor account.", 400

    cleaned_remarks = (remarks or "").strip()
    if new_status == "Rejected" and not cleaned_remarks:
        return False, "Rejection remarks are mandatory when rejecting a leave application.", 400
    if new_status == "Resubmission Required" and not cleaned_remarks:
        return False, "Please specify what additional documents or details are required.", 400

    previous_status = application.status
    now = utcnow()
    application.status = new_status
    if cleaned_remarks:
        application.mentor_remarks = cleaned_remarks
    application.reviewed_at = now
    application.status_updated_at = now

    if new_status == "Approved":
        # Fetch and attach ONLY the authenticated mentor's registered signature; wait for explicit Send to HOD
        application.mentor_signature_path = mentor.signature_path
        application.hod_id = None
        application.hod_status = None
        application.forwarded_to_hod_at = None
        application.forwarded_by_mentor_id = None
        application.hod_reviewed_at = None
        application.hod_signature_path = None
        application.final_signed_pdf_path = None
        if application.student:
            dept = Department.get_or_create(application.student.department)
            if dept:
                application.department_id = dept.id
        save_mentor_signed_pdf(application)
    else:
        application.mentor_signature_path = None
        application.mentor_signed_pdf_path = None

    stage_name = "Mentor Reviewing" if new_status == "Under Review" else new_status
    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            mentor_id=mentor.mentor_id,
            stage=stage_name,
            previous_status=previous_status,
            new_status=new_status,
            remarks=cleaned_remarks or f"Status updated from {previous_status} to {new_status}.",
            changed_by=f"{mentor.mentor_name} ({mentor.mentor_id})",
            created_at=now,
        )
    )

    notify_student_status_update(
        student=application.student,
        application=application,
        mentor=mentor,
        new_status=new_status,
        mentor_remarks=cleaned_remarks or None,
    )

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action=f"APPLICATION_{new_status.upper().replace(' ', '_')}",
        target_type="leave_application",
        target_id=application.application_code,
        details=(
            f"{mentor.mentor_name} ({mentor.mentor_id}) changed {application.application_code} "
            f"from '{previous_status}' to '{new_status}'. Remarks: {cleaned_remarks or 'None'}"
        ),
    )
    msg = (
        f"Application {application.application_code} approved with your digital signature. Click 'Send to HOD' to forward it."
        if new_status == "Approved"
        else f"Application {application.application_code} updated to '{new_status}'."
    )
    return True, msg, 200


def forward_application_to_hod(mentor: Mentor, application: LeaveApplication):
    """Forward a mentor-approved application and its mentor-signed PDF to the matching Department HOD."""
    if application.mentor_id != mentor.mentor_id:
        return False, "Forbidden: application is not assigned to this mentor.", 403

    if application.status != "Approved" or not application.mentor_signature_path:
        return False, "Only mentor-approved applications with a mentor signature can be sent to the HOD.", 400

    if application.is_forwarded_to_hod:
        return False, f"Application {application.application_code} has already been sent to the HOD.", 400

    student = application.student
    if not student or (mentor.department and student.department != mentor.department):
        return (
            False,
            "Forbidden: mentor department does not match the student's department. Cannot send to an unrelated department's HOD.",
            403,
        )

    dept_hod = HOD.query.filter_by(department=student.department, status="active").first()
    if not dept_hod or dept_hod.department != mentor.department:
        return (
            False,
            f"No active HOD account found for department '{student.department}'. Ask your department HOD to register first.",
            400,
        )

    now = utcnow()
    dept = Department.get_or_create(student.department, hod_id=dept_hod.hod_id)
    if dept:
        application.department_id = dept.id

    # Ensure Mentor-signed PDF is generated and saved on disk
    if not application.mentor_signed_pdf_path or not resolve_shared_signed_pdf_path(application.mentor_signed_pdf_path):
        save_mentor_signed_pdf(application)

    application.hod_id = dept_hod.hod_id
    application.hod_status = "Pending"
    application.forwarded_to_hod_at = now
    application.forwarded_by_mentor_id = mentor.mentor_id
    application.status_updated_at = now

    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            mentor_id=mentor.mentor_id,
            stage="Sent to HOD",
            previous_status="Approved",
            new_status="Sent to HOD",
            remarks=(
                f"Mentor-signed PDF forwarded to Department HOD {dept_hod.full_name} ({dept_hod.hod_id}). "
                "HOD Approval Pending."
            ),
            changed_by=f"{mentor.mentor_name} ({mentor.mentor_id})",
            created_at=now,
        )
    )

    event_key = f"mentor_approved:{application.id}"
    if not HodNotification.query.filter_by(hod_id=dept_hod.hod_id, event_key=event_key).first():
        hod_msg = (
            f"Mentor {mentor.mentor_name} ({mentor.mentor_id}) approved and forwarded "
            f"{student.full_name} ({student.usn})'s {application.leave_type} application "
            f"({application.start_date.strftime('%d %b %Y')} to {application.end_date.strftime('%d %b %Y')}) "
            f"with the mentor-signed PDF."
        )
        hod_email_sent = send_email_if_configured(
            dept_hod.email,
            f"[HOD Leave Portal] Sent to HOD - {application.application_code}",
            f"Hello {dept_hod.full_name} ({dept_hod.hod_id}),\n\n{hod_msg}\n",
        )
        db.session.add(
            HodNotification(
                hod_id=dept_hod.hod_id,
                application_id=application.id,
                student_id=student.id,
                event_key=event_key,
                title=f"Sent to HOD: {application.application_code}",
                message=hod_msg,
                notification_type="info",
                is_read=False,
                email_sent=hod_email_sent,
                created_at=now,
            )
        )

    # Notify student that application is Sent to HOD -> HOD Approval Pending
    student_msg = (
        f"Your mentor {mentor.mentor_name} ({mentor.mentor_id}) forwarded application "
        f"{application.application_code} with the Mentor-signed PDF to HOD {dept_hod.full_name} ({dept_hod.hod_id}). "
        "Status: Sent to HOD (HOD Approval Pending)."
    )
    student_email_sent = send_email_if_configured(
        student.college_email,
        f"[Smart Student Leave Portal] Sent to HOD - {application.application_code}",
        f"Hello {student.full_name} ({student.usn}),\n\n{student_msg}\n",
    )
    db.session.add(
        Notification(
            student_id=student.id,
            application_id=application.id,
            title=f"Application {application.application_code}: Sent to HOD",
            message=student_msg,
            mentor_remarks=application.mentor_remarks,
            notification_type="info",
            is_read=False,
            email_sent=student_email_sent,
            created_at=now,
        )
    )

    create_mentor_notification(
        mentor=mentor,
        application=application,
        student=student,
        event_key=f"hod_forwarded:{application.id}",
        title=f"Sent to HOD: {application.application_code}",
        message=f"Application {application.application_code} has been forwarded to {dept_hod.full_name} ({dept_hod.hod_id}).",
        notification_type="info",
        send_email=False,
    )

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="APPLICATION_SENT_TO_HOD",
        target_type="leave_application",
        target_id=application.application_code,
        details=(
            f"Mentor {mentor.mentor_id} forwarded {application.application_code} "
            f"with Mentor-signed PDF to HOD {dept_hod.hod_id} ({student.department})."
        ),
    )
    return True, f"Application {application.application_code} sent to HOD {dept_hod.full_name} ({dept_hod.hod_id}).", 200


def generate_leave_letter_pdf(application: LeaveApplication, include_hod: bool = True) -> BytesIO:
    """Render a formal A4 PDF of the student leave application with Mentor/HOD signature blocks."""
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
        title=f"Leave Letter - {application.application_code}",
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
    if application.half_day_session:
        date_range += f" ({application.half_day_session} Session)"

    story = [
        Paragraph(escape(student.college_name.upper()), college_style),
        Paragraph(f"Department of {escape(student.department)} &bull; Student Leave Management System", sub_style),
        HRFlowable(width="100%", thickness=1.5, color=navy, spaceAfter=6),
        Paragraph("STUDENT LEAVE APPLICATION", title_style),
        Paragraph(
            f"<b>Application ID:</b> {escape(application.application_code)} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Date:</b> {escape(app_date_str)}",
            right_style,
        ),
        Spacer(1, 4),
        Paragraph(
            f"<b>To,</b><br/>{escape(application.letter_recipient or 'The Class Mentor')},<br/>"
            f"Department of {escape(student.department)},<br/>{escape(student.college_name)}.",
            body_style,
        ),
        Spacer(1, 4),
        Paragraph(f"<b>Subject:</b> {escape(application.letter_subject or 'Request for Leave')}", bold_style),
        Spacer(1, 6),
    ]

    summary_table = Table(
        [
            [Paragraph("Student Name", t_label), Paragraph(escape(student.full_name), t_val), Paragraph("USN", t_label), Paragraph(escape(student.usn), t_val)],
            [Paragraph("Department", t_label), Paragraph(escape(student.department), t_val), Paragraph("Semester & Section", t_label), Paragraph(f"{escape(student.semester)} Sem - Sec {escape(student.section)}", t_val)],
            [Paragraph("Leave Type", t_label), Paragraph(escape(application.leave_type), t_val), Paragraph("Duration", t_label), Paragraph(f"{escape(application.leave_duration)} ({escape(application.formatted_days)})", t_val)],
            [Paragraph("Leave Dates", t_label), Paragraph(escape(date_range), t_val), Paragraph("Application Status", t_label), Paragraph(escape(application.status), t_val)],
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
    story.append(Paragraph("Respected Sir / Madam,", body_style))

    for para in [p.strip() for p in application.letter_body.split("\n") if p.strip()]:
        story.append(Paragraph(escape(para), justified_style))

    story.append(Paragraph(f"<b>Stated Reason:</b> {escape(application.reason_text)}", justified_style))
    story.append(Spacer(1, 4))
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

    mentor_dept_str = mentor.department if mentor else student.department
    mentor_name_str = mentor.mentor_name if mentor else application.mentor_id
    mentor_elements = [Paragraph("<b>MENTOR APPROVAL</b>", t_label), Spacer(1, 3)]
    if application.status == "Approved":
        m_sig_rel = application.mentor_signature_path
        m_sig_path = resolve_signature_path(m_sig_rel) if m_sig_rel else None
        if m_sig_path:
            m_img = render_signature_image_bytes(m_sig_path)
            if m_img:
                try:
                    mentor_elements.append(
                        Image(m_img, width=42 * mm, height=16 * mm, kind="proportional", hAlign="LEFT")
                    )
                    mentor_elements.append(Spacer(1, 4))
                except Exception:
                    pass
        m_time = application.reviewed_at.strftime("%d %b %Y, %I:%M %p") if application.reviewed_at else "Recorded"
        mentor_elements.append(
            Paragraph(
                f"<b>Mentor Name:</b> {escape(mentor_name_str)}<br/>"
                f"<b>Mentor ID:</b> {escape(application.mentor_id)}<br/>"
                f"<b>Department:</b> {escape(mentor_dept_str)}<br/>"
                f"<b>Approved Date:</b> {escape(m_time)}<br/>"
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

    hod_elements = [Paragraph("<b>HOD APPROVAL</b>", t_label), Spacer(1, 3)]
    if include_hod and application.hod_status == "Approved":
        h_sig_path = resolve_signature_path(application.hod_signature_path, peer_portal_folder="hod-portal") if application.hod_signature_path else None
        if h_sig_path:
            h_img = render_signature_image_bytes(h_sig_path)
            if h_img:
                try:
                    hod_elements.append(
                        Image(h_img, width=42 * mm, height=16 * mm, kind="proportional", hAlign="LEFT")
                    )
                    hod_elements.append(Spacer(1, 4))
                except Exception:
                    pass
        hod_rec = HOD.query.filter_by(hod_id=application.hod_id).first() if application.hod_id else None
        h_time = application.hod_reviewed_at.strftime("%d %b %Y, %I:%M %p") if application.hod_reviewed_at else "Recorded"
        hod_elements.append(
            Paragraph(
                f"<b>HOD Name:</b> {escape(hod_rec.full_name if hod_rec else (application.hod_id or 'Department HOD'))}<br/>"
                f"<b>HOD ID:</b> {escape(application.hod_id or '')}<br/>"
                f"<b>Department:</b> {escape(student.department)}<br/>"
                f"<b>Approved Date:</b> {escape(h_time)}<br/>"
                f"<b>Status:</b> APPROVED",
                t_val,
            )
        )
    else:
        hod_elements.append(
            Paragraph(
                f"<b>Department:</b> {escape(student.department)}<br/>"
                f"<b>Status:</b> {escape(application.hod_status or 'Pending')}",
                t_val,
            )
        )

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
                ("BOX", (0, 0), (-1, -1), 0.6, border),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, border),
            ]
        )
    )
    story.append(sig_table)
    doc.build(story)
    buffer.seek(0)
    return buffer

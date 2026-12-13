"""Leave application business logic, validation, and status tracking service."""

from datetime import date, datetime, timezone
from decimal import Decimal

from backend.models import (
    ApplicationStatusHistory,
    Department,
    HOD,
    HodNotification,
    LeaveApplication,
    Mentor,
    MentorNotification,
    db,
)
from backend.services.notification_service import (
    notify_application_cancelled,
    notify_application_submitted,
)

LEAVE_TYPES = [
    "Medical / Sick Leave",
    "Technical Event / Hackathon",
    "Workshop / Seminar",
    "Other Academic Events",
    "Personal Reasons",
]

LEGACY_LEAVE_TYPES = {
    "Medical Leave",
    "Personal Leave",
    "Family Function",
    "Emergency Leave",
    "Hackathon / Competition",
    "Sports Event",
    "Other",
}

ALLOWED_LEAVE_TYPES = set(LEAVE_TYPES) | LEGACY_LEAVE_TYPES

LEAVE_DURATIONS = [
    "Full Day",
    "Half Day",
    "Multiple Days",
    "Permission for Late Arrival",
    "Early Departure",
]

HALF_DAY_SESSIONS = ["Morning", "Afternoon"]

PREDEFINED_REASONS = [
    {
        "label": "Medical Illness / Fever / Recovery",
        "sentence": (
            "I am writing to inform you that I am currently unwell due to medical reasons "
            "and have been advised by the doctor to take rest and avoid attending classes during this period."
        ),
    },
    {
        "label": "Doctor Appointment / Diagnostic Checkup",
        "sentence": (
            "I have a scheduled medical consultation and diagnostic appointment that coincides with "
            "my academic schedule, requiring me to remain absent from classes."
        ),
    },
    {
        "label": "Urgent Family Responsibility / Function",
        "sentence": (
            "I need to attend an important family function / responsibility in my hometown, "
            "for which my presence is required by my family."
        ),
    },
    {
        "label": "Inter-College Hackathon / Technical Competition",
        "sentence": (
            "I have been selected to represent our department and institution at an inter-college "
            "hackathon / technical competition and seek academic leave for active participation."
        ),
    },
    {
        "label": "Technical Workshop / Seminar / Conference",
        "sentence": (
            "I am participating in an accredited technical workshop / seminar to enhance my domain "
            "knowledge and skills, and kindly request leave for the scheduled dates."
        ),
    },
    {
        "label": "University / State-Level Sports Event",
        "sentence": (
            "I have been selected to participate in an official inter-collegiate sports tournament "
            "and request permission to be excused from regular classes during the event."
        ),
    },
    {
        "label": "Family / Personal Emergency",
        "sentence": (
            "Due to an unforeseen personal/family emergency that requires my immediate attention, "
            "I will not be able to attend classes on the requested date(s)."
        ),
    },
    {
        "label": "Other Valid Academic or Personal Reason",
        "sentence": (
            "I kindly request leave for the specified duration due to unavoidable personal commitments, "
            "and I will ensure all missed coursework is completed on time."
        ),
    },
]


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def generate_application_code() -> str:
    """Generate a readable, unique application code such as LV-2026-0001."""
    year = datetime.now().year
    prefix = f"LV-{year}-"
    last_app = (
        LeaveApplication.query.filter(LeaveApplication.application_code.like(f"{prefix}%"))
        .order_by(LeaveApplication.id.desc())
        .first()
    )
    next_seq = 1
    if last_app and last_app.application_code.startswith(prefix):
        try:
            next_seq = int(last_app.application_code.replace(prefix, "")) + 1
        except ValueError:
            next_seq = (last_app.id or 0) + 1
    return f"{prefix}{next_seq:04d}"


def calculate_leave_days(leave_duration: str, start_date: date, end_date: date, half_day_session: str):
    """Validate dates and compute total leave days cleanly."""
    if end_date < start_date:
        return None, None, "End date cannot be earlier than the start date."

    span_days = (end_date - start_date).days + 1
    if span_days > 180:
        return None, None, "Leave duration cannot exceed 180 days in a single application."

    if leave_duration == "Half Day":
        if start_date != end_date:
            return None, None, "For a Half Day leave, start date and end date must be the same."
        if half_day_session not in HALF_DAY_SESSIONS:
            return None, None, "Please select a Half Day session (Morning or Afternoon)."
        return end_date, Decimal("0.5"), None

    if leave_duration in {"Permission for Late Arrival", "Early Departure"}:
        if start_date != end_date:
            return None, None, f"For {leave_duration}, start date and end date must be the same."
        return end_date, Decimal("0.5"), None

    if leave_duration == "Full Day":
        if start_date != end_date:
            return None, None, "For a Full Day leave, start date and end date must match (choose Multiple Days for longer leave)."
        return end_date, Decimal("1.0"), None

    # Multiple Days
    if span_days < 2:
        return None, None, "For Multiple Days leave, please select an end date at least one day after the start date."
    return end_date, Decimal(f"{span_days}.0"), None


def build_default_letter_body(
    student,
    leave_type: str,
    leave_duration: str,
    start_date: date,
    end_date: date,
    total_days: Decimal,
    reason_text: str,
    half_day_session: str = None,
) -> str:
    """Compose a formal default request paragraph that the student can customize."""
    from_str = start_date.strftime("%d %B %Y")
    to_str = end_date.strftime("%d %B %Y")
    date_phrase = (
        f"on {from_str}"
        if start_date == end_date
        else f"from {from_str} to {to_str}"
    )
    if half_day_session:
        date_phrase += f" ({half_day_session} session)"

    days_num = float(total_days)
    days_label = f"{int(days_num)} day(s)" if days_num.is_integer() else f"{days_num:.1f} day"

    return (
        f"I am {student.full_name} (USN: {student.usn}), a student of {student.semester} Semester, "
        f"Section {student.section} in the Department of {student.department}. "
        f"I am writing to formally request {leave_type} ({leave_duration}) {date_phrase} "
        f"for a total of {days_label}.\n\n"
        f"{reason_text.strip()}"
    )


def validate_and_create_leave_application(student, form_data: dict):
    """Validate leave form submission, persist LeaveApplication & status history."""
    leave_type = (form_data.get("leave_type") or "").strip()
    leave_duration = (form_data.get("leave_duration") or "").strip()
    start_raw = (form_data.get("start_date") or "").strip()
    end_raw = (form_data.get("end_date") or "").strip()
    half_day_session = (form_data.get("half_day_session") or "").strip() or None
    predefined_reason = (form_data.get("predefined_reason") or "").strip() or None
    reason_text = (form_data.get("reason_text") or "").strip()
    letter_subject = (form_data.get("letter_subject") or "").strip() or "Request for Leave"
    letter_recipient = (form_data.get("letter_recipient") or "").strip() or "The Class Mentor"
    letter_body = (form_data.get("letter_body") or "").strip()

    errors = []
    # Always resolve assigned mentor from authenticated student's DB record (ignore client-supplied mentor_id)
    assigned_mentor = db.session.get(Mentor, student.mentor_id) if student.mentor_id else None
    if not assigned_mentor:
        errors.append("No valid Mentor ID is assigned to your student profile. Contact your administrator.")
    if leave_type not in ALLOWED_LEAVE_TYPES:
        errors.append("Please select a valid Leave Type.")
    if leave_duration not in LEAVE_DURATIONS:
        errors.append("Please select a valid Leave Duration.")
    if not reason_text or len(reason_text) < 10:
        errors.append("Please provide a detailed reason for your leave (at least 10 characters).")

    try:
        start_date = date.fromisoformat(start_raw)
    except ValueError:
        start_date = None
        errors.append("Please select a valid Leave Start Date.")

    try:
        end_date = date.fromisoformat(end_raw) if end_raw else start_date
    except ValueError:
        end_date = None
        errors.append("Please select a valid Leave End Date.")

    total_days = None
    if start_date and end_date and leave_duration in LEAVE_DURATIONS:
        if leave_duration != "Half Day":
            half_day_session = None
        end_date, total_days, date_err = calculate_leave_days(
            leave_duration, start_date, end_date, half_day_session
        )
        if date_err:
            errors.append(date_err)

    if errors:
        return None, errors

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

    now = utcnow()
    dept = Department.get_or_create(student.department)
    dept_hod = HOD.query.filter_by(department=student.department, status="active").first()
    if dept and dept_hod and not dept.hod_id:
        dept.hod_id = dept_hod.hod_id

    application = LeaveApplication(
        application_code=generate_application_code(),
        student_id=student.id,
        mentor_id=assigned_mentor.mentor_id,
        department_id=dept.id if dept else None,
        leave_type=leave_type,
        leave_duration=leave_duration,
        start_date=start_date,
        end_date=end_date,
        total_days=total_days,
        half_day_session=half_day_session,
        predefined_reason=predefined_reason,
        reason_text=reason_text,
        letter_recipient=letter_recipient[:150],
        letter_subject=letter_subject[:255],
        letter_body=letter_body,
        status="Pending",
        submitted_at=now,
        status_updated_at=now,
    )
    db.session.add(application)
    db.session.flush()

    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            stage="Application Created",
            remarks="Student created and validated the leave request.",
            changed_by=student.full_name,
            created_at=now,
        )
    )
    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            stage="Application Submitted",
            remarks=f"Routed automatically to assigned Mentor {assigned_mentor.mentor_name} ({assigned_mentor.mentor_id}).",
            changed_by=student.full_name,
            created_at=now,
        )
    )

    notify_application_submitted(student, application)
    if getattr(assigned_mentor, "notify_in_app", True):
        db.session.add(
            MentorNotification(
                mentor_id=assigned_mentor.mentor_id,
                application_id=application.id,
                student_id=student.id,
                event_key=f"app_new:{application.id}",
                title=f"New Leave Application: {application.application_code}",
                message=(
                    f"{student.full_name} ({student.usn}) submitted a {application.leave_type} "
                    f"request ({application.start_date.strftime('%d %b %Y')} to {application.end_date.strftime('%d %b %Y')})."
                ),
                notification_type="info",
                is_read=False,
                created_at=now,
            )
        )
    return application, []


def cancel_pending_application(application: LeaveApplication, student):
    """Cancel an application only if it belongs to the student and is currently Pending."""
    if application.student_id != student.id:
        return False, "Unauthorized access to application."
    if application.status != "Pending":
        return False, "Only Pending applications can be cancelled."

    now = utcnow()
    application.status = "Cancelled"
    application.status_updated_at = now
    application.mentor_remarks = application.mentor_remarks or "Cancelled by student before mentor decision."

    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            stage="Cancelled",
            remarks="Application cancelled by student while status was Pending.",
            changed_by=student.full_name,
            created_at=now,
        )
    )
    notify_application_cancelled(student, application)
    return True, "Leave application cancelled successfully."


def get_tracking_timeline(application: LeaveApplication):
    """Build the multi-stage visual tracking timeline covering Student -> Mentor -> HOD -> Final PDF."""
    history_map = {h.stage: h for h in application.status_history}
    created_entry = history_map.get("Application Created")
    submitted_entry = history_map.get("Application Submitted")
    sent_hod_entry = history_map.get("Sent to HOD")

    final_stage_name = "Approved / Rejected"
    final_entry = None
    for candidate in ("Approved", "Rejected", "Resubmission Required", "Cancelled"):
        if candidate in history_map:
            final_stage_name = candidate
            final_entry = history_map[candidate]
            break

    is_finalized = application.status in {"Approved", "Rejected", "Cancelled"}
    is_resubmit = application.status == "Resubmission Required"
    is_forwarded = application.is_forwarded_to_hod
    mentor_label = (
        f"{application.mentor.mentor_name} ({application.mentor_id})"
        if getattr(application, "mentor", None)
        else application.mentor_id
    )

    steps = [
        {
            "step": 1,
            "title": "Submitted by Student",
            "subtitle": f"Application Created & Application Submitted to {mentor_label}",
            "state": "completed" if (submitted_entry or created_entry) else "pending",
            "timestamp": submitted_entry.created_at if submitted_entry else application.submitted_at,
            "remarks": (created_entry.remarks if created_entry else None),
        },
        {
            "step": 2,
            "title": (
                "Mentor Approved"
                if application.mentor_approval_status == "Approved"
                else (
                    f"Mentor {final_stage_name}"
                    if (application.status in {"Rejected", "Cancelled", "Resubmission Required"})
                    else "Mentor Approval Pending"
                )
            ),
            "subtitle": (
                f"Signed by {mentor_label}"
                if application.mentor_approval_status == "Approved"
                else (
                    f"Decision: {application.status}"
                    if (is_finalized or is_resubmit)
                    else (
                        f"Mentor Reviewing: Under review by {mentor_label}"
                        if application.status == "Under Review"
                        else f"Mentor Reviewing: Awaiting decision by {mentor_label}"
                    )
                )
            ),
            "state": (
                "completed"
                if application.mentor_approval_status == "Approved"
                else (
                    "rejected"
                    if application.status in {"Rejected", "Cancelled"}
                    else "active"
                )
            ),
            "timestamp": final_entry.created_at if final_entry else application.reviewed_at,
            "remarks": application.mentor_remarks,
        },
        {
            "step": 3,
            "title": "Sent to HOD",
            "subtitle": (
                f"Forwarded with Mentor-signed PDF to {application.hod_id or 'Department HOD'}"
                if is_forwarded
                else (
                    "Ready for Mentor to forward to Department HOD"
                    if application.mentor_approval_status == "Approved"
                    else "Locked until Mentor approves"
                )
            ),
            "state": (
                "completed"
                if is_forwarded
                else ("active" if application.mentor_approval_status == "Approved" else "pending")
            ),
            "timestamp": sent_hod_entry.created_at if sent_hod_entry else application.forwarded_to_hod_at,
            "remarks": sent_hod_entry.remarks if sent_hod_entry else None,
        },
        {
            "step": 4,
            "title": (
                "HOD Approved"
                if application.hod_approval_status == "Approved"
                else (
                    "HOD Rejected"
                    if application.hod_approval_status == "Rejected"
                    else ("HOD Approval Pending" if is_forwarded else "Department HOD Approval")
                )
            ),
            "subtitle": (
                f"Approved by HOD ({application.hod_id})"
                if application.hod_approval_status == "Approved"
                else (
                    f"Rejected by HOD ({application.hod_id})"
                    if application.hod_approval_status == "Rejected"
                    else (
                        f"Awaiting final approval from {application.hod_id or 'Department HOD'}"
                        if is_forwarded
                        else "Locked until Sent to HOD"
                    )
                )
            ),
            "state": (
                "completed"
                if application.hod_approval_status == "Approved"
                else (
                    "rejected"
                    if application.hod_approval_status == "Rejected"
                    else ("active" if is_forwarded else "pending")
                )
            ),
            "timestamp": application.hod_reviewed_at,
            "remarks": application.hod_remarks,
        },
        {
            "step": 5,
            "title": "Final Signed PDF Available",
            "subtitle": (
                "Dual-signed PDF (Mentor + HOD) ready for download"
                if application.is_step2_unlocked
                else "Available after both Mentor & HOD approve"
            ),
            "state": "completed" if application.is_step2_unlocked else "pending",
            "timestamp": application.hod_reviewed_at if application.is_step2_unlocked else None,
            "remarks": None,
        },
        {
            "step": 6,
            "title": "Step 2 Certificate Upload",
            "subtitle": (
                f"{len(application.certificates)} certificate(s) uploaded"
                if application.certificates
                else (
                    "Unlocked — ready to upload event certificate"
                    if application.is_step2_unlocked
                    else "Locked until both Mentor and HOD approve"
                )
            ),
            "state": (
                "completed"
                if application.certificates
                else ("active" if application.is_step2_unlocked else "pending")
            ),
            "timestamp": application.certificates[0].uploaded_at if application.certificates else None,
            "remarks": None,
        },
        {
            "step": 7,
            "title": (
                "Attendance Coordinator Verified"
                if application.is_coordinator_verified
                else (
                    "Coordinator Rejected"
                    if application.coordinator_status == "Rejected"
                    else "Attendance Coordinator Verification"
                )
            ),
            "subtitle": (
                f"Verified & signed by {application.coordinator_id}"
                if application.is_coordinator_verified
                else (
                    f"Rejected by {application.coordinator_id}"
                    if application.coordinator_status == "Rejected"
                    else (
                        "Awaiting Attendance Coordinator certificate verification"
                        if application.certificates
                        else "Locked until Step 2 certificates are uploaded"
                    )
                )
            ),
            "state": (
                "completed"
                if application.is_coordinator_verified
                else (
                    "rejected"
                    if application.coordinator_status == "Rejected"
                    else ("active" if application.certificates else "pending")
                )
            ),
            "timestamp": application.coordinator_reviewed_at,
            "remarks": application.coordinator_remarks,
        },
    ]
    return steps

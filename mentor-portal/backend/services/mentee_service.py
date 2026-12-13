"""My Mentees service: single add, edit, search, duplicate USN enforcement, and CSV/Excel bulk import."""

import csv
import io
import os
import re

from flask import current_app
from openpyxl import load_workbook

from backend.models import Mentor, Student, db
from backend.services.audit_service import record_audit_log
from backend.services.auth_service import DEPARTMENTS, EMAIL_PATTERN, MOBILE_PATTERN, hash_password

USN_PATTERN = re.compile(r"^[A-Za-z0-9]{5,25}$")
SEMESTERS = ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th"]
SEMESTER_ALIASES = {
    "1": "1st",
    "1ST": "1st",
    "I": "1st",
    "2": "2nd",
    "2ND": "2nd",
    "II": "2nd",
    "3": "3rd",
    "3RD": "3rd",
    "III": "3rd",
    "4": "4th",
    "4TH": "4th",
    "IV": "4th",
    "5": "5th",
    "5TH": "5th",
    "V": "5th",
    "6": "6th",
    "6TH": "6th",
    "VI": "6th",
    "7": "7th",
    "7TH": "7th",
    "VII": "7th",
    "8": "8th",
    "8TH": "8th",
    "VIII": "8th",
}
SECTIONS = ["A", "B", "C", "D"]
ACADEMIC_YEARS = ["2024-25", "2025-26", "2026-27", "2027-28"]


def normalize_semester(raw_sem: str) -> str:
    val = (raw_sem or "").strip()
    if not val:
        return ""
    if val in SEMESTERS:
        return val
    return SEMESTER_ALIASES.get(val.upper(), val)


def normalize_mobile(raw_mobile: str) -> str:
    cleaned = re.sub(r"[\s\-+]", "", (raw_mobile or "").strip())
    if cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]
    return cleaned


def validate_mentee_payload(
    mentor: Mentor,
    payload: dict,
    existing_student: Student = None,
):
    """Validate mentee form/import fields and enforce global duplicate USN + single-mentor rules."""
    errors = []

    full_name = (payload.get("full_name") or payload.get("student_name") or "").strip()
    usn = (payload.get("usn") or "").strip().upper()
    mobile_number = normalize_mobile(payload.get("mobile_number") or payload.get("mobile") or "")
    department = (payload.get("department") or "").strip()
    semester = normalize_semester(payload.get("semester") or "")
    section = (payload.get("section") or (existing_student.section if existing_student else "A") or "A").strip().upper()
    academic_year = (
        payload.get("academic_year")
        or (existing_student.academic_year if existing_student else "2025-26")
        or "2025-26"
    ).strip()

    raw_email = (payload.get("college_email") or payload.get("email") or "").strip().lower()
    if not raw_email:
        if existing_student:
            college_email = existing_student.college_email
            email_verified = existing_student.email_verified
        else:
            college_email = f"{usn.lower()}@mentee.mitm.edu" if usn else ""
            email_verified = False
    else:
        college_email = raw_email
        email_verified = True if existing_student and existing_student.email_verified else True

    if len(full_name) < 3 or len(full_name) > 120:
        errors.append("Student name must be between 3 and 120 characters.")
    if not USN_PATTERN.match(usn):
        errors.append("USN must be 5-25 alphanumeric characters (e.g., 4SF23CS001).")
    if not MOBILE_PATTERN.match(mobile_number):
        errors.append("Mobile number must be a valid 10-digit Indian mobile number.")
    if not department or department not in DEPARTMENTS:
        errors.append("Please select a valid department.")
    if not semester or semester not in SEMESTERS:
        errors.append("Please select a valid semester (1st to 8th).")
    if section not in SECTIONS:
        section = "A"
    if academic_year not in ACADEMIC_YEARS:
        academic_year = "2025-26"
    if raw_email and not EMAIL_PATTERN.match(raw_email):
        errors.append("Please enter a valid college email address.")

    if usn:
        dup_usn = Student.query.filter_by(usn=usn).first()
        if dup_usn and (not existing_student or dup_usn.id != existing_student.id):
            if dup_usn.mentor_id == mentor.mentor_id:
                errors.append(f"USN '{usn}' is already registered in your My Mentees list.")
            else:
                errors.append(
                    f"USN '{usn}' is already assigned to another mentor. Each student can have only one active assigned mentor."
                )

    if college_email:
        dup_email = Student.query.filter_by(college_email=college_email).first()
        if dup_email and (not existing_student or dup_email.id != existing_student.id):
            errors.append(f"College email '{college_email}' is already registered.")

    cleaned = {
        "full_name": full_name,
        "usn": usn,
        "mobile_number": mobile_number,
        "department": department,
        "semester": semester,
        "section": section,
        "academic_year": academic_year,
        "college_email": college_email,
        "email_verified": email_verified,
    }
    return errors, cleaned


def add_mentee(mentor: Mentor, payload: dict):
    """Create a new student record linked permanently to the logged-in mentor."""
    errors, cleaned = validate_mentee_payload(mentor, payload)
    if errors:
        return None, errors

    raw_password = (payload.get("password") or "").strip() or f"{cleaned['usn']}@123"
    college_name = current_app.config.get("COLLEGE_NAME", "Maharaja Institute of Technology Mysuru")

    student = Student(
        full_name=cleaned["full_name"],
        usn=cleaned["usn"],
        department=cleaned["department"],
        semester=cleaned["semester"],
        section=cleaned["section"],
        academic_year=cleaned["academic_year"],
        college_name=college_name,
        college_email=cleaned["college_email"],
        email_verified=cleaned["email_verified"],
        mobile_number=cleaned["mobile_number"],
        mentor_id=mentor.mentor_id,
        password_hash=hash_password(raw_password),
        role="student",
        is_active=True,
    )
    db.session.add(student)
    db.session.flush()

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTEE_ADDED",
        target_type="student",
        target_id=student.usn,
        details=f"Added mentee {student.full_name} ({student.usn}) under Mentor {mentor.mentor_id}.",
    )
    return student, []


def update_mentee(mentor: Mentor, student_id: int, payload: dict):
    """Update details of a student strictly owned by the logged-in mentor."""
    student = db.session.get(Student, student_id)
    if not student:
        return None, "Student not found.", 404
    if student.mentor_id != mentor.mentor_id:
        return None, "Forbidden: you can only edit students assigned to you.", 403

    errors, cleaned = validate_mentee_payload(mentor, payload, existing_student=student)
    if errors:
        return None, errors[0], 400

    old_usn = student.usn
    student.full_name = cleaned["full_name"]
    student.usn = cleaned["usn"]
    student.mobile_number = cleaned["mobile_number"]
    student.department = cleaned["department"]
    student.semester = cleaned["semester"]
    student.section = cleaned["section"]
    student.academic_year = cleaned["academic_year"]
    if (payload.get("college_email") or payload.get("email") or "").strip():
        student.college_email = cleaned["college_email"]

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTEE_UPDATED",
        target_type="student",
        target_id=student.usn,
        details=f"Updated mentee details (USN: {old_usn} -> {student.usn}) by {mentor.mentor_id}.",
    )
    return student, f"Updated student details for {student.full_name} ({student.usn}).", 200


def _map_row_headers(headers: list[str]) -> dict:
    """Normalize CSV/Excel column headers to canonical mentee keys."""
    mapping = {}
    for idx, raw in enumerate(headers):
        key = re.sub(r"[^a-z0-9]+", "_", (str(raw or "")).strip().lower()).strip("_")
        if key in {"student_name", "full_name", "name"}:
            mapping["full_name"] = idx
        elif key in {"usn", "student_usn", "university_seat_number"}:
            mapping["usn"] = idx
        elif key in {"mobile_number", "mobile", "phone", "phone_number", "contact"}:
            mapping["mobile_number"] = idx
        elif key in {"department", "dept", "branch"}:
            mapping["department"] = idx
        elif key in {"semester", "sem"}:
            mapping["semester"] = idx
        elif key in {"section", "sec"}:
            mapping["section"] = idx
        elif key in {"academic_year", "year", "ay"}:
            mapping["academic_year"] = idx
        elif key in {"college_email", "email"}:
            mapping["college_email"] = idx
    return mapping


def bulk_import_mentees(mentor: Mentor, file_storage):
    """Parse an uploaded CSV or XLSX roster file and import valid non-duplicate mentees."""
    if not file_storage or not file_storage.filename or not file_storage.filename.strip():
        return None, "Please select a CSV or Excel (.xlsx) file to import."

    ext = os.path.splitext(file_storage.filename)[1].lower().strip()
    if ext not in {".csv", ".xlsx"}:
        return None, "Unsupported file format. Upload a .csv or .xlsx file."

    raw_bytes = file_storage.read()
    if not raw_bytes:
        return None, "Uploaded import file is empty."

    rows = []
    try:
        if ext == ".csv":
            text_stream = io.StringIO(raw_bytes.decode("utf-8-sig", errors="replace"))
            rows = list(csv.reader(text_stream))
        else:
            wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            ws = wb.active
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
    except Exception as exc:
        return None, f"Could not read import file: {exc}"

    if len(rows) < 2:
        return None, "Import file must contain a header row and at least one student row."

    col_map = _map_row_headers(rows[0])
    required_cols = {"full_name", "usn", "mobile_number", "department", "semester"}
    missing = [col.replace("_", " ").title() for col in sorted(required_cols) if col not in col_map]
    if missing:
        return None, f"Missing required column(s): {', '.join(missing)}."

    created = []
    skipped_errors = []
    seen_in_file = set()

    for row_num, raw_row in enumerate(rows[1:], start=2):
        if not raw_row or all(v is None or str(v).strip() == "" for v in raw_row):
            continue

        def _cell(key: str) -> str:
            idx = col_map.get(key)
            if idx is None or idx >= len(raw_row) or raw_row[idx] is None:
                return ""
            val = raw_row[idx]
            if isinstance(val, float) and val.is_integer():
                return str(int(val))
            return str(val).strip()

        usn_preview = _cell("usn").upper()
        if usn_preview and usn_preview in seen_in_file:
            skipped_errors.append(f"Row {row_num} ({usn_preview}): Duplicate USN inside uploaded file.")
            continue

        payload = {
            "full_name": _cell("full_name"),
            "usn": usn_preview,
            "mobile_number": _cell("mobile_number"),
            "department": _cell("department"),
            "semester": _cell("semester"),
            "section": _cell("section") or "A",
            "academic_year": _cell("academic_year") or "2025-26",
            "college_email": _cell("college_email"),
        }

        student, errs = add_mentee(mentor, payload)
        if errs:
            skipped_errors.append(f"Row {row_num} ({usn_preview or 'N/A'}): {errs[0]}")
            continue

        seen_in_file.add(student.usn)
        created.append(student)

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTEES_BULK_IMPORTED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details=f"Imported {len(created)} mentee(s); skipped {len(skipped_errors)} row(s).",
    )

    return {
        "created_count": len(created),
        "skipped_count": len(skipped_errors),
        "created_usns": [s.usn for s in created],
        "errors": skipped_errors,
    }, None


def build_mentee_import_template_csv() -> io.BytesIO:
    """Return a ready-to-fill CSV template for My Mentees bulk import."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Student Name", "USN", "Mobile Number", "Department", "Semester"])
    writer.writerow(["Aarav Sharma", "4SF23CS001", "9876543210", "Computer Science & Engineering", "5th"])
    writer.writerow(["Diya Shetty", "4SF23CS002", "9876543211", "Computer Science & Engineering", "5th"])
    out = io.BytesIO(buf.getvalue().encode("utf-8"))
    out.seek(0)
    return out

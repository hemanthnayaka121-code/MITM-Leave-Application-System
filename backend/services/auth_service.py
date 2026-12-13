"""Authentication, password hashing, token, and session protection service."""

import re
from functools import wraps

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from backend.models import Mentor, MentorReassignmentLog, Student, db

USN_PATTERN = re.compile(r"^[A-Za-z0-9]{5,25}$")
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MOBILE_PATTERN = re.compile(r"^[6-9]\d{9}$")

DEPARTMENTS = [
    "Computer Science & Engineering",
    "Information Science & Engineering",
    "Artificial Intelligence & Machine Learning",
    "Electronics & Communication Engineering",
    "Computer & Engineering",
    "Electrical & Electronics Engineering",
    "Mechanical Engineering",
    "Civil Engineering",
    "Robotics & Automation",
]

SEMESTERS = ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th"]
SECTIONS = ["A", "B", "C", "D"]
ACADEMIC_YEARS = ["2024-25", "2025-26", "2026-27", "2027-28"]


def hash_password(raw_password: str) -> str:
    """Hash a plaintext password using Werkzeug's PBKDF2/scrypt implementation."""
    return generate_password_hash(raw_password)


def verify_password(password_hash: str, raw_password: str) -> bool:
    """Verify a plaintext password against its stored hash."""
    if not password_hash or not raw_password:
        return False
    return check_password_hash(password_hash, raw_password)


def validate_password_strength(password: str):
    """Validate password complexity rules."""
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "Password must contain at least one letter and one number."
    return None


def verify_mentor_id(raw_mentor_id: str):
    """Validate that a Mentor ID exists and has an active account."""
    mentor_id = (raw_mentor_id or "").strip().upper()
    if not mentor_id:
        return None, "Mentor ID is required."

    mentor = db.session.get(Mentor, mentor_id)
    if not mentor:
        return None, f"Mentor ID '{mentor_id}' was not found. Please enter a valid Mentor ID."
    if mentor.status != "active":
        return None, f"Mentor '{mentor.mentor_name}' ({mentor.mentor_id}) is currently inactive and cannot accept new students."
    return mentor, None


def reassign_student_mentor(student: Student, new_mentor_id: str, authorized_by: str, reason: str):
    """Authorized reassignment of a student's permanently linked Mentor ID with audit logging."""
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < 5:
        return False, "A valid reassignment reason (at least 5 characters) is required.", 400

    new_mentor, err = verify_mentor_id(new_mentor_id)
    if err:
        return False, err, 400

    if new_mentor.mentor_id == student.mentor_id:
        return False, f"Student is already assigned to Mentor {new_mentor.mentor_id}.", 400

    old_mentor_id = student.mentor_id
    student.mentor_id = new_mentor.mentor_id

    db.session.add(
        MentorReassignmentLog(
            student_id=student.id,
            old_mentor_id=old_mentor_id,
            new_mentor_id=new_mentor.mentor_id,
            authorized_by=authorized_by,
            reason=cleaned_reason,
        )
    )
    return True, f"Student {student.usn} reassigned from {old_mentor_id} to {new_mentor.mentor_id}.", 200


def lookup_mentee_by_usn(raw_usn: str):
    """Look up a mentor-created student record by USN and return its mentor mapping."""
    usn = (raw_usn or "").strip().upper()
    if not USN_PATTERN.match(usn):
        return None, "Please enter a valid USN (5-25 alphanumeric characters).", 400

    student = Student.query.filter_by(usn=usn).first()
    if not student:
        return None, "Your student record is not available. Please contact your assigned mentor.", 404

    if student.email_verified:
        return (
            student,
            f"An active student account for USN '{usn}' is already registered. Please sign in instead.",
            409,
        )

    mentor = db.session.get(Mentor, student.mentor_id)
    if not mentor or mentor.status != "active":
        return None, "Your assigned mentor account is currently inactive. Please contact your department.", 400

    return student, None, 200


def validate_registration_data(form_data: dict, require_confirmation: bool = False):
    """Validate registration/activation payload against mentor-created mentee records."""
    errors = []

    usn = (form_data.get("usn") or "").strip().upper()
    section = (form_data.get("section") or "").strip().upper()
    academic_year = (form_data.get("academic_year") or "2026-27").strip()
    college_email = (form_data.get("college_email") or "").strip().lower()
    mobile_number = re.sub(r"[\s\-+]", "", (form_data.get("mobile_number") or "").strip())
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    mentor_id_raw = (form_data.get("mentor_id") or "").strip().upper()
    password = form_data.get("password") or ""
    confirm_password = form_data.get("confirm_password") or ""
    confirmed = str(form_data.get("confirm_details") or "").strip().lower() in {"1", "true", "on", "yes"}

    if not USN_PATTERN.match(usn):
        errors.append("USN must be 5-25 alphanumeric characters (e.g., 4SF23CS001).")

    existing_student = Student.query.filter_by(usn=usn).first() if usn else None
    mentor = None

    if existing_student:
        full_name = existing_student.full_name
        department = existing_student.department
        semester = existing_student.semester
        if existing_student.email_verified:
            errors.append(f"A student account with USN '{usn}' is already registered.")
        else:
            mentor = db.session.get(Mentor, existing_student.mentor_id)
            if not mentor or mentor.status != "active":
                errors.append("Your assigned mentor account is currently inactive.")
            if MOBILE_PATTERN.match(mobile_number) and existing_student.mobile_number != mobile_number:
                errors.append("Entered mobile number does not match your mentor-registered student record.")
            if require_confirmation and not confirmed:
                errors.append("Please confirm your fetched student details and assigned mentor.")
    else:
        full_name = (form_data.get("full_name") or form_data.get("student_name") or "").strip()
        department = (form_data.get("department") or "").strip()
        semester = (form_data.get("semester") or "").strip()
        if mentor_id_raw:
            if len(full_name) < 3 or len(full_name) > 120:
                errors.append("Full name must be between 3 and 120 characters.")
            if not department:
                errors.append("Please select your department.")
            if not semester:
                errors.append("Please select your semester.")
            mentor, mentor_err = verify_mentor_id(mentor_id_raw)
            if mentor_err:
                errors.append(mentor_err)
        else:
            errors.append("Your student record is not available. Please contact your assigned mentor.")

    if not section:
        errors.append("Please select your section.")
    if not academic_year:
        errors.append("Please select your academic year.")
    if not EMAIL_PATTERN.match(college_email):
        errors.append("Please enter a valid college email address.")
    if not MOBILE_PATTERN.match(mobile_number):
        errors.append("Mobile number must be a valid 10-digit Indian mobile number.")

    pw_error = validate_password_strength(password)
    if pw_error:
        errors.append(pw_error)
    if password != confirm_password:
        errors.append("Password and confirm password do not match.")

    if college_email:
        dup_email = Student.query.filter_by(college_email=college_email).first()
        if dup_email and (not existing_student or dup_email.id != existing_student.id):
            errors.append(f"A student account with email '{college_email}' is already registered.")

    cleaned = {
        "existing_student": existing_student,
        "full_name": full_name,
        "usn": usn,
        "department": department,
        "semester": semester,
        "section": section,
        "academic_year": academic_year,
        "college_email": college_email,
        "mobile_number": mobile_number,
        "mentor_id": existing_student.mentor_id if existing_student else (mentor.mentor_id if mentor else mentor_id_raw),
        "mentor": mentor,
        "password": password,
    }
    return errors, cleaned


def create_or_activate_student_account(cleaned: dict) -> Student:
    """Create a new student or activate an existing mentor-added My Mentees record."""
    existing = cleaned.get("existing_student")
    if existing is not None:
        # Preserve mentor-assigned identity & mentor_id; student only activates credentials & academic section/year.
        existing.section = cleaned["section"]
        existing.academic_year = cleaned["academic_year"]
        existing.college_email = cleaned["college_email"]
        existing.password_hash = hash_password(cleaned["password"])
        existing.email_verified = True
        existing.is_active = True
        return existing

    student = Student(
        full_name=cleaned["full_name"],
        usn=cleaned["usn"],
        department=cleaned["department"],
        semester=cleaned["semester"],
        section=cleaned["section"],
        academic_year=cleaned["academic_year"],
        college_name=current_app.config["COLLEGE_NAME"],
        college_email=cleaned["college_email"],
        mobile_number=cleaned["mobile_number"],
        mentor_id=cleaned["mentor_id"],
        password_hash=hash_password(cleaned["password"]),
        email_verified=True,
        role="student",
    )
    db.session.add(student)
    return student


def _get_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"])


def generate_timed_token(payload: dict, salt: str) -> str:
    """Create a signed, expiring token."""
    return _get_serializer().dumps(payload, salt=salt)


def verify_timed_token(token: str, salt: str, max_age: int = 1800):
    """Verify a signed token and return its payload or None."""
    try:
        return _get_serializer().loads(token, salt=salt, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None


def login_student_session(student: Student):
    """Establish an authenticated student session."""
    session.clear()
    g.pop("csrf_token", None)
    session.permanent = True
    session["user_id"] = student.id
    session["role"] = student.role
    session["usn"] = student.usn
    session["full_name"] = student.full_name


def logout_student_session():
    """Clear the authenticated session."""
    session.clear()
    g.pop("csrf_token", None)


def get_authenticated_student():
    """Load the active Student from session, or None."""
    user_id = session.get("user_id")
    role = session.get("role")
    if not user_id or role != "student":
        return None
    student = Student.query.filter_by(id=user_id, is_active=True, role="student").first()
    return student


def student_required(view_func):
    """Protect student portal routes from unauthenticated or wrong-role access."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user_id = session.get("user_id")
        role = session.get("role")
        if not user_id:
            flash("Please sign in with your student credentials to continue.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        if role != "student":
            abort(403)
        student = Student.query.filter_by(id=user_id, is_active=True, role="student").first()
        if not student:
            session.clear()
            flash("Your session has expired or is invalid. Please sign in again.", "warning")
            return redirect(url_for("auth.login"))
        g.current_student = student
        return view_func(*args, **kwargs)

    return wrapped


def api_student_required(view_func):
    """Protect student REST API endpoints with JSON 401/403 responses."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user_id = session.get("user_id")
        role = session.get("role")
        if not user_id:
            return jsonify({"error": "Authentication required. Please sign in as a student."}), 401
        if role != "student":
            return jsonify({"error": "Forbidden. Student role required."}), 403
        student = Student.query.filter_by(id=user_id, is_active=True, role="student").first()
        if not student:
            session.clear()
            return jsonify({"error": "Invalid or expired student session."}), 401
        g.current_student = student
        return view_func(*args, **kwargs)

    return wrapped

"""HOD registration, department HOD ID generation, and authentication service."""

import re
from datetime import datetime, timezone

from flask import current_app, g, session
from werkzeug.security import check_password_hash, generate_password_hash

from backend.models import HOD, Department, Mentor, db
from backend.services.signature_service import (
    save_hod_registration_signature_pdf,
    validate_signature_pdf,
)

EMP_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-_]{3,35}$")
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MOBILE_PATTERN = re.compile(r"^[6-9]\d{9}$")

DEPARTMENT_CODES = {
    "Computer Science & Engineering": "CSE",
    "Information Science & Engineering": "ISE",
    "Artificial Intelligence & Machine Learning": "AIML",
    "Electronics & Communication Engineering": "ECE",
    "Computer & Engineering": "CE",
    "Electrical & Electronics Engineering": "EEE",
    "Mechanical Engineering": "ME",
    "Civil Engineering": "CV",
    "Robotics & Automation": "RA",
}

DEPARTMENTS = list(DEPARTMENT_CODES.keys())


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_password(raw_password: str) -> str:
    return generate_password_hash(raw_password)


def verify_password(password_hash: str, raw_password: str) -> bool:
    if not password_hash or not raw_password:
        return False
    return check_password_hash(password_hash, raw_password)


def generate_department_hod_id(department: str) -> str:
    """Generate a unique, deterministic department HOD ID such as MITM-HOD-CSE."""
    prefix = (current_app.config.get("HOD_ID_PREFIX", "MITM-HOD") or "MITM-HOD").strip().upper()
    code = DEPARTMENT_CODES.get(department)
    if not code:
        words = [w for w in re.split(r"[^A-Za-z0-9]+", department) if w and w.lower() not in {"and", "of", "the"}]
        code = "".join(w[0].upper() for w in words[:5]) or "DEPT"
    return f"{prefix}-{code}"


def validate_hod_registration(form_data: dict, signature_file=None):
    """Validate HOD registration fields, mandatory signature PDF, and department uniqueness."""
    errors = []

    full_name = (form_data.get("full_name") or form_data.get("hod_name") or "").strip()
    employee_id = (form_data.get("employee_id") or "").strip().upper()
    department = (form_data.get("department") or "").strip()
    email = (form_data.get("email") or form_data.get("college_email") or "").strip().lower()
    mobile_number = re.sub(r"[\s\-+]", "", (form_data.get("mobile_number") or "").strip())
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    password = form_data.get("password") or ""
    confirm_password = form_data.get("confirm_password") or password

    if len(full_name) < 3 or len(full_name) > 120:
        errors.append("HOD full name must be between 3 and 120 characters.")
    if not EMP_ID_PATTERN.match(employee_id):
        errors.append("Employee ID must be 3-35 alphanumeric characters (hyphens/underscores allowed).")
    if department not in DEPARTMENT_CODES:
        errors.append("Please select a valid department.")
    if not EMAIL_PATTERN.match(email):
        errors.append("Please enter a valid college email address.")
    if not MOBILE_PATTERN.match(mobile_number):
        errors.append("Mobile number must be a valid 10-digit Indian mobile number.")
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        errors.append("Password must be at least 8 characters and contain both letters and numbers.")
    if password != confirm_password:
        errors.append("Password and confirm password do not match.")

    if department and HOD.query.filter_by(department=department).first():
        errors.append(f"An HOD account for '{department}' already exists.")
    if employee_id and HOD.query.filter_by(employee_id=employee_id).first():
        errors.append(f"Employee ID '{employee_id}' is already registered.")
    if email and HOD.query.filter_by(email=email).first():
        errors.append(f"Email '{email}' is already registered.")

    _, sig_err = validate_signature_pdf(signature_file)
    if sig_err:
        errors.append(sig_err)

    cleaned = {
        "full_name": full_name,
        "employee_id": employee_id,
        "department": department,
        "email": email,
        "mobile_number": mobile_number,
        "password": password,
    }
    return errors, cleaned


def register_and_activate_hod(cleaned: dict, signature_file):
    """Create and immediately activate an HOD account with a locked one-time signature PDF."""
    if HOD.query.filter_by(department=cleaned["department"]).first():
        return None, f"An HOD account for '{cleaned['department']}' already exists."
    if HOD.query.filter_by(employee_id=cleaned["employee_id"]).first():
        return None, f"Employee ID '{cleaned['employee_id']}' is already registered."
    if HOD.query.filter_by(email=cleaned["email"]).first():
        return None, f"Email '{cleaned['email']}' is already registered."

    hod_id = generate_department_hod_id(cleaned["department"])
    if db.session.query(HOD).filter_by(hod_id=hod_id).first():
        return None, f"HOD ID '{hod_id}' is already assigned to this department."

    sig_rel_path, sig_err = save_hod_registration_signature_pdf(hod_id, signature_file)
    if sig_err:
        return None, sig_err

    now = utcnow()
    dept = Department.get_or_create(cleaned["department"], hod_id=hod_id)
    hod = HOD(
        hod_id=hod_id,
        employee_id=cleaned["employee_id"],
        full_name=cleaned["full_name"],
        department=cleaned["department"],
        department_id=dept.id if dept else None,
        email=cleaned["email"],
        mobile_number=cleaned["mobile_number"],
        password_hash=hash_password(cleaned["password"]),
        signature_path=sig_rel_path,
        signature_updated_at=now,
        status="active",
        created_at=now,
    )
    db.session.add(hod)
    db.session.flush()

    # Synchronize all existing mentors in this department to link Department ID & HOD ID
    for dept_mentor in Mentor.query.filter_by(department=cleaned["department"]).all():
        if dept:
            dept_mentor.department_id = dept.id
        dept_mentor.hod_id = hod_id
    return hod, None


def authenticate_hod(identifier: str, password: str):
    """Authenticate an active HOD by HOD ID, Employee ID, or College Email."""
    ident = (identifier or "").strip()
    if not ident or not password:
        return None, "Please enter your HOD ID / Employee ID / Email and password."

    hod = HOD.query.filter(
        (HOD.hod_id == ident.upper())
        | (HOD.employee_id == ident.upper())
        | (HOD.email == ident.lower())
    ).first()

    if not hod or not verify_password(hod.password_hash, password):
        return None, "Invalid credentials. Please check your HOD ID/email and password."
    if not hod.is_active:
        return None, f"HOD account ({hod.hod_id}) is currently inactive."
    return hod, None


def login_hod_session(hod: HOD):
    session.clear()
    g.pop("csrf_token", None)
    session.permanent = True
    session["hod_id"] = hod.hod_id
    session["role"] = "hod"
    session["department"] = hod.department
    session["hod_name"] = hod.full_name


def logout_hod_session():
    session.clear()
    g.pop("csrf_token", None)

"""Mentor authentication, direct registration, automatic Mentor ID generation, and photo storage."""

import os
import re
import uuid
from pathlib import Path

from flask import current_app, g, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from backend.models import HOD, Department, Mentor, db
from backend.services.audit_service import record_audit_log
from backend.services.mentor_id_service import generate_next_mentor_id
from backend.services.notification_service import send_email_if_configured, utcnow
from backend.services.signature_service import (
    save_mentor_registration_signature,
    validate_signature_file,
)

EMP_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-_]{3,35}$")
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

DESIGNATIONS = [
    "Professor",
    "Associate Professor",
    "Assistant Professor",
    "Head of Department",
    "Senior Lecturer",
]

IMAGE_MAGIC = {
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
}


def hash_password(raw_password: str) -> str:
    return generate_password_hash(raw_password)


def verify_password(password_hash: str, raw_password: str) -> bool:
    if not password_hash or not raw_password:
        return False
    return check_password_hash(password_hash, raw_password)


def validate_password_strength(password: str):
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "Password must contain at least one letter and one number."
    return None


def _get_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"])


def generate_timed_token(payload: dict, salt: str) -> str:
    return _get_serializer().dumps(payload, salt=salt)


def verify_timed_token(token: str, salt: str, max_age: int = 1800):
    try:
        return _get_serializer().loads(token, salt=salt, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None


def _validate_image_file(file_storage):
    if not file_storage or not file_storage.filename or not file_storage.filename.strip():
        return None, None
    original_name = os.path.basename(file_storage.filename)
    safe_name = secure_filename(original_name)
    ext = original_name.rsplit(".", 1)[1].lower().strip() if "." in original_name else ""
    allowed = current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
    if not safe_name or ext not in allowed:
        return None, "Profile photo must be a JPG, JPEG, or PNG image."

    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    file_size = stream.tell()
    stream.seek(0)
    if file_size <= 0:
        return None, "Uploaded profile photo is empty."
    if file_size > current_app.config["MAX_SINGLE_FILE_SIZE"]:
        return None, "Profile photo exceeds the 5 MB limit."

    header = stream.read(16)
    stream.seek(0)
    if not any(header.startswith(sig) for sig in IMAGE_MAGIC.get(ext, [])):
        return None, f"Profile photo '{original_name}' failed content signature validation."

    return {"ext": ext, "safe_name": safe_name}, None


def save_mentor_profile_photo(file_storage, owner_tag: str, existing_rel_path: str = None):
    """Validate and save a mentor profile photo privately inside UPLOAD_ROOT."""
    if not file_storage or not file_storage.filename or not file_storage.filename.strip():
        return existing_rel_path, None

    meta, err = _validate_image_file(file_storage)
    if err:
        return None, err

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    target_dir = Path(current_app.config["MENTOR_PROFILE_UPLOAD_DIR"]).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    if existing_rel_path:
        old_path = (upload_root / existing_rel_path).resolve()
        if upload_root in old_path.parents and old_path.is_file():
            try:
                old_path.unlink()
            except OSError:
                pass

    stored_name = f"mentor_{secure_filename(owner_tag)}_{uuid.uuid4().hex}.{meta['ext']}"
    dest_path = (target_dir / stored_name).resolve()
    if upload_root not in dest_path.parents:
        return None, "Invalid storage path resolved."

    file_storage.save(str(dest_path))
    rel_path = dest_path.relative_to(upload_root).as_posix()
    return rel_path, None


def resolve_mentor_upload_path(rel_path: str):
    """Resolve a stored mentor upload safely inside UPLOAD_ROOT."""
    if not rel_path:
        return None
    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    resolved = (upload_root / rel_path).resolve()
    if upload_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def validate_mentor_registration_data(form_data: dict, photo_file=None, signature_file=None):
    """Validate direct mentor registration fields, mandatory signature, and unique employee_id & email."""
    errors = []

    full_name = (form_data.get("full_name") or form_data.get("mentor_name") or "").strip()
    employee_id = (form_data.get("employee_id") or "").strip().upper()
    department = (form_data.get("department") or "").strip()
    designation = (form_data.get("designation") or "").strip()
    email = (form_data.get("email") or form_data.get("college_email") or "").strip().lower()
    mobile_number = re.sub(r"[\s\-+]", "", (form_data.get("mobile_number") or "").strip())
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    password = form_data.get("password") or ""
    confirm_password = form_data.get("confirm_password") or ""

    if len(full_name) < 3 or len(full_name) > 120:
        errors.append("Full name must be between 3 and 120 characters.")
    if not EMP_ID_PATTERN.match(employee_id):
        errors.append("Employee ID must be 3-35 alphanumeric characters (hyphens/underscores allowed).")
    if not department:
        errors.append("Please select your department.")
    if not designation:
        errors.append("Please select your designation.")
    if not EMAIL_PATTERN.match(email):
        errors.append("Please enter a valid college email address.")
    if not MOBILE_PATTERN.match(mobile_number):
        errors.append("Mobile number must be a valid 10-digit Indian mobile number.")

    pw_err = validate_password_strength(password)
    if pw_err:
        errors.append(pw_err)
    if password != confirm_password:
        errors.append("Password and confirm password do not match.")

    if employee_id and Mentor.query.filter_by(employee_id=employee_id).first():
        errors.append(f"Employee ID '{employee_id}' is already registered.")

    if email and Mentor.query.filter_by(email=email).first():
        errors.append(f"Email '{email}' is already registered.")

    if photo_file and photo_file.filename and photo_file.filename.strip():
        _, photo_err = _validate_image_file(photo_file)
        if photo_err:
            errors.append(photo_err)

    _, _, sig_err = validate_signature_file(signature_file)
    if sig_err:
        errors.append(sig_err)

    cleaned = {
        "full_name": full_name,
        "employee_id": employee_id,
        "department": department,
        "designation": designation,
        "email": email,
        "mobile_number": mobile_number,
        "password": password,
    }
    return errors, cleaned


def register_and_activate_mentor(cleaned: dict, photo_file=None, signature_file=None):
    """Directly create an active mentor account, lock one-time signature, and generate a unique Mentor ID."""
    # Re-check uniqueness inside transaction to guard against concurrent duplicate submissions
    if Mentor.query.filter_by(employee_id=cleaned["employee_id"]).first():
        return None, f"Employee ID '{cleaned['employee_id']}' is already registered."
    if Mentor.query.filter_by(email=cleaned["email"]).first():
        return None, f"Email '{cleaned['email']}' is already registered."

    mentor_id = generate_next_mentor_id()

    sig_rel, sig_err = save_mentor_registration_signature(mentor_id, signature_file)
    if sig_err:
        return None, sig_err

    photo_rel = None
    if photo_file and photo_file.filename and photo_file.filename.strip():
        photo_rel, photo_err = save_mentor_profile_photo(photo_file, mentor_id)
        if photo_err:
            return None, photo_err

    now = utcnow()
    dept = Department.get_or_create(cleaned["department"])
    dept_hod = HOD.query.filter_by(department=cleaned["department"], status="active").first()
    resolved_hod_id = (dept_hod.hod_id if dept_hod else None) or (dept.hod_id if dept else None)
    if dept and resolved_hod_id and not dept.hod_id:
        dept.hod_id = resolved_hod_id

    mentor = Mentor(
        mentor_id=mentor_id,
        employee_id=cleaned["employee_id"],
        mentor_name=cleaned["full_name"],
        email=cleaned["email"],
        mobile_number=cleaned["mobile_number"],
        department=cleaned["department"],
        department_id=dept.id if dept else None,
        hod_id=resolved_hod_id,
        designation=cleaned["designation"],
        password_hash=hash_password(cleaned["password"]),
        profile_photo=photo_rel,
        signature_path=sig_rel,
        signature_updated_at=now,
        email_verified=True,
        status="active",
        notify_email=True,
        notify_in_app=True,
        created_at=now,
    )
    db.session.add(mentor)
    db.session.flush()

    record_audit_log(
        actor_id=mentor_id,
        actor_role="mentor",
        action="MENTOR_REGISTERED_AND_ACTIVATED",
        target_type="mentor",
        target_id=mentor_id,
        details=(
            f"Mentor {cleaned['full_name']} (Emp {cleaned['employee_id']}, {cleaned['email']}) "
            f"registered directly and was activated with permanent Mentor ID {mentor_id}."
        ),
    )

    send_email_if_configured(
        mentor.email,
        f"[Mentor Portal] Welcome - Official Mentor ID {mentor_id}",
        (
            f"Hello {mentor.mentor_name},\n\n"
            f"Your Mentor Portal account is now active.\n"
            f"Your permanent Mentor ID is: {mentor_id}\n\n"
            f"Share this Mentor ID with your assigned students when they register in the Student Portal.\n"
        ),
    )
    return mentor, None


def login_mentor_session(mentor: Mentor):
    """Establish an authenticated mentor server-side session."""
    session.clear()
    g.pop("csrf_token", None)
    session.permanent = True
    session["mentor_id"] = mentor.mentor_id
    session["role"] = "mentor"
    session["mentor_name"] = mentor.mentor_name


def logout_portal_session():
    session.clear()
    g.pop("csrf_token", None)


def authenticate_mentor(identifier: str, password: str):
    """Authenticate an active mentor by Mentor ID, Employee ID, or Email."""
    ident = (identifier or "").strip()
    if not ident or not password:
        return None, "Please enter your Mentor ID / Employee ID / Email and password."

    mentor = Mentor.query.filter(
        (Mentor.mentor_id == ident.upper())
        | (Mentor.employee_id == ident.upper())
        | (Mentor.email == ident.lower())
    ).first()

    if not mentor or not verify_password(mentor.password_hash, password):
        return None, "Invalid credentials. Please check your Mentor ID/email and password."
    if mentor.status != "active":
        return None, f"Mentor account ({mentor.mentor_id}) is currently inactive."
    return mentor, None

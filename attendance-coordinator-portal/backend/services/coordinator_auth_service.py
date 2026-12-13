"""Attendance Coordinator registration, unique ID generation, login, profile & reassignment service."""

import re
from datetime import datetime, timezone

from flask import current_app, g, has_request_context, request, session
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from backend.models import (
    AttendanceCoordinator,
    CoordinatorAuditLog,
    CoordinatorIdSequence,
    Department,
    db,
)
from backend.services.signature_service import (
    save_coordinator_registration_signature,
    validate_signature_file,
)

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


def validate_password_strength(password: str):
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "Password must contain at least one letter and one number."
    return None


def record_coordinator_audit(
    actor_id: str,
    actor_role: str,
    action: str,
    target_type: str = None,
    target_id: str = None,
    details: str = None,
):
    ip_address = None
    if has_request_context():
        ip_address = (request.remote_addr or "")[:64] or None
    entry = CoordinatorAuditLog(
        actor_id=str(actor_id)[:64],
        actor_role=str(actor_role)[:40],
        action=str(action)[:80],
        target_type=str(target_type)[:50] if target_type else None,
        target_id=str(target_id)[:64] if target_id else None,
        ip_address=ip_address,
        details=details,
    )
    db.session.add(entry)
    return entry


def _department_prefix(department: str) -> str:
    base_prefix = (current_app.config.get("COORDINATOR_ID_PREFIX", "MITM-AC") or "MITM-AC").strip().upper()
    code = DEPARTMENT_CODES.get(department)
    if not code:
        words = [w for w in re.split(r"[^A-Za-z0-9]+", department) if w and w.lower() not in {"and", "of", "the"}]
        code = "".join(w[0].upper() for w in words[:5]) or "DEPT"
    return f"{base_prefix}-{code}"[:32]


def generate_next_coordinator_id(department: str) -> str:
    """Atomically generate a unique department Coordinator ID such as MITM-AC-CSE-01."""
    prefix = _department_prefix(department)

    for _attempt in range(5):
        seq = (
            db.session.query(CoordinatorIdSequence)
            .filter_by(prefix=prefix)
            .with_for_update()
            .first()
        )
        if seq is None:
            try:
                nested = db.session.begin_nested()
                seq = CoordinatorIdSequence(prefix=prefix, last_number=0)
                db.session.add(seq)
                nested.commit()
            except IntegrityError:
                db.session.rollback()
                continue

        next_num = seq.last_number + 1
        candidate = f"{prefix}-{next_num:02d}"
        while db.session.query(AttendanceCoordinator).filter_by(coordinator_id=candidate).first():
            next_num += 1
            candidate = f"{prefix}-{next_num:02d}"

        seq.last_number = next_num
        db.session.flush()
        return candidate

    raise RuntimeError("Unable to allocate a unique Coordinator ID cleanly.")


def _parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def validate_coordinator_registration(form_data: dict, signature_file=None):
    """Validate Attendance Coordinator signup fields, mandatory signature, & optional reassignment."""
    errors = []

    full_name = (form_data.get("full_name") or form_data.get("coordinator_name") or "").strip()
    email = (form_data.get("email") or form_data.get("college_email") or "").strip().lower()
    mobile_number = re.sub(r"[\s\-+]", "", (form_data.get("mobile_number") or "").strip())
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    department = (form_data.get("department") or "").strip()
    password = form_data.get("password") or ""
    confirm_password = form_data.get("confirm_password") or ""
    reassign_existing = _parse_bool(form_data.get("reassign_existing") or form_data.get("allow_reassignment"))
    existing_coordinator_id = (form_data.get("existing_coordinator_id") or "").strip().upper()
    reassignment_reason = (form_data.get("reassignment_reason") or "").strip()

    if len(full_name) < 3 or len(full_name) > 120:
        errors.append("Full name must be between 3 and 120 characters.")
    if not EMAIL_PATTERN.match(email):
        errors.append("Please enter a valid college email address.")
    if not MOBILE_PATTERN.match(mobile_number):
        errors.append("Mobile number must be a valid 10-digit Indian mobile number.")
    if department not in DEPARTMENT_CODES:
        errors.append("Please select a valid assigned department.")

    pw_err = validate_password_strength(password)
    if pw_err:
        errors.append(pw_err)
    if password != confirm_password:
        errors.append("Password and confirm password do not match.")

    if email and AttendanceCoordinator.query.filter_by(email=email).first():
        errors.append(f"Email '{email}' is already registered.")

    _, _, sig_err = validate_signature_file(signature_file)
    if sig_err:
        errors.append(sig_err)

    active_coord = (
        AttendanceCoordinator.query.filter_by(department=department, status="active").first()
        if department
        else None
    )
    if active_coord:
        if not reassign_existing:
            errors.append(
                f"Department '{department}' already has an active Attendance Coordinator "
                f"({active_coord.coordinator_id}). Check 'Reassign Department Coordinator' with authorization details to replace them."
            )
        else:
            if existing_coordinator_id != active_coord.coordinator_id:
                errors.append(
                    "To reassign an active department coordinator, please confirm the exact current Coordinator ID."
                )
            if len(reassignment_reason) < 8:
                errors.append("Please enter an institutional reassignment reason (at least 8 characters).")

    cleaned = {
        "full_name": full_name,
        "email": email,
        "mobile_number": mobile_number,
        "department": department,
        "password": password,
        "reassign_existing": reassign_existing,
        "existing_coordinator_id": existing_coordinator_id,
        "reassignment_reason": reassignment_reason,
    }
    return errors, cleaned


def register_and_activate_coordinator(cleaned: dict, signature_file=None):
    """Create and activate an Attendance Coordinator, locking one-time digital signature."""
    if AttendanceCoordinator.query.filter_by(email=cleaned["email"]).first():
        return None, f"Email '{cleaned['email']}' is already registered.", 409

    department = cleaned["department"]
    active_coord = AttendanceCoordinator.query.filter_by(department=department, status="active").first()
    reassigned_from_id = None
    now = utcnow()

    if active_coord:
        if not cleaned.get("reassign_existing"):
            return (
                None,
                f"Department '{department}' already has an active Attendance Coordinator ({active_coord.coordinator_id}).",
                409,
            )
        if cleaned.get("existing_coordinator_id") != active_coord.coordinator_id:
            return (
                None,
                "Existing Coordinator ID does not match the currently active coordinator for this department.",
                400,
            )
        if len((cleaned.get("reassignment_reason") or "").strip()) < 8:
            return None, "Institutional reassignment reason (at least 8 characters) is required.", 400

    coordinator_id = generate_next_coordinator_id(department)
    sig_rel_path, sig_err = save_coordinator_registration_signature(coordinator_id, signature_file)
    if sig_err:
        return None, sig_err, 400

    if active_coord:
        reassigned_from_id = active_coord.coordinator_id
        active_coord.status = "inactive"
        active_coord.deactivated_at = now
        active_coord.reassignment_reason = cleaned["reassignment_reason"]

    dept = Department.get_or_create(department)

    coordinator = AttendanceCoordinator(
        coordinator_id=coordinator_id,
        full_name=cleaned["full_name"],
        email=cleaned["email"],
        mobile_number=cleaned["mobile_number"],
        department=department,
        department_id=dept.id if dept else None,
        status="active",
        password_hash=hash_password(cleaned["password"]),
        signature_path=sig_rel_path,
        signature_updated_at=now,
        reassigned_from_id=reassigned_from_id,
        reassignment_reason=cleaned["reassignment_reason"] if reassigned_from_id else None,
        created_at=now,
    )
    db.session.add(coordinator)
    db.session.flush()

    if dept:
        dept.coordinator_id = coordinator.coordinator_id

    if reassigned_from_id:
        record_coordinator_audit(
            actor_id=coordinator.coordinator_id,
            actor_role="attendance_coordinator",
            action="COORDINATOR_REASSIGNED",
            target_type="department",
            target_id=department,
            details=(
                f"Reassigned {department} Attendance Coordinator from {reassigned_from_id} "
                f"to {coordinator.coordinator_id}. Reason: {cleaned['reassignment_reason']}"
            ),
        )
    else:
        record_coordinator_audit(
            actor_id=coordinator.coordinator_id,
            actor_role="attendance_coordinator",
            action="COORDINATOR_REGISTERED",
            target_type="attendance_coordinator",
            target_id=coordinator.coordinator_id,
            details=f"{coordinator.full_name} registered and activated for {department}.",
        )

    return coordinator, None, 201


def reassign_department_coordinator(current_coord: AttendanceCoordinator, form_data: dict, signature_file=None):
    """Transfer department Attendance Coordinator role from currently active coordinator to a replacement."""
    full_name = (form_data.get("full_name") or "").strip()
    email = (form_data.get("email") or "").strip().lower()
    mobile_number = re.sub(r"[\s\-+]", "", (form_data.get("mobile_number") or "").strip())
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]
    password = form_data.get("password") or ""
    confirm_password = form_data.get("confirm_password") or ""
    reason = (form_data.get("reassignment_reason") or "").strip()

    errors = []
    if len(full_name) < 3 or len(full_name) > 120:
        errors.append("Replacement full name must be between 3 and 120 characters.")
    if not EMAIL_PATTERN.match(email):
        errors.append("Please enter a valid college email address for the replacement coordinator.")
    if not MOBILE_PATTERN.match(mobile_number):
        errors.append("Replacement mobile number must be a valid 10-digit Indian mobile number.")
    pw_err = validate_password_strength(password)
    if pw_err:
        errors.append(pw_err)
    if password != confirm_password:
        errors.append("Replacement password and confirm password do not match.")
    if len(reason) < 8:
        errors.append("Please provide an institutional reassignment reason (at least 8 characters).")
    if email and AttendanceCoordinator.query.filter_by(email=email).first():
        errors.append(f"Email '{email}' is already registered.")
    _, _, sig_err = validate_signature_file(signature_file)
    if sig_err:
        errors.append(sig_err)
    if errors:
        return None, errors[0], 400

    cleaned = {
        "full_name": full_name,
        "email": email,
        "mobile_number": mobile_number,
        "department": current_coord.department,
        "password": password,
        "reassign_existing": True,
        "existing_coordinator_id": current_coord.coordinator_id,
        "reassignment_reason": reason,
    }
    return register_and_activate_coordinator(cleaned, signature_file=signature_file)


def authenticate_coordinator(identifier: str, password: str):
    """Authenticate an active Attendance Coordinator by Coordinator ID or Email."""
    ident = (identifier or "").strip()
    if not ident or not password:
        return None, "Please enter your Coordinator ID or Email and password."

    coordinator = AttendanceCoordinator.query.filter(
        (AttendanceCoordinator.coordinator_id == ident.upper())
        | (AttendanceCoordinator.email == ident.lower())
    ).first()

    if not coordinator or not verify_password(coordinator.password_hash, password):
        return None, "Invalid Attendance Coordinator credentials."
    if coordinator.status != "active":
        return (
            None,
            f"Coordinator account ({coordinator.coordinator_id}) is inactive"
            + (f" (Reason: {coordinator.reassignment_reason})." if coordinator.reassignment_reason else "."),
        )
    return coordinator, None


def login_coordinator_session(coordinator: AttendanceCoordinator):
    session.clear()
    g.pop("csrf_token", None)
    session.permanent = True
    session["coordinator_id"] = coordinator.coordinator_id
    session["role"] = "attendance_coordinator"
    session["coordinator_name"] = coordinator.full_name
    session["department"] = coordinator.department


def logout_coordinator_session():
    session.clear()
    g.pop("csrf_token", None)


def update_coordinator_profile(coordinator: AttendanceCoordinator, form_data: dict):
    """Allow an active coordinator to update name, email, or mobile number cleanly."""
    full_name = (form_data.get("full_name") or "").strip()
    email = (form_data.get("email") or "").strip().lower()
    mobile_number = re.sub(r"[\s\-+]", "", (form_data.get("mobile_number") or "").strip())
    if mobile_number.startswith("91") and len(mobile_number) == 12:
        mobile_number = mobile_number[2:]

    if len(full_name) < 3 or len(full_name) > 120:
        return False, "Full name must be between 3 and 120 characters."
    if not EMAIL_PATTERN.match(email):
        return False, "Please enter a valid college email address."
    if not MOBILE_PATTERN.match(mobile_number):
        return False, "Mobile number must be a valid 10-digit Indian mobile number."

    existing_email = AttendanceCoordinator.query.filter(
        AttendanceCoordinator.email == email,
        AttendanceCoordinator.id != coordinator.id,
    ).first()
    if existing_email:
        return False, f"Email '{email}' is already in use by another coordinator."

    coordinator.full_name = full_name
    coordinator.email = email
    coordinator.mobile_number = mobile_number
    session["coordinator_name"] = full_name
    record_coordinator_audit(
        actor_id=coordinator.coordinator_id,
        actor_role="attendance_coordinator",
        action="COORDINATOR_PROFILE_UPDATED",
        target_type="attendance_coordinator",
        target_id=coordinator.coordinator_id,
        details=f"Updated profile details for {coordinator.coordinator_id}.",
    )
    return True, "Profile details updated successfully."


def change_coordinator_password(coordinator: AttendanceCoordinator, current_pw: str, new_pw: str, confirm_pw: str):
    if not verify_password(coordinator.password_hash, current_pw or ""):
        return False, "Current password is incorrect."
    pw_err = validate_password_strength(new_pw or "")
    if pw_err:
        return False, pw_err
    if new_pw != confirm_pw:
        return False, "New password and confirmation do not match."
    coordinator.password_hash = hash_password(new_pw)
    record_coordinator_audit(
        actor_id=coordinator.coordinator_id,
        actor_role="attendance_coordinator",
        action="COORDINATOR_PASSWORD_CHANGED",
        target_type="attendance_coordinator",
        target_id=coordinator.coordinator_id,
    )
    return True, "Password updated successfully."

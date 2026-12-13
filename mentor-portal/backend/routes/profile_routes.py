"""Mentor profile settings, mobile/photo/password updates, approval history, and notification preferences."""

import re

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from backend.middleware.auth_middleware import mentor_required
from backend.models import ApplicationStatusHistory, LeaveApplication, Student, db
from backend.services.audit_service import record_audit_log
from backend.services.auth_service import (
    MOBILE_PATTERN,
    hash_password,
    save_mentor_profile_photo,
    validate_password_strength,
    verify_password,
)

profile_bp = Blueprint("profile", __name__, url_prefix="/profile")


@profile_bp.route("/")
@mentor_required
def index():
    """Display mentor profile, Mentor ID card summary, assigned students count, and approval history."""
    mentor = g.current_mentor
    assigned_count = Student.query.filter_by(mentor_id=mentor.mentor_id).count()
    approval_history = (
        ApplicationStatusHistory.query.join(
            LeaveApplication, ApplicationStatusHistory.application_id == LeaveApplication.id
        )
        .filter(
            LeaveApplication.mentor_id == mentor.mentor_id,
            ApplicationStatusHistory.mentor_id == mentor.mentor_id,
        )
        .order_by(ApplicationStatusHistory.created_at.desc())
        .limit(20)
        .all()
    )

    return render_template(
        "profile/index.html",
        mentor=mentor,
        assigned_count=assigned_count,
        approval_history=approval_history,
    )


@profile_bp.route("/update-mobile", methods=["POST"])
@mentor_required
def update_mobile():
    """Allow mentor to update their mobile number (Mentor ID / Employee ID / Department remain admin-locked)."""
    mentor = g.current_mentor
    mobile_raw = re.sub(r"[\s\-+]", "", (request.form.get("mobile_number") or "").strip())
    if mobile_raw.startswith("91") and len(mobile_raw) == 12:
        mobile_raw = mobile_raw[2:]

    if not MOBILE_PATTERN.match(mobile_raw):
        flash("Please enter a valid 10-digit Indian mobile number.", "danger")
        return redirect(url_for("profile.index"))

    mentor.mobile_number = mobile_raw
    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTOR_MOBILE_UPDATED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details="Mentor updated mobile number.",
    )
    db.session.commit()
    flash("Mobile number updated successfully.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.route("/upload-photo", methods=["POST"])
@mentor_required
def upload_photo():
    """Upload and replace mentor's private profile photo."""
    mentor = g.current_mentor
    file_storage = request.files.get("profile_photo")
    if not file_storage or not file_storage.filename:
        flash("Please choose a JPG or PNG image file.", "warning")
        return redirect(url_for("profile.index"))

    rel_path, err = save_mentor_profile_photo(
        file_storage, mentor.mentor_id, existing_rel_path=mentor.profile_photo
    )
    if err:
        flash(err, "danger")
        return redirect(url_for("profile.index"))

    mentor.profile_photo = rel_path
    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTOR_PHOTO_UPDATED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details="Mentor updated profile photo.",
    )
    db.session.commit()
    flash("Profile photo updated successfully.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.route("/change-password", methods=["POST"])
@mentor_required
def change_password():
    """Change mentor password after verifying current password."""
    mentor = g.current_mentor
    current_pw = request.form.get("current_password") or ""
    new_pw = request.form.get("new_password") or ""
    confirm_pw = request.form.get("confirm_password") or ""

    if not verify_password(mentor.password_hash, current_pw):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("profile.index"))

    pw_err = validate_password_strength(new_pw)
    if pw_err:
        flash(pw_err, "danger")
        return redirect(url_for("profile.index"))

    if new_pw != confirm_pw:
        flash("New password and confirmation do not match.", "danger")
        return redirect(url_for("profile.index"))

    mentor.password_hash = hash_password(new_pw)
    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTOR_PASSWORD_CHANGED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details="Mentor changed account password.",
    )
    db.session.commit()
    flash("Password updated successfully.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.route("/notification-settings", methods=["POST"])
@mentor_required
def notification_settings():
    """Save mentor's in-app and email notification preferences."""
    mentor = g.current_mentor
    mentor.notify_in_app = request.form.get("notify_in_app") == "on"
    mentor.notify_email = request.form.get("notify_email") == "on"
    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="MENTOR_NOTIFICATION_SETTINGS_UPDATED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details=f"notify_in_app={mentor.notify_in_app}, notify_email={mentor.notify_email}",
    )
    db.session.commit()
    flash("Notification preferences saved.", "success")
    return redirect(url_for("profile.index"))

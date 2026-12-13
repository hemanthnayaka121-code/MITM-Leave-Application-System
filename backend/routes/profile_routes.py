"""Student profile management routes."""

import re

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from backend.models import Student, db
from backend.services.auth_service import (
    EMAIL_PATTERN,
    MOBILE_PATTERN,
    generate_timed_token,
    hash_password,
    student_required,
    validate_password_strength,
    verify_password,
)
from backend.services.document_service import save_profile_picture
from backend.services.notification_service import (
    create_notification,
    is_smtp_configured,
    send_email_if_configured,
)

profile_bp = Blueprint("profile", __name__, url_prefix="/profile")


@profile_bp.route("/")
@student_required
def index():
    """Render student profile page."""
    return render_template(
        "profile/index.html",
        student=g.current_student,
        pending_verification_url=request.args.get("verify_preview"),
    )


@profile_bp.route("/update-mobile", methods=["POST"])
@student_required
def update_mobile():
    """Update student's mobile number (academic & USN fields remain locked)."""
    student = g.current_student
    raw_mobile = re.sub(r"[\s\-+]", "", (request.form.get("mobile_number") or "").strip())
    if raw_mobile.startswith("91") and len(raw_mobile) == 12:
        raw_mobile = raw_mobile[2:]

    if not MOBILE_PATTERN.match(raw_mobile):
        flash("Please enter a valid 10-digit mobile number.", "danger")
        return redirect(url_for("profile.index"))

    student.mobile_number = raw_mobile
    db.session.commit()
    flash("Mobile number updated successfully.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.route("/request-email-change", methods=["POST"])
@student_required
def request_email_change():
    """Initiate a verified email update flow."""
    student = g.current_student
    new_email = (request.form.get("new_email") or "").strip().lower()

    if not EMAIL_PATTERN.match(new_email):
        flash("Please enter a valid college email address.", "danger")
        return redirect(url_for("profile.index"))

    if new_email == student.college_email:
        flash("That is already your current registered email address.", "info")
        return redirect(url_for("profile.index"))

    existing = Student.query.filter(
        Student.college_email == new_email, Student.id != student.id
    ).first()
    if existing:
        flash("This email address is already registered by another student.", "danger")
        return redirect(url_for("profile.index"))

    student.pending_email = new_email
    db.session.commit()

    token = generate_timed_token(
        {"student_id": student.id, "new_email": new_email},
        salt="student-email-change",
    )
    verify_url = url_for("auth.verify_email_change", token=token, _external=True)
    sent = send_email_if_configured(
        new_email,
        "Verify Your New College Email - Smart Student Leave Portal",
        (
            f"Hello {student.full_name} ({student.usn}),\n\n"
            f"Click the link below within 1 hour to confirm your new college email ({new_email}):\n"
            f"{verify_url}\n"
        ),
    )

    if sent:
        flash(
            f"A verification link has been sent to {new_email}. Please verify to complete the update.",
            "success",
        )
        return redirect(url_for("profile.index"))

    if not is_smtp_configured() and current_app.debug:
        flash(
            f"Email change pending verification for {new_email}. SMTP is not configured; use the verification link below to confirm.",
            "info",
        )
        return redirect(url_for("profile.index", verify_preview=verify_url))

    flash(
        f"Email change requested for {new_email}, but SMTP delivery is not configured yet.",
        "warning",
    )
    return redirect(url_for("profile.index"))


@profile_bp.route("/change-password", methods=["POST"])
@student_required
def change_password():
    """Verify current password and update to a strong new password."""
    student = g.current_student
    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm_password = request.form.get("confirm_password") or ""

    if not verify_password(student.password_hash, current_password):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("profile.index"))

    pw_err = validate_password_strength(new_password)
    if pw_err:
        flash(pw_err, "danger")
        return redirect(url_for("profile.index"))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.", "danger")
        return redirect(url_for("profile.index"))

    student.password_hash = hash_password(new_password)
    create_notification(
        student=student,
        title="Password Changed",
        message="Your account password was changed from your Student Profile.",
        notification_type="security",
        send_email=True,
    )
    db.session.commit()
    flash("Password updated successfully.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.route("/upload-picture", methods=["POST"])
@student_required
def upload_picture():
    """Upload or replace the student's profile picture."""
    student = g.current_student
    file_storage = request.files.get("profile_picture")
    if not file_storage or not file_storage.filename:
        flash("Please choose a JPG, JPEG, or PNG image to upload.", "danger")
        return redirect(url_for("profile.index"))

    _, err = save_profile_picture(file_storage, student)
    if err:
        db.session.rollback()
        flash(err, "danger")
        return redirect(url_for("profile.index"))

    db.session.commit()
    flash("Profile picture updated successfully.", "success")
    return redirect(url_for("profile.index"))

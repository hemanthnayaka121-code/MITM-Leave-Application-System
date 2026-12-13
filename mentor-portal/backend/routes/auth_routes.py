"""Mentor authentication routes: login, direct registration, logout, forgot/reset password."""

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from backend.middleware.auth_middleware import (
    get_authenticated_mentor,
    login_rate_limiter,
    make_rate_limit_key,
)
from backend.models import Mentor, db
from backend.services.audit_service import record_audit_log
from backend.services.auth_service import (
    DEPARTMENTS,
    DESIGNATIONS,
    authenticate_mentor,
    generate_timed_token,
    hash_password,
    login_mentor_session,
    logout_portal_session,
    register_and_activate_mentor,
    validate_mentor_registration_data,
    validate_password_strength,
    verify_timed_token,
)
from backend.services.notification_service import is_smtp_configured, send_email_if_configured

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an active mentor."""
    if get_authenticated_mentor():
        return redirect(url_for("dashboard.index"))

    prefill_identifier = (request.args.get("mentor_id") or "").strip()

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        max_attempts = current_app.config.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 5)
        window_sec = current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 300)
        rl_key = make_rate_limit_key("mentor_login", identifier)
        limited, retry_after = login_rate_limiter.is_limited(rl_key, max_attempts, window_sec)
        if limited:
            flash(
                f"Too many failed login attempts. Please try again in {retry_after} seconds.",
                "danger",
            )
            return render_template("auth/login.html", identifier=identifier), 429

        mentor, err_msg = authenticate_mentor(identifier, password)
        if not mentor:
            login_rate_limiter.record_failure(rl_key, window_sec)
            record_audit_log(
                actor_id=identifier or "anonymous",
                actor_role="public",
                action="MENTOR_LOGIN_FAILED",
                details=err_msg,
            )
            db.session.commit()
            flash(err_msg, "danger")
            return render_template("auth/login.html", identifier=identifier)

        login_rate_limiter.reset(rl_key)
        login_mentor_session(mentor)
        record_audit_log(
            actor_id=mentor.mentor_id,
            actor_role="mentor",
            action="MENTOR_LOGIN_SUCCESS",
            target_type="mentor",
            target_id=mentor.mentor_id,
            details=f"Mentor {mentor.mentor_name} signed in.",
        )
        db.session.commit()

        flash(f"Welcome back, {mentor.mentor_name} ({mentor.mentor_id})!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("dashboard.index"))

    return render_template("auth/login.html", identifier=prefill_identifier)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Directly register a mentor, auto-generate a unique Mentor ID, and activate immediately."""
    if get_authenticated_mentor():
        return redirect(url_for("dashboard.index"))

    form_data = {}
    if request.method == "POST":
        form_data = request.form.to_dict()
        photo_file = request.files.get("profile_photo")
        signature_file = (
            request.files.get("signature_file")
            or request.files.get("signature_pdf")
            or request.files.get("signature")
        )
        errors, cleaned = validate_mentor_registration_data(
            form_data, photo_file=photo_file, signature_file=signature_file
        )
        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template(
                "auth/register.html",
                form_data=form_data,
                departments=DEPARTMENTS,
                designations=DESIGNATIONS,
            )

        try:
            mentor, save_err = register_and_activate_mentor(
                cleaned, photo_file=photo_file, signature_file=signature_file
            )
            if save_err:
                db.session.rollback()
                flash(save_err, "danger")
                return render_template(
                    "auth/register.html",
                    form_data=form_data,
                    departments=DEPARTMENTS,
                    designations=DESIGNATIONS,
                )
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("A mentor with that Employee ID or College Email is already registered.", "danger")
            return render_template(
                "auth/register.html",
                form_data=form_data,
                departments=DEPARTMENTS,
                designations=DESIGNATIONS,
            )

        flash(
            f"Registration successful! Your official Mentor ID is {mentor.mentor_id}. "
            "Your account is now active — sign in below.",
            "success",
        )
        return redirect(url_for("auth.login", mentor_id=mentor.mentor_id))

    return render_template(
        "auth/register.html",
        form_data=form_data,
        departments=DEPARTMENTS,
        designations=DESIGNATIONS,
    )


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Sign out of the Mentor session."""
    logout_portal_session()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Initiate mentor password reset via timed signed token."""
    if get_authenticated_mentor():
        return redirect(url_for("dashboard.index"))

    reset_demo_url = None
    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        if not identifier:
            flash("Please enter your registered Mentor ID or college email.", "danger")
            return render_template("auth/forgot_password.html")

        mentor = Mentor.query.filter(
            (Mentor.email == identifier.lower())
            | (Mentor.mentor_id == identifier.upper())
            | (Mentor.employee_id == identifier.upper())
        ).first()

        if mentor and mentor.is_active:
            token = generate_timed_token(
                {"mentor_id": mentor.mentor_id, "email": mentor.email},
                salt="mentor-password-reset",
            )
            reset_url = url_for("auth.reset_password", token=token, _external=True)
            sent = send_email_if_configured(
                mentor.email,
                "Password Reset - Mentor Management Portal",
                (
                    f"Hello {mentor.mentor_name} ({mentor.mentor_id}),\n\n"
                    f"Use the link below within 30 minutes to reset your Mentor Portal password:\n{reset_url}\n"
                ),
            )
            if not sent and not is_smtp_configured() and current_app.debug:
                reset_demo_url = reset_url

        flash(
            "If an active mentor account matches your entry, a password reset link has been generated.",
            "info",
        )

    return render_template("auth/forgot_password.html", reset_demo_url=reset_demo_url)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    """Reset mentor password with a valid timed signed token."""
    payload = verify_timed_token(token, salt="mentor-password-reset", max_age=1800)
    if not payload:
        flash("This password reset link is invalid or has expired.", "danger")
        return redirect(url_for("auth.forgot_password"))

    mentor = db.session.get(Mentor, payload.get("mentor_id"))
    if not mentor or mentor.email != payload.get("email") or not mentor.is_active:
        flash("Invalid password reset request.", "danger")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        pw_err = validate_password_strength(password)
        if pw_err:
            flash(pw_err, "danger")
            return render_template("auth/reset_password.html", token=token, mentor=mentor)
        if password != confirm_password:
            flash("Password and confirm password do not match.", "danger")
            return render_template("auth/reset_password.html", token=token, mentor=mentor)

        mentor.password_hash = hash_password(password)
        record_audit_log(
            actor_id=mentor.mentor_id,
            actor_role="mentor",
            action="MENTOR_PASSWORD_RESET",
            target_type="mentor",
            target_id=mentor.mentor_id,
            details="Mentor password reset via timed verification token.",
        )
        db.session.commit()
        flash("Password reset successfully! You may now sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", token=token, mentor=mentor)

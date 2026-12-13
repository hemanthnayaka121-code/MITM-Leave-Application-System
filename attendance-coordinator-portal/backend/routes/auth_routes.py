"""Attendance Coordinator authentication routes: registration, login, and logout."""

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from backend.middleware.auth_middleware import (
    get_authenticated_coordinator,
    login_rate_limiter,
    make_rate_limit_key,
)
from backend.models import db
from backend.services.coordinator_auth_service import (
    DEPARTMENTS,
    authenticate_coordinator,
    login_coordinator_session,
    logout_coordinator_session,
    record_coordinator_audit,
    register_and_activate_coordinator,
    validate_coordinator_registration,
)

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an active Attendance Coordinator using Coordinator ID or Email."""
    if get_authenticated_coordinator():
        return redirect(url_for("dashboard.index"))

    prefill = (request.args.get("coordinator_id") or "").strip()

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        max_attempts = current_app.config.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 5)
        window_sec = current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 300)
        rl_key = make_rate_limit_key("coord_login", identifier)
        limited, retry_after = login_rate_limiter.is_limited(rl_key, max_attempts, window_sec)
        if limited:
            flash(f"Too many failed login attempts. Try again in {retry_after} seconds.", "danger")
            return render_template("auth/login.html", identifier=identifier)

        coordinator, err_msg = authenticate_coordinator(identifier, password)
        if not coordinator:
            login_rate_limiter.record_failure(rl_key, window_sec)
            record_coordinator_audit(
                actor_id=identifier or "anonymous",
                actor_role="public",
                action="COORDINATOR_LOGIN_FAILED",
                details=err_msg,
            )
            db.session.commit()
            flash(err_msg, "danger")
            return render_template("auth/login.html", identifier=identifier)

        login_rate_limiter.reset(rl_key)
        login_coordinator_session(coordinator)
        record_coordinator_audit(
            actor_id=coordinator.coordinator_id,
            actor_role="attendance_coordinator",
            action="COORDINATOR_LOGIN_SUCCESS",
            target_type="attendance_coordinator",
            target_id=coordinator.coordinator_id,
        )
        db.session.commit()

        flash(f"Welcome, {coordinator.full_name} ({coordinator.coordinator_id})!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("dashboard.index"))

    return render_template("auth/login.html", identifier=prefill)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register an Attendance Coordinator (one active per department by default, supports reassignment)."""
    if get_authenticated_coordinator():
        return redirect(url_for("dashboard.index"))

    form_data = {}
    if request.method == "POST":
        form_data = request.form.to_dict()
        signature_file = (
            request.files.get("signature_file")
            or request.files.get("signature_pdf")
            or request.files.get("signature")
        )
        errors, cleaned = validate_coordinator_registration(form_data, signature_file=signature_file)
        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)

        try:
            coordinator, err_msg, _code = register_and_activate_coordinator(
                cleaned, signature_file=signature_file
            )
            if not coordinator:
                db.session.rollback()
                flash(err_msg, "danger")
                return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Email or Coordinator ID is already registered.", "danger")
            return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)

        flash(
            f"Attendance Coordinator account activated! Your unique Coordinator ID is {coordinator.coordinator_id}.",
            "success",
        )
        return redirect(url_for("auth.login", coordinator_id=coordinator.coordinator_id))

    return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    coord = get_authenticated_coordinator()
    if coord:
        record_coordinator_audit(
            actor_id=coord.coordinator_id,
            actor_role="attendance_coordinator",
            action="COORDINATOR_LOGOUT",
            target_type="attendance_coordinator",
            target_id=coord.coordinator_id,
        )
        db.session.commit()
    logout_coordinator_session()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("auth.login"))

"""HOD authentication routes: one-time registration with signature PDF, login, and logout."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from backend.middleware.auth_middleware import get_authenticated_hod
from backend.models import db
from backend.services.hod_auth_service import (
    DEPARTMENTS,
    authenticate_hod,
    login_hod_session,
    logout_hod_session,
    register_and_activate_hod,
    validate_hod_registration,
)

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an active department HOD."""
    if get_authenticated_hod():
        return redirect(url_for("dashboard.index"))

    prefill = (request.args.get("hod_id") or "").strip()

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        hod, err_msg = authenticate_hod(identifier, password)
        if not hod:
            flash(err_msg, "danger")
            return render_template("auth/login.html", identifier=identifier)

        login_hod_session(hod)
        flash(f"Welcome, {hod.full_name} ({hod.hod_id})!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("dashboard.index"))

    return render_template("auth/login.html", identifier=prefill)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a department HOD with mandatory one-time signature PDF and immediate activation."""
    if get_authenticated_hod():
        return redirect(url_for("dashboard.index"))

    form_data = {}
    if request.method == "POST":
        form_data = request.form.to_dict()
        signature_file = (
            request.files.get("signature_file")
            or request.files.get("signature_pdf")
            or request.files.get("signature")
        )
        errors, cleaned = validate_hod_registration(form_data, signature_file=signature_file)
        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)

        try:
            hod, err = register_and_activate_hod(cleaned, signature_file=signature_file)
            if err:
                db.session.rollback()
                flash(err, "danger")
                return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("An HOD account for this department, employee ID, or email already exists.", "danger")
            return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)

        flash(
            f"HOD account created and signature locked permanently! Your Department HOD ID is {hod.hod_id}. Please sign in.",
            "success",
        )
        return redirect(url_for("auth.login", hod_id=hod.hod_id))

    return render_template("auth/register.html", form_data=form_data, departments=DEPARTMENTS)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    logout_hod_session()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("auth.login"))

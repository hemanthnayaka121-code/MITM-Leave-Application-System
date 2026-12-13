"""Student authentication routes: register, login, logout, forgot/reset password, email verify."""

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from backend.models import Student, db
from backend.services.auth_service import (
    ACADEMIC_YEARS,
    DEPARTMENTS,
    EMAIL_PATTERN,
    SECTIONS,
    SEMESTERS,
    create_or_activate_student_account,
    generate_timed_token,
    get_authenticated_student,
    hash_password,
    login_student_session,
    logout_student_session,
    validate_password_strength,
    validate_registration_data,
    verify_password,
    verify_timed_token,
)
from backend.services.notification_service import (
    create_notification,
    is_smtp_configured,
    send_email_if_configured,
)

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate a student using USN or college email."""
    if get_authenticated_student():
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        if not identifier or not password:
            flash("Please enter your USN / College Email and password.", "danger")
            return render_template("auth/login.html", identifier=identifier)

        student = Student.query.filter(
            (Student.usn == identifier.upper()) | (Student.college_email == identifier.lower())
        ).first()

        if not student or not student.is_active or not verify_password(student.password_hash, password):
            flash("Invalid USN/email or password. Please check your credentials.", "danger")
            return render_template("auth/login.html", identifier=identifier)

        login_student_session(student)
        flash(f"Welcome back, {student.full_name}!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("dashboard.index"))

    return render_template("auth/login.html", identifier="")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a new student account with duplicate USN and email prevention."""
    if get_authenticated_student():
        return redirect(url_for("dashboard.index"))

    form_data = {}
    if request.method == "POST":
        form_data = request.form.to_dict()
        # QR scanner & manual Mentor ID entry removed; mentor & identity come from backend My Mentees lookup.
        form_data.pop("mentor_id", None)
        errors, cleaned = validate_registration_data(form_data, require_confirmation=True)
        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template(
                "auth/register.html",
                form_data=form_data,
                departments=DEPARTMENTS,
                semesters=SEMESTERS,
                sections=SECTIONS,
                academic_years=ACADEMIC_YEARS,
            )

        student = create_or_activate_student_account(cleaned)
        db.session.flush()

        mentor_obj = cleaned["mentor"]
        create_notification(
            student=student,
            title="Welcome to the Smart Student Leave Portal",
            message=(
                f"Your student account ({student.usn}) has been created for "
                f"{student.department}, {student.semester} Semester (Section {student.section}) "
                f"and linked to Mentor {mentor_obj.mentor_name} ({mentor_obj.mentor_id})."
            ),
            notification_type="info",
            send_email=True,
        )
        db.session.commit()

        flash("Registration successful! You can now sign in to your Student Portal.", "success")
        return redirect(url_for("auth.login"))

    return render_template(
        "auth/register.html",
        form_data=form_data,
        departments=DEPARTMENTS,
        semesters=SEMESTERS,
        sections=SECTIONS,
        academic_years=ACADEMIC_YEARS,
    )


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Log out the authenticated student."""
    logout_student_session()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Initiate a password reset request via timed signed token."""
    if get_authenticated_student():
        return redirect(url_for("dashboard.index"))

    reset_demo_url = None
    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        if not identifier:
            flash("Please enter your registered college email or USN.", "danger")
            return render_template("auth/forgot_password.html")

        student = Student.query.filter(
            (Student.college_email == identifier.lower()) | (Student.usn == identifier.upper())
        ).first()

        if student and student.is_active:
            token = generate_timed_token(
                {"student_id": student.id, "email": student.college_email},
                salt="student-password-reset",
            )
            reset_url = url_for("auth.reset_password", token=token, _external=True)
            email_body = (
                f"Hello {student.full_name} ({student.usn}),\n\n"
                f"We received a password reset request for your Student Leave Portal account.\n"
                f"Use the link below within 30 minutes to set a new password:\n{reset_url}\n\n"
                "If you did not request this, you can safely ignore this message."
            )
            sent = send_email_if_configured(
                student.college_email,
                "Password Reset - Smart Student Leave Portal",
                email_body,
            )
            if not sent and not is_smtp_configured() and current_app.debug:
                reset_demo_url = reset_url

        flash(
            "If a matching student account exists, a password reset link has been generated.",
            "info",
        )

    return render_template("auth/forgot_password.html", reset_demo_url=reset_demo_url)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    """Reset student password using a verified timed token."""
    payload = verify_timed_token(token, salt="student-password-reset", max_age=1800)
    if not payload:
        flash("This password reset link is invalid or has expired.", "danger")
        return redirect(url_for("auth.forgot_password"))

    student = db.session.get(Student, payload.get("student_id"))
    if not student or student.college_email != payload.get("email"):
        flash("Invalid password reset request.", "danger")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        pw_err = validate_password_strength(password)
        if pw_err:
            flash(pw_err, "danger")
            return render_template("auth/reset_password.html", token=token, student=student)
        if password != confirm_password:
            flash("Password and confirm password do not match.", "danger")
            return render_template("auth/reset_password.html", token=token, student=student)

        student.password_hash = hash_password(password)
        create_notification(
            student=student,
            title="Password Updated",
            message="Your student portal password was reset successfully.",
            notification_type="security",
            send_email=True,
        )
        db.session.commit()
        flash("Password reset successfully! Please sign in with your new password.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", token=token, student=student)


@auth_bp.route("/verify-email/<token>")
def verify_email_change(token):
    """Verify and apply a pending college email change."""
    payload = verify_timed_token(token, salt="student-email-change", max_age=3600)
    if not payload:
        flash("Email verification link is invalid or has expired.", "danger")
        return redirect(url_for("auth.login"))

    student = db.session.get(Student, payload.get("student_id"))
    new_email = (payload.get("new_email") or "").strip().lower()
    if not student or not new_email or not EMAIL_PATTERN.match(new_email):
        flash("Invalid email verification request.", "danger")
        return redirect(url_for("auth.login"))

    if student.pending_email != new_email:
        flash("This email verification link is no longer active.", "warning")
        return redirect(url_for("profile.index") if get_authenticated_student() else url_for("auth.login"))

    duplicate = Student.query.filter(
        Student.college_email == new_email, Student.id != student.id
    ).first()
    if duplicate:
        flash("That email address is already linked to another student account.", "danger")
        return redirect(url_for("profile.index") if get_authenticated_student() else url_for("auth.login"))

    student.college_email = new_email
    student.pending_email = None
    student.email_verified = True
    create_notification(
        student=student,
        title="College Email Verified & Updated",
        message=f"Your college email address has been updated to {new_email}.",
        notification_type="security",
        send_email=True,
    )
    db.session.commit()

    flash("Email address verified and updated successfully.", "success")
    if get_authenticated_student():
        return redirect(url_for("profile.index"))
    return redirect(url_for("auth.login"))

"""Assigned student management, profile, leave history, and Excel export routes."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for

from backend.middleware.auth_middleware import mentor_required
from backend.models import LeaveApplication, Student, db
from backend.services.audit_service import record_audit_log
from backend.services.auth_service import DEPARTMENTS
from backend.services.mentee_service import (
    ACADEMIC_YEARS,
    SECTIONS,
    SEMESTERS,
    add_mentee,
    build_mentee_import_template_csv,
    bulk_import_mentees,
    update_mentee,
)
from backend.services.review_service import export_students_excel, get_assigned_students

student_bp = Blueprint("students", __name__, url_prefix="/students")


@student_bp.route("/")
@student_bp.route("/my-mentees")
@mentor_required
def index():
    """My Mentees workspace: view, add, edit, search, and bulk-import assigned students."""
    mentor = g.current_mentor
    search_query = (request.args.get("q") or "").strip()
    department = (request.args.get("department") or "").strip()
    semester = (request.args.get("semester") or "").strip()

    student_rows = get_assigned_students(
        mentor,
        search_query=search_query,
        department=department,
        semester=semester,
    )

    return render_template(
        "students/index.html",
        mentor=mentor,
        student_rows=student_rows,
        search_query=search_query,
        department_filter=department,
        semester_filter=semester,
        departments=DEPARTMENTS,
        semesters=SEMESTERS,
        sections=SECTIONS,
        academic_years=ACADEMIC_YEARS,
    )


@student_bp.route("/add", methods=["POST"])
@mentor_required
def add_mentee_route():
    """Add a single student to My Mentees linked to the authenticated mentor."""
    mentor = g.current_mentor
    student, errors = add_mentee(mentor, request.form.to_dict())
    if errors:
        db.session.rollback()
        for err in errors:
            flash(err, "danger")
        return redirect(url_for("students.index"))

    db.session.commit()
    flash(f"Added {student.full_name} ({student.usn}) to My Mentees.", "success")
    return redirect(url_for("students.index"))


@student_bp.route("/<int:student_id>/edit", methods=["POST"])
@mentor_required
def edit_mentee_route(student_id):
    """Edit details of an owned student in My Mentees."""
    mentor = g.current_mentor
    student, msg, code = update_mentee(mentor, student_id, request.form.to_dict())
    if code == 404:
        db.session.rollback()
        abort(404)
    if code == 403:
        db.session.rollback()
        abort(403)
    if not student:
        db.session.rollback()
        flash(msg, "danger")
        return redirect(url_for("students.index"))

    db.session.commit()
    flash(msg, "success")
    return redirect(url_for("students.index"))


@student_bp.route("/import", methods=["POST"])
@mentor_required
def import_mentees_route():
    """Bulk import mentees from an uploaded CSV or Excel (.xlsx) file."""
    mentor = g.current_mentor
    summary, err = bulk_import_mentees(mentor, request.files.get("import_file"))
    if err:
        db.session.rollback()
        flash(err, "danger")
        return redirect(url_for("students.index"))

    db.session.commit()
    if summary["created_count"] > 0:
        flash(
            f"Successfully imported {summary['created_count']} student(s) into My Mentees.",
            "success",
        )
    if summary["skipped_count"] > 0:
        preview_errors = "; ".join(summary["errors"][:3])
        extra = f" (+{summary['skipped_count'] - 3} more)" if summary["skipped_count"] > 3 else ""
        flash(
            f"Skipped {summary['skipped_count']} duplicate/invalid row(s): {preview_errors}{extra}",
            "warning",
        )
    if summary["created_count"] == 0 and summary["skipped_count"] == 0:
        flash("No valid student rows were found in the uploaded file.", "warning")
    return redirect(url_for("students.index"))


@student_bp.route("/import-template.csv")
@mentor_required
def download_import_template():
    """Download sample CSV template for My Mentees bulk import."""
    return send_file(
        build_mentee_import_template_csv(),
        mimetype="text/csv",
        as_attachment=True,
        download_name="My_Mentees_Import_Template.csv",
    )


@student_bp.route("/export.xlsx")
@mentor_required
def export_excel():
    """Export assigned students roster (filtered or full) to Excel."""
    mentor = g.current_mentor
    search_query = (request.args.get("q") or "").strip()
    department = (request.args.get("department") or "").strip()
    semester = (request.args.get("semester") or "").strip()

    student_rows = get_assigned_students(
        mentor,
        search_query=search_query,
        department=department,
        semester=semester,
    )
    excel_buf = export_students_excel(mentor, student_rows)

    record_audit_log(
        actor_id=mentor.mentor_id,
        actor_role="mentor",
        action="STUDENT_ROSTER_EXPORTED",
        target_type="mentor",
        target_id=mentor.mentor_id,
        details=f"Exported {len(student_rows)} assigned student(s) to Excel.",
    )
    db.session.commit()

    return send_file(
        excel_buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"Assigned_Students_{mentor.mentor_id}.xlsx",
    )


@student_bp.route("/<int:student_id>")
@mentor_required
def detail(student_id):
    """View assigned student profile, leave statistics, and full leave history."""
    mentor = g.current_mentor
    student = Student.query.filter_by(id=student_id).first_or_404()
    if student.mentor_id != mentor.mentor_id:
        abort(403)

    applications = (
        LeaveApplication.query.filter_by(student_id=student.id, mentor_id=mentor.mentor_id)
        .order_by(LeaveApplication.submitted_at.desc())
        .all()
    )
    stats = {
        "total": len(applications),
        "approved": sum(1 for a in applications if a.status == "Approved"),
        "pending": sum(1 for a in applications if a.status in {"Pending", "Under Review"}),
        "rejected": sum(1 for a in applications if a.status == "Rejected"),
        "resubmission": sum(1 for a in applications if a.status == "Resubmission Required"),
        "approved_days": sum(float(a.total_days) for a in applications if a.status == "Approved"),
    }

    return render_template(
        "students/detail.html",
        mentor=mentor,
        student=student,
        applications=applications,
        stats=stats,
    )

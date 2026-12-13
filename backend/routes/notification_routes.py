"""Student notifications module routes."""

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from backend.models import Notification, db
from backend.services.auth_service import student_required

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.route("/")
@student_required
def index():
    """List all notifications for the authenticated student."""
    student = g.current_student
    filter_mode = (request.args.get("filter") or "all").strip().lower()

    query = Notification.query.filter_by(student_id=student.id)
    if filter_mode == "unread":
        query = query.filter_by(is_read=False)

    items = query.order_by(Notification.created_at.desc()).all()
    unread_count = Notification.query.filter_by(student_id=student.id, is_read=False).count()

    return render_template(
        "notifications/index.html",
        student=student,
        notifications=items,
        unread_count=unread_count,
        filter_mode=filter_mode,
    )


@notifications_bp.route("/<int:notif_id>/read", methods=["POST"])
@student_required
def mark_read(notif_id):
    """Mark a single notification as read (owned by the student)."""
    student = g.current_student
    notif = Notification.query.filter_by(id=notif_id).first_or_404()
    if notif.student_id != student.id:
        abort(403)

    notif.is_read = True
    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "id": notif.id})

    flash("Notification marked as read.", "info")
    return redirect(request.referrer or url_for("notifications.index"))


@notifications_bp.route("/mark-all-read", methods=["POST"])
@student_required
def mark_all_read():
    """Mark all student notifications as read."""
    student = g.current_student
    Notification.query.filter_by(student_id=student.id, is_read=False).update({"is_read": True})
    db.session.commit()
    flash("All notifications marked as read.", "success")
    return redirect(url_for("notifications.index"))

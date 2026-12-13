"""Mentor Portal internal notification routes."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from backend.middleware.auth_middleware import mentor_required
from backend.models import MentorNotification, db
from backend.services.notification_service import sync_mentor_notifications

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.route("/")
@mentor_required
def index():
    """Sync and display internal mentor notifications."""
    mentor = g.current_mentor
    sync_mentor_notifications(mentor)
    filter_mode = (request.args.get("filter") or "").strip()

    query = MentorNotification.query.filter_by(mentor_id=mentor.mentor_id)
    if filter_mode == "unread":
        query = query.filter_by(is_read=False)

    items = query.order_by(MentorNotification.created_at.desc()).all()
    unread_count = MentorNotification.query.filter_by(
        mentor_id=mentor.mentor_id, is_read=False
    ).count()

    return render_template(
        "notifications/index.html",
        mentor=mentor,
        notifications=items,
        unread_count=unread_count,
        filter_mode=filter_mode,
    )


@notifications_bp.route("/<int:notif_id>/read", methods=["POST"])
@mentor_required
def mark_read(notif_id):
    """Mark a single mentor notification as read."""
    mentor = g.current_mentor
    notif = db.session.get(MentorNotification, notif_id)
    if not notif:
        abort(404)
    if notif.mentor_id != mentor.mentor_id:
        abort(403)
    notif.is_read = True
    db.session.commit()
    return redirect(request.referrer or url_for("notifications.index"))


@notifications_bp.route("/mark-all-read", methods=["POST"])
@mentor_required
def mark_all_read():
    """Mark all mentor notifications as read."""
    mentor = g.current_mentor
    MentorNotification.query.filter_by(mentor_id=mentor.mentor_id, is_read=False).update(
        {"is_read": True}
    )
    db.session.commit()
    flash("All mentor notifications marked as read.", "success")
    return redirect(request.referrer or url_for("notifications.index"))

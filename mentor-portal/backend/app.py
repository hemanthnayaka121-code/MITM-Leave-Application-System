"""Flask application factory for the separate Mentor Management & Approval Portal."""

import sys
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

MENTOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
if str(MENTOR_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(MENTOR_PORTAL_DIR))

from config.settings import get_config
from backend.middleware.auth_middleware import get_authenticated_mentor
from backend.models import LeaveApplication, MentorNotification, db
from backend.routes.api_routes import api_bp
from backend.routes.application_routes import application_bp
from backend.routes.auth_routes import auth_bp
from backend.routes.dashboard_routes import dashboard_bp
from backend.routes.notification_routes import notifications_bp
from backend.routes.profile_routes import profile_bp
from backend.routes.student_routes import student_bp

csrf = CSRFProtect()


def create_app(config_override=None):
    """Create and configure the Mentor Portal Flask application."""
    app = Flask(
        __name__,
        template_folder="../frontend/templates",
        static_folder="../frontend/static",
    )
    app.config.from_object(get_config())
    if config_override:
        app.config.update(config_override)

    Path(app.config["MENTOR_PROFILE_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    if config_override and "UPLOAD_ROOT" in config_override and "MENTOR_SIGNATURE_UPLOAD_DIR" not in config_override:
        app.config["MENTOR_SIGNATURE_UPLOAD_DIR"] = Path(app.config["UPLOAD_ROOT"]) / "mentor_signatures"
    sig_dir = app.config.get("MENTOR_SIGNATURE_UPLOAD_DIR") or (Path(app.config["UPLOAD_ROOT"]) / "mentor_signatures")
    app.config["MENTOR_SIGNATURE_UPLOAD_DIR"] = sig_dir
    Path(sig_dir).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(application_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_portal_context():
        mentor = get_authenticated_mentor()
        unread_count = 0
        pending_count = 0
        if mentor:
            unread_count = MentorNotification.query.filter_by(
                mentor_id=mentor.mentor_id, is_read=False
            ).count()
            pending_count = LeaveApplication.query.filter(
                LeaveApplication.mentor_id == mentor.mentor_id,
                LeaveApplication.status.in_(["Pending", "Under Review"]),
            ).count()
        return {
            "current_mentor": mentor,
            "unread_notifications_count": unread_count,
            "pending_applications_count": pending_count,
            "portal_name": app.config.get("PORTAL_NAME", "Mentor Management & Approval Portal"),
            "college_name": app.config.get("COLLEGE_NAME", "Maharaja Institute of Technology Mysuru"),
        }

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.endpoint and not request.endpoint.startswith("static"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({"error": f"CSRF token missing or invalid: {error.description}"}), 400
        flash(f"Security token expired or invalid ({error.description}). Please try again.", "warning")
        return redirect(request.referrer or "/")

    @app.errorhandler(403)
    def handle_403(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Forbidden access."}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def handle_404(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def handle_413(_error):
        flash("Uploaded file exceeds the allowed size limit.", "danger")
        return redirect(request.referrer or "/")

    @app.errorhandler(500)
    def handle_500(_error):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error."}), 500
        return render_template("errors/500.html"), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5001, debug=True)

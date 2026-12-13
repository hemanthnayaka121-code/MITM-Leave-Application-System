"""Flask application factory for the Smart Student Leave Application System."""

import sys
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.settings import get_config
from backend.models import Notification, db
from backend.routes.api_routes import api_bp
from backend.routes.auth_routes import auth_bp
from backend.routes.dashboard_routes import dashboard_bp
from backend.routes.document_routes import document_bp
from backend.routes.leave_routes import leave_bp
from backend.routes.notification_routes import notifications_bp
from backend.routes.profile_routes import profile_bp
from backend.services.auth_service import get_authenticated_student

csrf = CSRFProtect()


def create_app(config_override=None):
    """Create and configure the Flask application instance."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(get_config())
    if config_override:
        app.config.update(config_override)

    # Ensure private upload directories exist
    Path(app.config["DOCUMENT_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["CERTIFICATE_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["PROFILE_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)

    # Register blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(leave_bp)
    app.register_blueprint(document_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_portal_context():
        student = get_authenticated_student()
        unread_count = 0
        if student:
            unread_count = Notification.query.filter_by(
                student_id=student.id, is_read=False
            ).count()
        return {
            "current_student": student,
            "unread_notifications_count": unread_count,
            "portal_name": app.config.get("PORTAL_NAME", "Smart Student Leave Portal"),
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
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def handle_404(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def handle_413(_error):
        flash("Total upload size exceeds the allowed 15 MB limit.", "danger")
        return redirect(request.referrer or "/leave/apply")

    @app.errorhandler(500)
    def handle_500(_error):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5000, debug=True)

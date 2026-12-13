"""Flask application factory for the separate Attendance Coordinator Portal."""

import sys
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

COORDINATOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
if str(COORDINATOR_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(COORDINATOR_PORTAL_DIR))

from config.settings import get_config
from backend.middleware.auth_middleware import get_authenticated_coordinator
from backend.models import EventCertificate, Mentor, Student, db
from backend.routes.api_routes import api_bp
from backend.routes.auth_routes import auth_bp
from backend.routes.dashboard_routes import dashboard_bp
from backend.routes.section_routes import sections_bp

csrf = CSRFProtect()


def create_app(config_override=None):
    """Create and configure the independent Attendance Coordinator Portal Flask app."""
    app = Flask(
        __name__,
        template_folder="../frontend/templates",
        static_folder="../frontend/static",
    )
    app.config.from_object(get_config())
    if config_override:
        app.config.update(config_override)

    Path(app.config["COORDINATOR_SIGNATURE_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(sections_bp)
    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_portal_context():
        coordinator = get_authenticated_coordinator()
        mentors_count = 0
        students_count = 0
        certs_count = 0
        if coordinator:
            mentors_count = Mentor.query.filter_by(department=coordinator.department).count()
            students_count = Student.query.filter_by(department=coordinator.department).count()
            certs_count = (
                EventCertificate.query.join(Student, EventCertificate.student_id == Student.id)
                .filter(
                    Student.department == coordinator.department,
                    EventCertificate.verification_status == "Pending",
                )
                .count()
            )
        return {
            "current_coordinator": coordinator,
            "dept_mentors_count": mentors_count,
            "dept_students_count": students_count,
            "dept_certs_count": certs_count,
            "portal_name": app.config.get("PORTAL_NAME", "Attendance Coordinator Portal"),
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

    @app.errorhandler(500)
    def handle_500(_error):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error."}), 500
        return render_template("errors/500.html"), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5003, debug=True)

"""Department-level RBAC and session authentication middleware for the HOD Portal."""

from functools import wraps

from flask import abort, flash, g, jsonify, redirect, request, session, url_for

from backend.models import HOD


def get_authenticated_hod():
    """Load the active HOD strictly from server-side session."""
    hod_id = session.get("hod_id")
    role = session.get("role")
    if not hod_id or role != "hod":
        return None
    return HOD.query.filter_by(hod_id=hod_id, status="active").first()


def hod_required(view_func):
    """Protect HOD HTML routes from unauthenticated or wrong-role access."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        hod_id = session.get("hod_id")
        role = session.get("role")
        if not hod_id:
            flash("Please sign in with your HOD credentials to continue.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        if role != "hod":
            abort(403)
        hod = HOD.query.filter_by(hod_id=hod_id, status="active").first()
        if not hod:
            session.clear()
            flash("Your HOD session is invalid or inactive. Please sign in again.", "warning")
            return redirect(url_for("auth.login"))
        g.current_hod = hod
        return view_func(*args, **kwargs)

    return wrapped


def api_hod_required(view_func):
    """Protect HOD JSON API routes strictly from authenticated session identity."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        hod_id = session.get("hod_id")
        role = session.get("role")
        if not hod_id:
            return jsonify({"error": "Authentication required. Please sign in as an HOD."}), 401
        if role != "hod":
            return jsonify({"error": "Forbidden. HOD role required."}), 403
        hod = HOD.query.filter_by(hod_id=hod_id, status="active").first()
        if not hod:
            session.clear()
            return jsonify({"error": "Invalid or inactive HOD session."}), 401
        g.current_hod = hod
        return view_func(*args, **kwargs)

    return wrapped

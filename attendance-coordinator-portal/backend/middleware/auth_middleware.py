"""Session authentication, RBAC, and login rate limiting for the Attendance Coordinator Portal."""

import time
from collections import defaultdict, deque
from functools import wraps

from flask import abort, flash, g, jsonify, redirect, request, session, url_for

from backend.models import AttendanceCoordinator


class LoginRateLimiter:
    """In-memory sliding-window login brute-force limiter."""

    def __init__(self):
        self._attempts = defaultdict(deque)

    def _prune(self, key: str, window_seconds: int, now: float):
        q = self._attempts[key]
        cutoff = now - window_seconds
        while q and q[0] < cutoff:
            q.popleft()

    def is_limited(self, key: str, max_attempts: int, window_seconds: int):
        now = time.monotonic()
        self._prune(key, window_seconds, now)
        q = self._attempts[key]
        if len(q) >= max_attempts:
            retry_after = max(1, int(window_seconds - (now - q[0])))
            return True, retry_after
        return False, 0

    def record_failure(self, key: str, window_seconds: int):
        now = time.monotonic()
        self._prune(key, window_seconds, now)
        self._attempts[key].append(now)

    def reset(self, key: str):
        self._attempts.pop(key, None)

    def clear_all(self):
        self._attempts.clear()


login_rate_limiter = LoginRateLimiter()


def make_rate_limit_key(prefix: str, identifier: str) -> str:
    ip = request.remote_addr or "unknown"
    ident = (identifier or "").strip().lower()
    return f"{prefix}:{ip}:{ident}"


def get_authenticated_coordinator():
    """Load the active Attendance Coordinator strictly from server-side session."""
    coord_id = session.get("coordinator_id")
    role = session.get("role")
    if not coord_id or role != "attendance_coordinator":
        return None
    return AttendanceCoordinator.query.filter_by(coordinator_id=coord_id, status="active").first()


def coordinator_required(view_func):
    """Protect Attendance Coordinator HTML routes from unauthenticated or wrong-role access."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        coord_id = session.get("coordinator_id")
        role = session.get("role")
        if not coord_id:
            flash("Please sign in with your Attendance Coordinator credentials to continue.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        if role != "attendance_coordinator":
            abort(403)
        coordinator = AttendanceCoordinator.query.filter_by(
            coordinator_id=coord_id, status="active"
        ).first()
        if not coordinator:
            session.clear()
            flash("Your Attendance Coordinator session is invalid or inactive. Please sign in again.", "warning")
            return redirect(url_for("auth.login"))
        g.current_coordinator = coordinator
        return view_func(*args, **kwargs)

    return wrapped


def api_coordinator_required(view_func):
    """Protect Attendance Coordinator JSON API routes strictly from authenticated session identity."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        coord_id = session.get("coordinator_id")
        role = session.get("role")
        if not coord_id:
            return jsonify({"error": "Authentication required. Please sign in as an Attendance Coordinator."}), 401
        if role != "attendance_coordinator":
            return jsonify({"error": "Forbidden. Attendance Coordinator role required."}), 403
        coordinator = AttendanceCoordinator.query.filter_by(
            coordinator_id=coord_id, status="active"
        ).first()
        if not coordinator:
            session.clear()
            return jsonify({"error": "Invalid or inactive Attendance Coordinator session."}), 401
        g.current_coordinator = coordinator
        return view_func(*args, **kwargs)

    return wrapped

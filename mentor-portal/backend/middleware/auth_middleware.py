"""RBAC session guards and login rate-limiting middleware for the Mentor Portal."""

import time
from collections import defaultdict, deque
from functools import wraps
from threading import Lock

from flask import abort, flash, g, jsonify, redirect, request, session, url_for

from backend.models import Mentor


class LoginRateLimiter:
    """Thread-safe sliding-window login rate limiter keyed by IP + identifier."""

    def __init__(self):
        self._attempts = defaultdict(deque)
        self._lock = Lock()

    def _prune(self, key: str, window_seconds: int, now: float):
        dq = self._attempts[key]
        cutoff = now - window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        if not dq:
            self._attempts.pop(key, None)

    def is_limited(self, key: str, max_attempts: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            self._prune(key, window_seconds, now)
            dq = self._attempts.get(key)
            if dq and len(dq) >= max_attempts:
                retry_after = max(1, int(window_seconds - (now - dq[0])))
                return True, retry_after
            return False, 0

    def record_failure(self, key: str, window_seconds: int):
        now = time.monotonic()
        with self._lock:
            self._prune(key, window_seconds, now)
            self._attempts[key].append(now)

    def reset(self, key: str):
        with self._lock:
            self._attempts.pop(key, None)

    def clear_all(self):
        with self._lock:
            self._attempts.clear()


login_rate_limiter = LoginRateLimiter()


def make_rate_limit_key(scope: str, identifier: str) -> str:
    ip = (request.remote_addr or "unknown").strip()
    ident = (identifier or "").strip().lower()
    return f"{scope}:{ip}:{ident}"


def get_authenticated_mentor():
    """Load the active Mentor strictly from server-side session."""
    mentor_id = session.get("mentor_id")
    role = session.get("role")
    if not mentor_id or role != "mentor":
        return None
    return Mentor.query.filter_by(mentor_id=mentor_id, status="active").first()


def mentor_required(view_func):
    """Protect Mentor HTML routes from unauthenticated or wrong-role requests."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        mentor_id = session.get("mentor_id")
        role = session.get("role")
        if not mentor_id:
            flash("Please sign in with your Mentor credentials to continue.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        if role != "mentor":
            abort(403)
        mentor = Mentor.query.filter_by(mentor_id=mentor_id, status="active").first()
        if not mentor:
            session.clear()
            flash("Your mentor session is invalid or inactive. Please sign in again.", "warning")
            return redirect(url_for("auth.login"))
        g.current_mentor = mentor
        return view_func(*args, **kwargs)

    return wrapped


def api_mentor_required(view_func):
    """Protect Mentor REST API routes strictly from authenticated session identity."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        mentor_id = session.get("mentor_id")
        role = session.get("role")
        if not mentor_id:
            return jsonify({"error": "Authentication required. Please sign in as a mentor."}), 401
        if role != "mentor":
            return jsonify({"error": "Forbidden. Mentor role required."}), 403
        mentor = Mentor.query.filter_by(mentor_id=mentor_id, status="active").first()
        if not mentor:
            session.clear()
            return jsonify({"error": "Invalid or inactive mentor session."}), 401
        g.current_mentor = mentor
        return view_func(*args, **kwargs)

    return wrapped

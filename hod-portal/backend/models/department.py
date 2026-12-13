"""Department reference model linking departments, mentors, and HODs."""

import re
from datetime import datetime, timezone

from . import db

STANDARD_DEPARTMENT_CODES = {
    "Computer Science & Engineering": "CSE",
    "Information Science & Engineering": "ISE",
    "Artificial Intelligence & Machine Learning": "AIML",
    "Electronics & Communication Engineering": "ECE",
    "Computer & Engineering": "CE",
    "Electrical & Electronics Engineering": "EEE",
    "Mechanical Engineering": "ME",
    "Civil Engineering": "CV",
    "Robotics & Automation": "RA",
}


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def derive_department_code(department_name: str) -> str:
    """Return a clean uppercase department code for a department name."""
    cleaned = (department_name or "").strip()
    if cleaned in STANDARD_DEPARTMENT_CODES:
        return STANDARD_DEPARTMENT_CODES[cleaned]
    words = [w for w in re.split(r"[^A-Za-z0-9]+", cleaned) if w and w.lower() not in {"and", "of", "the"}]
    code = "".join(w[0].upper() for w in words[:5]) or "DEPT"
    return code[:20]


class Department(db.Model):
    """Shared departments table linking Department ID <-> HOD ID <-> Mentors."""

    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    department_code = db.Column(db.String(20), nullable=False, unique=True)
    department_name = db.Column(db.String(100), nullable=False, unique=True, index=True)
    hod_id = db.Column(db.String(40), nullable=True, unique=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @classmethod
    def get_or_create(cls, department_name: str, hod_id: str = None):
        """Find or create a Department row safely without creating duplicates."""
        name = (department_name or "").strip()
        if not name:
            return None
        dept = cls.query.filter_by(department_name=name).first()
        if not dept:
            base_code = derive_department_code(name)
            code = base_code
            suffix = 1
            while cls.query.filter_by(department_code=code).first():
                suffix += 1
                code = f"{base_code[:16]}{suffix}"
            dept = cls(department_code=code, department_name=name, hod_id=hod_id)
            db.session.add(dept)
            db.session.flush()
        elif hod_id and dept.hod_id != hod_id:
            dept.hod_id = hod_id
        return dept

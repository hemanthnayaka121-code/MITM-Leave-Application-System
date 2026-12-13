"""Authorized mentor seeding script for institutional mentor records."""

import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import create_app
from backend.models import Mentor, db

DEFAULT_MENTORS = [
    {
        "mentor_id": "MNT101",
        "mentor_name": "Dr. Rajeshwari Kulkarni",
        "email": "rajeshwari.kulkarni@college.edu",
        "department": "Computer Science & Engineering",
        "password": "MentorPass101!",
        "status": "active",
    },
    {
        "mentor_id": "MNT102",
        "mentor_name": "Prof. Karthik Hegde",
        "email": "karthik.hegde@college.edu",
        "department": "Information Science & Engineering",
        "password": "MentorPass102!",
        "status": "active",
    },
    {
        "mentor_id": "MNT103",
        "mentor_name": "Prof. Ananya Deshmukh",
        "email": "ananya.deshmukh@college.edu",
        "department": "Artificial Intelligence & Machine Learning",
        "password": "MentorPass103!",
        "status": "active",
    },
    {
        "mentor_id": "MNT104",
        "mentor_name": "Dr. Suresh Bhat",
        "email": "suresh.bhat@college.edu",
        "department": "Electronics & Communication Engineering",
        "password": "MentorPass104!",
        "status": "active",
    },
    {
        "mentor_id": "MNT105",
        "mentor_name": "Prof. Meghana Rao",
        "email": "meghana.rao@college.edu",
        "department": "Computer & Engineering",
        "password": "MentorPass105!",
        "status": "active",
    },
    {
        "mentor_id": "MNT999",
        "mentor_name": "Prof. Former Mentor (Inactive)",
        "email": "inactive.mentor@college.edu",
        "department": "Mechanical Engineering",
        "password": "MentorPass999!",
        "status": "inactive",
    },
]


def seed_mentors():
    """Insert initial mentor records if they do not already exist."""
    created_count = 0
    for item in DEFAULT_MENTORS:
        existing = db.session.get(Mentor, item["mentor_id"])
        if not existing:
            mentor = Mentor(
                mentor_id=item["mentor_id"],
                mentor_name=item["mentor_name"],
                email=item["email"],
                department=item["department"],
                password_hash=generate_password_hash(item["password"]),
                status=item["status"],
            )
            db.session.add(mentor)
            created_count += 1
    db.session.commit()
    return created_count


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        count = seed_mentors()
        print(f"Seeded {count} mentor record(s). Total mentors: {Mentor.query.count()}")

"""Tests for Attendance Coordinator Portal auth, digital signature, Step 2 verification, and 4-portal unified PDF."""

import importlib
import io
import re
import struct
import sys
import zlib
from datetime import date, timedelta
from pathlib import Path

import pymupdf
import pytest
from reportlab.pdfgen import canvas as rl_canvas
from werkzeug.security import generate_password_hash

COORDINATOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = COORDINATOR_PORTAL_DIR.parent
MENTOR_PORTAL_DIR = WORKSPACE_ROOT / "mentor-portal"
HOD_PORTAL_DIR = WORKSPACE_ROOT / "hod-portal"
if str(COORDINATOR_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(COORDINATOR_PORTAL_DIR))

from backend.app import create_app
from backend.middleware.auth_middleware import login_rate_limiter
from backend.models import (
    AttendanceCoordinator,
    CoordinatorAuditLog,
    Department,
    Mentor,
    Student,
    db,
)


def _make_sample_signature_png(width: int = 24, height: int = 12, rgb: bytes = b"\x0f\x29\x4a") -> bytes:
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + (rgb * width) for _ in range(height))
    idat = zlib.compress(raw)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _make_sample_signature_pdf(text: str = "Signature") -> bytes:
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(220, 80))
    c.setFont("Helvetica-Oblique", 16)
    c.drawString(20, 35, text)
    c.save()
    buf.seek(0)
    return buf.read()


def _create_isolated_portal_app(root_dir: Path, config_override: dict):
    saved_modules = {
        k: v
        for k, v in sys.modules.items()
        if k == "backend" or k.startswith("backend.") or k == "config" or k.startswith("config.")
    }
    for k in list(saved_modules):
        sys.modules.pop(k, None)

    sys.path.insert(0, str(root_dir))
    try:
        app_mod = importlib.import_module("backend.app")
        models_mod = importlib.import_module("backend.models")
        return app_mod.create_app(config_override), models_mod.db
    finally:
        if str(root_dir) in sys.path:
            sys.path.remove(str(root_dir))
        for k in [
            m
            for m in list(sys.modules)
            if m == "backend" or m.startswith("backend.") or m == "config" or m.startswith("config.")
        ]:
            sys.modules.pop(k, None)
        sys.modules.update(saved_modules)


def extract_csrf(html_bytes: bytes) -> str:
    html = html_bytes.decode("utf-8", errors="ignore")
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert match, "CSRF token not found in HTML response"
    return match.group(1)


def get_api_csrf(client) -> str:
    res = client.get("/api/csrf-token")
    assert res.status_code == 200
    return res.get_json()["csrf_token"]


@pytest.fixture
def coord_env(tmp_path):
    """Create isolated SQLite database for Attendance Coordinator Portal testing."""
    login_rate_limiter.clear_all()
    db_path = tmp_path / "coord_shared.sqlite"
    coord_uploads = tmp_path / "coord_uploads"
    shared_uploads = tmp_path / "student_uploads"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_ROOT": coord_uploads,
            "COORDINATOR_SIGNATURE_UPLOAD_DIR": coord_uploads / "coordinator_signatures",
            "SHARED_UPLOAD_ROOT": shared_uploads,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-coordinator-secret",
            "COORDINATOR_ID_PREFIX": "MITM-AC",
            "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": 4,
            "LOGIN_RATE_LIMIT_WINDOW_SECONDS": 300,
        }
    )
    with app.app_context():
        db.create_all()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()
    login_rate_limiter.clear_all()


@pytest.fixture
def four_portal_env(tmp_path):
    """Shared SQLite DB & private upload roots across all 4 independent portals."""
    login_rate_limiter.clear_all()
    db_path = tmp_path / "shared_four_portals.sqlite"
    shared_uploads = tmp_path / "student_uploads"
    mentor_uploads = tmp_path / "mentor_uploads"
    hod_uploads = tmp_path / "hod_uploads"
    coord_uploads = tmp_path / "coord_uploads"

    coord_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "SHARED_UPLOAD_ROOT": shared_uploads,
            "UPLOAD_ROOT": coord_uploads,
            "COORDINATOR_SIGNATURE_UPLOAD_DIR": coord_uploads / "coordinator_signatures",
            "MENTOR_UPLOAD_ROOT": mentor_uploads,
            "HOD_UPLOAD_ROOT": hod_uploads,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-coord-secret",
            "COORDINATOR_ID_PREFIX": "MITM-AC",
        }
    )
    with coord_app.app_context():
        db.create_all()

    student_app, student_db = _create_isolated_portal_app(
        WORKSPACE_ROOT,
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_ROOT": shared_uploads,
            "MENTOR_UPLOAD_ROOT": mentor_uploads,
            "HOD_UPLOAD_ROOT": hod_uploads,
            "COORDINATOR_UPLOAD_ROOT": coord_uploads,
            "DOCUMENT_UPLOAD_DIR": shared_uploads / "documents",
            "CERTIFICATE_UPLOAD_DIR": shared_uploads / "certificates",
            "PROFILE_UPLOAD_DIR": shared_uploads / "profiles",
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-student-secret",
        },
    )
    with student_app.app_context():
        student_db.create_all()

    mentor_app, mentor_db = _create_isolated_portal_app(
        MENTOR_PORTAL_DIR,
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_ROOT": mentor_uploads,
            "MENTOR_PROFILE_UPLOAD_DIR": mentor_uploads / "mentor_profiles",
            "MENTOR_SIGNATURE_UPLOAD_DIR": mentor_uploads / "mentor_signatures",
            "MENTOR_UPLOAD_ROOT": mentor_uploads,
            "HOD_UPLOAD_ROOT": hod_uploads,
            "SHARED_UPLOAD_ROOT": shared_uploads,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-mentor-secret",
            "MENTOR_ID_PREFIX": "MITM-M",
        },
    )
    with mentor_app.app_context():
        mentor_db.create_all()

    hod_app, hod_db = _create_isolated_portal_app(
        HOD_PORTAL_DIR,
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "SHARED_UPLOAD_ROOT": shared_uploads,
            "UPLOAD_ROOT": hod_uploads,
            "MENTOR_UPLOAD_ROOT": mentor_uploads,
            "HOD_UPLOAD_ROOT": hod_uploads,
            "HOD_SIGNATURE_UPLOAD_DIR": hod_uploads / "hod_signatures",
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-hod-secret",
        },
    )
    with hod_app.app_context():
        hod_db.create_all()

    yield {
        "coord_app": coord_app,
        "student_app": student_app,
        "mentor_app": mentor_app,
        "hod_app": hod_app,
        "shared_uploads": shared_uploads,
    }

    with coord_app.app_context():
        db.session.remove()
        db.drop_all()
    login_rate_limiter.clear_all()


def test_coordinator_auth_mandatory_signature_and_eight_sidebar_sections(coord_env):
    app = coord_env
    c = app.test_client()

    # Protected routes redirect / return 401 when unauthenticated
    for path in (
        "/dashboard",
        "/mentors/",
        "/students/",
        "/certificates/pending",
        "/documents/verified",
        "/documents/rejected",
        "/reports/",
        "/profile/",
    ):
        assert c.get(path).status_code == 302
    assert c.get("/api/coordinator/profile").status_code == 401

    # Registration WITHOUT signature must fail
    c_api = app.test_client()
    no_sig = c_api.post(
        "/api/coordinator/register",
        headers={"X-CSRFToken": get_api_csrf(c_api)},
        json={
            "full_name": "Prof. No Sig",
            "email": "nosig@college.edu",
            "mobile_number": "9876543210",
            "department": "Computer Science & Engineering",
            "password": "CoordPassword1",
            "confirm_password": "CoordPassword1",
        },
    )
    assert no_sig.status_code == 400
    assert "signature" in no_sig.get_json()["error"].lower()

    # Seed shared Mentor and Student rows for CSE and ISE without duplicates
    with app.app_context():
        m_cse = Mentor(
            mentor_id="MITM-M001",
            employee_id="EMP-M01",
            mentor_name="Dr. Priya Deshpande",
            email="priya.m@college.edu",
            mobile_number="9876543210",
            department="Computer Science & Engineering",
            designation="Professor",
            password_hash=generate_password_hash("MentorPass1"),
            status="active",
        )
        m_ise = Mentor(
            mentor_id="MITM-M002",
            employee_id="EMP-M02",
            mentor_name="Prof. Vikram Rao",
            email="vikram.m@college.edu",
            mobile_number="9876543211",
            department="Information Science & Engineering",
            designation="Associate Professor",
            password_hash=generate_password_hash("MentorPass1"),
            status="active",
        )
        db.session.add_all([m_cse, m_ise])
        db.session.flush()
        db.session.add_all(
            [
                Student(
                    full_name="Aarav Sharma",
                    usn="4SF23CS001",
                    department="Computer Science & Engineering",
                    semester="5th",
                    section="A",
                    academic_year="2026-27",
                    college_name="Maharaja Institute of Technology Mysuru",
                    college_email="aarav@college.edu",
                    mobile_number="9876500001",
                    mentor_id="MITM-M001",
                    password_hash=generate_password_hash("StudPass1"),
                ),
                Student(
                    full_name="Neha Patil",
                    usn="4SF23IS001",
                    department="Information Science & Engineering",
                    semester="5th",
                    section="A",
                    academic_year="2026-27",
                    college_name="Maharaja Institute of Technology Mysuru",
                    college_email="neha@college.edu",
                    mobile_number="9876500002",
                    mentor_id="MITM-M002",
                    password_hash=generate_password_hash("StudPass1"),
                ),
            ]
        )
        db.session.commit()

    # Register CSE Attendance Coordinator via HTML form WITH mandatory signature
    reg_page = c.get("/register")
    assert reg_page.status_code == 200
    assert b"Official Digital Signature" in reg_page.data
    reg_res = c.post(
        "/register",
        data={
            "csrf_token": extract_csrf(reg_page.data),
            "full_name": "Prof. Arun Kulkarni",
            "email": "arun.ac@college.edu",
            "mobile_number": "9876543210",
            "department": "Computer Science & Engineering",
            "password": "CoordPassword1",
            "confirm_password": "CoordPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "arun_sig.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert reg_res.status_code == 200
    assert b"MITM-AC-CSE-01" in reg_res.data

    # Default single active coordinator per department: second CSE registration without reassignment is blocked
    dup_dept = c_api.post(
        "/api/coordinator/register",
        headers={"X-CSRFToken": get_api_csrf(c_api)},
        data={
            "full_name": "Prof. Second CSE",
            "email": "second.cse@college.edu",
            "mobile_number": "9876543212",
            "department": "Computer Science & Engineering",
            "password": "CoordPassword1",
            "confirm_password": "CoordPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "second_sig.png"),
        },
        content_type="multipart/form-data",
    )
    assert dup_dept.status_code == 409
    assert "already has an active attendance coordinator" in dup_dept.get_json()["error"].lower()

    # Sign in with generated Coordinator ID & verify locked signature notice in My Profile
    login_page = c.get("/login")
    login_res = c.post(
        "/login",
        data={
            "csrf_token": extract_csrf(login_page.data),
            "identifier": "MITM-AC-CSE-01",
            "password": "CoordPassword1",
        },
        follow_redirects=True,
    )
    assert login_res.status_code == 200
    assert b"Prof. Arun Kulkarni" in login_res.data
    assert b"MITM-AC-CSE-01" in login_res.data

    for label in (
        b"Dashboard",
        b"Department Mentors",
        b"Student Records",
        b"Pending Certificates",
        b"Verified Documents",
        b"Rejected Documents",
        b"Reports",
        b"My Profile",
    ):
        assert label in login_res.data

    mentors_page = c.get("/mentors/")
    assert b"Dr. Priya Deshpande" in mentors_page.data
    assert b"Prof. Vikram Rao" not in mentors_page.data

    students_page = c.get("/students/")
    assert b"Aarav Sharma" in students_page.data
    assert b"Neha Patil" not in students_page.data

    profile_page = c.get("/profile/")
    assert profile_page.status_code == 200
    assert b"Registered &amp; Permanently Locked" in profile_page.data
    assert b"Delete Signature" not in profile_page.data


def test_coordinator_reassignment_profile_update_and_rate_limit(coord_env):
    app = coord_env
    c = app.test_client()

    csrf = get_api_csrf(c)
    reg_res = c.post(
        "/api/coordinator/register",
        headers={"X-CSRFToken": csrf},
        data={
            "full_name": "Prof. Meera Nair",
            "email": "meera.cse@college.edu",
            "mobile_number": "9876543215",
            "department": "Computer Science & Engineering",
            "password": "CoordPassword1",
            "confirm_password": "CoordPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "meera_sig.png"),
        },
        content_type="multipart/form-data",
    )
    assert reg_res.status_code == 201
    coord1_id = reg_res.get_json()["coordinator"]["coordinator_id"]
    assert coord1_id == "MITM-AC-CSE-01"
    assert reg_res.get_json()["coordinator"]["has_signature"] is True

    # Rate limit after repeated invalid logins
    for _ in range(4):
        bad = c.post(
            "/api/coordinator/login",
            headers={"X-CSRFToken": csrf},
            json={"identifier": coord1_id, "password": "WrongPassword9"},
        )
        assert bad.status_code == 401
    limited = c.post(
        "/api/coordinator/login",
        headers={"X-CSRFToken": csrf},
        json={"identifier": coord1_id, "password": "CoordPassword1"},
    )
    assert limited.status_code == 429

    login_rate_limiter.clear_all()
    assert (
        c.post(
            "/api/coordinator/login",
            headers={"X-CSRFToken": csrf},
            json={"identifier": "meera.cse@college.edu", "password": "CoordPassword1"},
        ).status_code
        == 200
    )

    # Reassign department coordinator with mandatory replacement signature
    reassign_res = c.post(
        "/api/coordinator/reassign",
        headers={"X-CSRFToken": get_api_csrf(c)},
        data={
            "full_name": "Prof. Karthik Hegde",
            "email": "karthik.cse@college.edu",
            "mobile_number": "9876543218",
            "password": "CoordPassword2",
            "confirm_password": "CoordPassword2",
            "reassignment_reason": "Departmental semester duty rotation.",
            "signature_file": (io.BytesIO(_make_sample_signature_pdf("Prof. Karthik Hegde")), "karthik_sig.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert reassign_res.status_code == 200
    new_coord = reassign_res.get_json()["new_coordinator"]
    assert new_coord["coordinator_id"] == "MITM-AC-CSE-02"
    assert new_coord["status"] == "active"
    assert new_coord["has_signature"] is True

    old_login = c.post(
        "/api/coordinator/login",
        headers={"X-CSRFToken": get_api_csrf(c)},
        json={"identifier": "MITM-AC-CSE-01", "password": "CoordPassword1"},
    )
    assert old_login.status_code == 401
    assert "inactive" in old_login.get_json()["error"].lower()

    new_login = c.post(
        "/api/coordinator/login",
        headers={"X-CSRFToken": get_api_csrf(c)},
        json={"identifier": "MITM-AC-CSE-02", "password": "CoordPassword2"},
    )
    assert new_login.status_code == 200

    with app.app_context():
        old_rec = AttendanceCoordinator.query.filter_by(coordinator_id="MITM-AC-CSE-01").first()
        dept = Department.query.filter_by(department_name="Computer Science & Engineering").first()
        audit_actions = [a.action for a in CoordinatorAuditLog.query.all()]
        assert old_rec.status == "inactive"
        assert dept.coordinator_id == "MITM-AC-CSE-02"
        assert "COORDINATOR_REASSIGNED" in audit_actions


def test_four_portal_signature_workflow_and_unified_student_download(four_portal_env):
    """Test all 4 unified Student 'Download Signed Copy' scenarios across Student, Mentor, HOD & Coordinator."""
    c_coord = four_portal_env["coord_app"].test_client()
    c_coord_ise = four_portal_env["coord_app"].test_client()
    c_student = four_portal_env["student_app"].test_client()
    c_other_student = four_portal_env["student_app"].test_client()
    c_mentor = four_portal_env["mentor_app"].test_client()
    c_hod = four_portal_env["hod_app"].test_client()
    shared_uploads = four_portal_env["shared_uploads"]

    # 1. Register Mentor, HOD, and Attendance Coordinators (all with mandatory signatures)
    m_reg = c_mentor.post(
        "/api/mentors/register",
        headers={"X-CSRFToken": get_api_csrf(c_mentor)},
        data={
            "full_name": "Prof. Ananya Deshmukh",
            "employee_id": "FAC-CSE-01",
            "department": "Computer Science & Engineering",
            "designation": "Assistant Professor",
            "email": "ananya@college.edu",
            "mobile_number": "9876543210",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "mentor_sig.png"),
        },
        content_type="multipart/form-data",
    )
    assert m_reg.status_code == 201
    mentor_id = m_reg.get_json()["mentor"]["mentor_id"]
    assert c_mentor.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": get_api_csrf(c_mentor)},
        json={"mentor_id": mentor_id, "password": "MentorPassword1"},
    ).status_code == 200

    assert c_hod.post(
        "/api/hod/register",
        headers={"X-CSRFToken": get_api_csrf(c_hod)},
        data={
            "full_name": "Dr. Ramesh Hegde",
            "employee_id": "HOD-CSE-01",
            "department": "Computer Science & Engineering",
            "email": "hod.cse@college.edu",
            "mobile_number": "9876543211",
            "password": "HodPassword1",
            "confirm_password": "HodPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_pdf("Dr. Ramesh Hegde")), "hod_sig.pdf"),
        },
        content_type="multipart/form-data",
    ).status_code == 201
    assert c_hod.post(
        "/api/hod/login",
        headers={"X-CSRFToken": get_api_csrf(c_hod)},
        json={"hod_id": "MITM-HOD-CSE", "password": "HodPassword1"},
    ).status_code == 200

    coord_reg = c_coord.post(
        "/api/coordinator/register",
        headers={"X-CSRFToken": get_api_csrf(c_coord)},
        data={
            "full_name": "Prof. Sneha Joshi",
            "email": "sneha.cse@college.edu",
            "mobile_number": "9876543212",
            "department": "Computer Science & Engineering",
            "password": "CoordPassword1",
            "confirm_password": "CoordPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png(30, 14, b"\x16\x65\x34")), "coord_cse_sig.png"),
        },
        content_type="multipart/form-data",
    )
    assert coord_reg.status_code == 201
    coord_id = coord_reg.get_json()["coordinator"]["coordinator_id"]
    assert c_coord.post(
        "/api/coordinator/login",
        headers={"X-CSRFToken": get_api_csrf(c_coord)},
        json={"coordinator_id": coord_id, "password": "CoordPassword1"},
    ).status_code == 200

    # Also register an ISE Coordinator for cross-department isolation test
    assert c_coord_ise.post(
        "/api/coordinator/register",
        headers={"X-CSRFToken": get_api_csrf(c_coord_ise)},
        data={
            "full_name": "Prof. Deepa Rao",
            "email": "deepa.ise@college.edu",
            "mobile_number": "9876543213",
            "department": "Information Science & Engineering",
            "password": "CoordPassword1",
            "confirm_password": "CoordPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "coord_ise_sig.png"),
        },
        content_type="multipart/form-data",
    ).status_code == 201
    assert c_coord_ise.post(
        "/api/coordinator/login",
        headers={"X-CSRFToken": get_api_csrf(c_coord_ise)},
        json={"identifier": "deepa.ise@college.edu", "password": "CoordPassword1"},
    ).status_code == 200

    # 2. Register Student & second student (for ownership check), submit Step 1 application
    for cli, name, usn, email in (
        (c_student, "Aarav Sharma", "4SF23CS001", "aarav@college.edu"),
        (c_other_student, "Rohan Verma", "4SF23CS002", "rohan@college.edu"),
    ):
        assert cli.post(
            "/api/students/register",
            headers={"X-CSRFToken": get_api_csrf(cli)},
            json={
                "full_name": name,
                "usn": usn,
                "department": "Computer Science & Engineering",
                "semester": "5th",
                "section": "A",
                "academic_year": "2026-27",
                "college_email": email,
                "mobile_number": "9876543219",
                "mentor_id": mentor_id,
                "password": "Password123",
                "confirm_password": "Password123",
            },
        ).status_code == 201
        assert cli.post(
            "/api/students/login",
            headers={"X-CSRFToken": get_api_csrf(cli)},
            json={"identifier": usn, "password": "Password123"},
        ).status_code == 200

    start_iso = (date.today() + timedelta(days=3)).isoformat()
    app_res = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": get_api_csrf(c_student)},
        data={
            "leave_type": "Technical Event / Hackathon",
            "leave_duration": "Full Day",
            "start_date": start_iso,
            "end_date": start_iso,
            "reason_text": "Participating in national level hackathon finals.",
            "document_categories": ["Event Invitation"],
            "documents": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "hackathon_invite.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert app_res.status_code == 201
    app_id = app_res.get_json()["application"]["id"]
    app_code = app_res.get_json()["application"]["application_code"]

    # CASE 4: No approval yet -> no Download Signed Copy button, /signed-copy.pdf returns 403
    case4_detail = c_student.get(f"/leave/applications/{app_id}")
    assert b"Download Signed Copy" not in case4_detail.data
    assert b"Signed copy will be available after approval." in case4_detail.data
    assert c_student.get(f"/leave/applications/{app_id}/signed-copy.pdf").status_code == 403

    # CASE 1: Only Mentor approved -> ONE "Download Signed Copy" button downloading Mentor signature ONLY (1 image)
    assert c_mentor.patch(
        f"/api/mentors/applications/{app_id}/status",
        headers={"X-CSRFToken": get_api_csrf(c_mentor)},
        json={"status": "Approved", "remarks": "Mentor approved."},
    ).status_code == 200

    case1_detail = c_student.get(f"/leave/applications/{app_id}")
    assert case1_detail.data.count(b"Download Signed Copy") == 1
    assert b"Download Mentor Signed Letter" not in case1_detail.data
    assert b"Download Final HOD Approved Letter" not in case1_detail.data

    pdf_case1 = c_student.get(f"/leave/applications/{app_id}/signed-copy.pdf")
    assert pdf_case1.status_code == 200
    d1 = pymupdf.open(stream=pdf_case1.data, filetype="pdf")
    assert len(d1[0].get_images(full=True)) == 1
    assert "MENTOR APPROVAL" in d1[0].get_text("text")
    d1.close()

    # CASE 2: Mentor sends to HOD & HOD approves -> same single button downloads 2-signature PDF (Mentor + HOD)
    assert c_mentor.post(
        f"/api/mentors/applications/{app_id}/send-to-hod",
        headers={"X-CSRFToken": get_api_csrf(c_mentor)},
    ).status_code == 200
    assert c_hod.patch(
        f"/api/hod/applications/{app_id}/decision",
        headers={"X-CSRFToken": get_api_csrf(c_hod)},
        json={"action": "approve", "remarks": "HOD approved."},
    ).status_code == 200

    case2_detail = c_student.get(f"/leave/applications/{app_id}")
    assert case2_detail.data.count(b"Download Signed Copy") == 1
    assert b"Download Mentor Signed Letter" not in case2_detail.data
    assert b"Download Final HOD Approved Letter" not in case2_detail.data

    pdf_case2 = c_student.get(f"/leave/applications/{app_id}/signed-copy.pdf")
    assert pdf_case2.status_code == 200
    d2 = pymupdf.open(stream=pdf_case2.data, filetype="pdf")
    assert len(d2[0].get_images(full=True)) == 2
    t2 = d2[0].get_text("text")
    assert "MENTOR APPROVAL" in t2
    assert "HOD APPROVAL" in t2
    assert "ATTENDANCE COORDINATOR" not in t2
    d2.close()

    # Step 2 unlocked -> Student uploads event participation certificate
    cert_upload = c_student.post(
        f"/api/leave/applications/{app_id}/certificates",
        headers={"X-CSRFToken": get_api_csrf(c_student)},
        data={
            "event_name": "Smart India Hackathon 2026",
            "event_date": start_iso,
            "certificate_category": "Winner Certificate",
            "description": "First prize in software track.",
            "certificates": (io.BytesIO(_make_sample_signature_png()), "winner_cert.png"),
        },
        content_type="multipart/form-data",
    )
    assert cert_upload.status_code == 201
    cert_id = cert_upload.get_json()["certificates"][0]["id"]

    # ISE Coordinator blocked from CSE Step 2 submission & certificate file (403)
    assert c_coord_ise.post(
        f"/api/coordinator/applications/{app_id}/verify",
        headers={"X-CSRFToken": get_api_csrf(c_coord_ise)},
        json={"action": "verify", "remarks": "Unauthorized"},
    ).status_code == 403
    assert c_coord_ise.get(f"/api/coordinator/certificates/{cert_id}").status_code == 403

    # Coordinator pending list displays submission; before verification, signed PDF is 403
    pending_list = c_coord.get("/certificates/pending")
    assert pending_list.status_code == 200
    assert b"Smart India Hackathon 2026" in pending_list.data
    assert c_coord.get(f"/applications/{app_id}/signed.pdf").status_code == 403

    # Coordinator detail page displays complete letter, supporting doc, Mentor & HOD signatures BEFORE verifying
    coord_detail = c_coord.get(f"/applications/{app_id}")
    assert coord_detail.status_code == 200
    assert b"Aarav Sharma" in coord_detail.data
    assert b"4SF23CS001" in coord_detail.data
    assert b"Participating in national level hackathon finals." in coord_detail.data
    assert b"hackathon_invite.pdf" in coord_detail.data
    assert f"/applications/{app_id}/mentor-signature".encode() in coord_detail.data
    assert f"/applications/{app_id}/hod-signature".encode() in coord_detail.data
    assert f"/applications/{app_id}/coordinator-signature".encode() not in coord_detail.data
    assert b"Mentor approved." in coord_detail.data
    assert b"HOD approved." in coord_detail.data

    coord_api_detail = c_coord.get(f"/api/coordinator/applications/{app_id}")
    assert coord_api_detail.status_code == 200
    detail_json = coord_api_detail.get_json()["application"]
    assert detail_json["has_mentor_signature"] is True
    assert detail_json["has_hod_signature"] is True
    assert detail_json["has_coordinator_signature"] is False
    assert len(detail_json["documents"]) == 1
    doc_id = detail_json["documents"][0]["id"]

    # Supporting document & Mentor/HOD signatures load as valid files and PNG images
    doc_res = c_coord.get(f"/documents/{doc_id}")
    assert doc_res.status_code == 200
    assert doc_res.data.startswith(b"%PDF-1.4")
    m_sig_res = c_coord.get(f"/applications/{app_id}/mentor-signature")
    assert m_sig_res.status_code == 200
    assert m_sig_res.data.startswith(b"\x89PNG")
    h_sig_res = c_coord.get(f"/applications/{app_id}/hod-signature")
    assert h_sig_res.status_code == 200
    assert h_sig_res.data.startswith(b"\x89PNG")

    # Pre-verification letter PDF contains BOTH Mentor and HOD embedded signature images
    letter_pdf_pre = c_coord.get(f"/applications/{app_id}/letter.pdf")
    assert letter_pdf_pre.status_code == 200
    dl_pre = pymupdf.open(stream=letter_pdf_pre.data, filetype="pdf")
    assert len(dl_pre[0].get_images(full=True)) == 2
    t_pre = dl_pre[0].get_text("text")
    assert "MENTOR APPROVAL" in t_pre
    assert "HOD APPROVAL" in t_pre
    assert "Participating in national level hackathon finals." in t_pre
    dl_pre.close()

    # Cross-department Coordinator cannot read Mentor/HOD signatures, letter PDF, or supporting docs
    assert c_coord_ise.get(f"/applications/{app_id}/mentor-signature").status_code == 403
    assert c_coord_ise.get(f"/applications/{app_id}/hod-signature").status_code == 403
    assert c_coord_ise.get(f"/applications/{app_id}/letter.pdf").status_code == 403
    assert c_coord_ise.get(f"/documents/{doc_id}").status_code == 403

    # Logout and re-login Coordinator: signatures remain visible across fresh sessions
    assert c_coord.post(
        "/api/coordinator/logout",
        headers={"X-CSRFToken": get_api_csrf(c_coord)},
    ).status_code == 200
    assert c_coord.post(
        "/api/coordinator/login",
        headers={"X-CSRFToken": get_api_csrf(c_coord)},
        json={"coordinator_id": coord_id, "password": "CoordPassword1"},
    ).status_code == 200
    refreshed_detail = c_coord.get(f"/applications/{app_id}")
    assert refreshed_detail.status_code == 200
    assert f"/applications/{app_id}/mentor-signature".encode() in refreshed_detail.data
    assert f"/applications/{app_id}/hod-signature".encode() in refreshed_detail.data
    assert c_coord.get(f"/applications/{app_id}/mentor-signature").status_code == 200
    assert c_coord.get(f"/applications/{app_id}/hod-signature").status_code == 200

    # CASE 3: Attendance Coordinator verifies & applies registered signature -> 3-signature PDF!
    verify_res = c_coord.post(
        f"/api/coordinator/applications/{app_id}/verify",
        headers={"X-CSRFToken": get_api_csrf(c_coord)},
        json={"action": "verify", "remarks": "Event winner certificate verified."},
    )
    assert verify_res.status_code == 200
    assert verify_res.get_json()["coordinator_status"] == "Verified"
    assert verify_res.get_json()["has_coordinator_signature"] is True

    # After Coordinator verifies, Coordinator portal shows ALL THREE signatures in UI & PDF
    coord_after = c_coord.get(f"/applications/{app_id}")
    assert coord_after.status_code == 200
    assert f"/applications/{app_id}/mentor-signature".encode() in coord_after.data
    assert f"/applications/{app_id}/hod-signature".encode() in coord_after.data
    assert f"/applications/{app_id}/coordinator-signature".encode() in coord_after.data
    letter_pdf_post = c_coord.get(f"/applications/{app_id}/letter.pdf")
    assert letter_pdf_post.status_code == 200
    dl_post = pymupdf.open(stream=letter_pdf_post.data, filetype="pdf")
    assert len(dl_post[0].get_images(full=True)) == 3
    dl_post.close()

    # Student still sees ONE "Download Signed Copy" button, now downloading latest 3-signature PDF (3 images!)
    case3_detail = c_student.get(f"/leave/applications/{app_id}")
    assert case3_detail.data.count(b"Download Signed Copy") == 1

    pdf_case3 = c_student.get(f"/leave/applications/{app_id}/signed-copy.pdf")
    assert pdf_case3.status_code == 200
    d3 = pymupdf.open(stream=pdf_case3.data, filetype="pdf")
    t3 = d3[0].get_text("text")
    assert "MENTOR APPROVAL" in t3
    assert "HOD APPROVAL" in t3
    assert "ATTENDANCE COORDINATOR" in t3
    assert "Prof. Sneha Joshi" in t3
    assert coord_id in t3
    assert "VERIFIED" in t3
    assert len(d3[0].get_images(full=True)) == 3
    d3.close()

    # Cross-student download strictly blocked (403)
    assert c_other_student.get(f"/leave/applications/{app_id}/signed-copy.pdf").status_code == 403

    # Verify all 3 historical PDF versions remain preserved in protected storage
    assert (shared_uploads / "signed_letters" / "mentor" / f"{app_code}_mentor_signed.pdf").is_file()
    assert (shared_uploads / "signed_letters" / "final" / f"{app_code}_final_approved.pdf").is_file()
    assert (shared_uploads / "signed_letters" / "coordinator" / f"{app_code}_coordinator_signed.pdf").is_file()

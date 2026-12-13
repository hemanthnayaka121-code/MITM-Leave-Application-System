"""Comprehensive integration & cross-portal test suite for the separate Mentor Portal."""

import importlib
import io
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from openpyxl import load_workbook

MENTOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = MENTOR_PORTAL_DIR.parent
if str(MENTOR_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(MENTOR_PORTAL_DIR))

from backend.app import create_app as create_mentor_app
from backend.middleware.auth_middleware import login_rate_limiter
from backend.models import (
    Mentor,
    MentorAuditLog,
    MentorIdSequence,
    db,
)


def _create_student_app(config_override):
    """Instantiate the untouched Student Portal's Flask app via isolated module namespace."""
    saved_modules = {
        k: v
        for k, v in sys.modules.items()
        if k == "backend" or k.startswith("backend.") or k == "config" or k.startswith("config.")
    }
    for k in list(saved_modules):
        sys.modules.pop(k, None)

    sys.path.insert(0, str(WORKSPACE_ROOT))
    try:
        mod = importlib.import_module("backend.app")
        models_mod = importlib.import_module("backend.models")
        return mod.create_app(config_override), models_mod.db
    finally:
        if str(WORKSPACE_ROOT) in sys.path:
            sys.path.remove(str(WORKSPACE_ROOT))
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
def shared_env(tmp_path):
    """Create shared SQLite DB + shared upload root for Mentor Portal & Student Portal integration."""
    login_rate_limiter.clear_all()
    db_path = tmp_path / "shared_leave_portal.sqlite"
    shared_uploads = tmp_path / "student_uploads"
    mentor_uploads = tmp_path / "mentor_uploads"

    mentor_app = create_mentor_app(
        {
            "TESTING": True,
            "DEBUG": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_ROOT": mentor_uploads,
            "MENTOR_PROFILE_UPLOAD_DIR": mentor_uploads / "mentor_profiles",
            "SHARED_UPLOAD_ROOT": shared_uploads,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-mentor-secret",
            "MENTOR_ID_PREFIX": "MITM-M",
            "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": 4,
            "LOGIN_RATE_LIMIT_WINDOW_SECONDS": 300,
        }
    )

    with mentor_app.app_context():
        db.create_all()
        db.session.add(MentorIdSequence(prefix="MITM-M", last_number=0))
        db.session.commit()

    yield {
        "mentor_app": mentor_app,
        "db_uri": f"sqlite:///{db_path.as_posix()}",
        "shared_uploads": shared_uploads,
    }

    with mentor_app.app_context():
        db.session.remove()
        db.drop_all()
    login_rate_limiter.clear_all()


def _make_sample_signature_png() -> bytes:
    """Create a valid 1x1 PNG image signature buffer for testing."""
    import zlib
    import struct

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 20, 10, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + (b"\x0f\x29\x4a" * 20) for _ in range(10))
    idat = zlib.compress(raw)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _register_mentor_api(
    client,
    full_name: str,
    employee_id: str,
    email: str,
    department: str = "Computer Science & Engineering",
    designation: str = "Assistant Professor",
    signature_bytes: bytes = None,
    signature_name: str = "mentor_sig.png",
):
    csrf = get_api_csrf(client)
    sig_data = signature_bytes if signature_bytes is not None else _make_sample_signature_png()
    res = client.post(
        "/api/mentors/register",
        headers={"X-CSRFToken": csrf},
        data={
            "full_name": full_name,
            "employee_id": employee_id,
            "department": department,
            "designation": designation,
            "email": email,
            "mobile_number": "9876543210",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
            "signature_file": (io.BytesIO(sig_data), signature_name),
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    return res.get_json()["mentor"]


def test_direct_registration_immediate_activation_and_unique_mentor_id(shared_env):
    app = shared_env["mentor_app"]
    c_public = app.test_client()

    # Admin routes must NOT exist
    assert c_public.get("/admin/login").status_code == 404
    assert c_public.get("/admin/mentors").status_code == 404

    # 0. Mentor registration WITHOUT signature must fail
    no_sig = c_public.post(
        "/api/mentors/register",
        headers={"X-CSRFToken": get_api_csrf(c_public)},
        json={
            "full_name": "Missing Sig Mentor",
            "employee_id": "FAC-NO-SIG",
            "department": "Computer Science & Engineering",
            "designation": "Professor",
            "email": "nosig@college.edu",
            "mobile_number": "9876500110",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
        },
    )
    assert no_sig.status_code == 400
    assert "signature" in no_sig.get_json()["error"].lower()

    # 1. Register directly via HTML form with profile photo & mandatory signature -> immediate activation & MITM-M001
    reg_page = c_public.get("/register")
    assert reg_page.status_code == 200
    assert b"mentorSignaturePreviewBox" in reg_page.data
    csrf = extract_csrf(reg_page.data)
    valid_png = io.BytesIO(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    sub = c_public.post(
        "/register",
        data={
            "csrf_token": csrf,
            "full_name": "Dr. Priya Deshpande",
            "employee_id": "FAC-101",
            "department": "Computer Science & Engineering",
            "designation": "Professor",
            "email": "priya.d@college.edu",
            "mobile_number": "9876500111",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
            "profile_photo": (valid_png, "priya.png"),
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "priya_sig.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert sub.status_code == 200
    assert b"MITM-M001" in sub.data
    assert b"active" in sub.data

    # Mentor can immediately log in using generated MITM-M001 or Email/Employee ID
    login_csrf = extract_csrf(sub.data)
    login_html = c_public.post(
        "/login",
        data={"csrf_token": login_csrf, "identifier": "priya.d@college.edu", "password": "MentorPassword1"},
        follow_redirects=True,
    )
    assert login_html.status_code == 200
    assert b"Dr. Priya Deshpande" in login_html.data
    assert b"My Mentees" in login_html.data
    assert b"Copy Mentor ID" not in login_html.data
    assert b"mentorQrModal" not in login_html.data

    # Duplicate employee ID or email must fail
    c_api = app.test_client()
    csrf2 = get_api_csrf(c_api)
    dup_emp = c_api.post(
        "/api/mentors/register",
        headers={"X-CSRFToken": csrf2},
        data={
            "full_name": "Duplicate Emp",
            "employee_id": "FAC-101",
            "department": "Computer Science & Engineering",
            "designation": "Professor",
            "email": "other@college.edu",
            "mobile_number": "9876500112",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "dup1.png"),
        },
        content_type="multipart/form-data",
    )
    assert dup_emp.status_code == 400
    assert "already registered" in dup_emp.get_json()["error"]

    dup_email = c_api.post(
        "/api/mentors/register",
        headers={"X-CSRFToken": csrf2},
        data={
            "full_name": "Duplicate Email",
            "employee_id": "FAC-998",
            "department": "Computer Science & Engineering",
            "designation": "Professor",
            "email": "priya.d@college.edu",
            "mobile_number": "9876500113",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_png()), "dup2.png"),
        },
        content_type="multipart/form-data",
    )
    assert dup_email.status_code == 400
    assert "already registered" in dup_email.get_json()["error"]

    # Subsequent mentors automatically get unique sequential IDs MITM-M002, MITM-M003
    m2 = _register_mentor_api(c_api, "Prof. Vikram Hegde", "FAC-102", "vikram.h@college.edu")
    m3 = _register_mentor_api(c_api, "Dr. Meera Nair", "FAC-103", "meera.n@college.edu")
    assert m2["mentor_id"] == "MITM-M002"
    assert m2["status"] == "active"
    assert m3["mentor_id"] == "MITM-M003"
    assert m3["status"] == "active"

    # Verify Mentor ID API check
    v1 = c_api.get("/api/mentors/verify/mitm-m001")
    assert v1.status_code == 200
    assert v1.get_json()["valid"] is True
    assert v1.get_json()["mentor"]["mentor_name"] == "Dr. Priya Deshpande"
    assert c_api.get("/api/mentors/verify/NOPE001").status_code == 404


def test_mentor_login_rate_limit_id_card_qr_and_profile(shared_env):
    app = shared_env["mentor_app"]
    c_mentor = app.test_client()
    m1 = _register_mentor_api(c_mentor, "Dr. Priya Deshpande", "FAC-201", "priya201@college.edu")
    assert m1["mentor_id"] == "MITM-M001"

    # Rate limit triggers after 4 wrong attempts
    csrf = get_api_csrf(c_mentor)
    for _ in range(4):
        bad = c_mentor.post(
            "/api/mentors/login",
            headers={"X-CSRFToken": csrf},
            json={"mentor_id": "MITM-M001", "password": "WrongPassword"},
        )
        assert bad.status_code == 401
    limited = c_mentor.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": csrf},
        json={"mentor_id": "MITM-M001", "password": "MentorPassword1"},
    )
    assert limited.status_code == 429

    # Fresh IP succeeds
    c_mentor2 = app.test_client()
    csrf2 = get_api_csrf(c_mentor2)
    ok = c_mentor2.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": csrf2},
        environ_base={"REMOTE_ADDR": "10.0.0.2"},
        json={"mentor_id": "MITM-M001", "password": "MentorPassword1"},
    )
    assert ok.status_code == 200

    dash = c_mentor2.get("/dashboard")
    assert dash.status_code == 200
    assert b"My Mentees" in dash.data
    assert b"Copy Mentor ID" not in dash.data
    assert b"mentorQrModal" not in dash.data

    prof = c_mentor2.get("/profile/")
    assert prof.status_code == 200
    assert b"mentor-id/qr.png" not in prof.data
    assert b"Download Mentor ID Card" not in prof.data

    my_id = c_mentor2.get("/api/mentors/my-id")
    assert my_id.status_code == 200
    assert my_id.get_json()["mentor_id"] == "MITM-M001"

    qr = c_mentor2.get("/mentor-id/qr.png")
    assert qr.status_code == 200
    assert qr.data.startswith(b"\x89PNG")

    card = c_mentor2.get("/mentor-id/card.pdf")
    assert card.status_code == 200
    assert card.data.startswith(b"%PDF-")

    # Profile mobile update
    prof_page = c_mentor2.get("/profile/")
    p_csrf = extract_csrf(prof_page.data)
    mob_res = c_mentor2.post(
        "/profile/update-mobile",
        data={"csrf_token": p_csrf, "mobile_number": "9123456789"},
        follow_redirects=True,
    )
    assert b"Mobile number updated successfully" in mob_res.data


def test_cross_portal_student_registration_leave_review_excel_and_isolation(tmp_path):
    """End-to-end test across the Student Portal and separate Mentor Portal."""
    from sqlalchemy import text

    login_rate_limiter.clear_all()
    db_path = tmp_path / "cross_portal.sqlite"
    shared_uploads = tmp_path / "student_uploads"
    mentor_uploads = tmp_path / "mentor_uploads"
    db_uri = f"sqlite:///{db_path.as_posix()}"

    mentor_app = create_mentor_app(
        {
            "TESTING": True,
            "DEBUG": True,
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "UPLOAD_ROOT": mentor_uploads,
            "MENTOR_PROFILE_UPLOAD_DIR": mentor_uploads / "mentor_profiles",
            "SHARED_UPLOAD_ROOT": shared_uploads,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-mentor-secret",
            "MENTOR_ID_PREFIX": "MITM-M",
        }
    )
    with mentor_app.app_context():
        db.create_all()
        db.session.add(MentorIdSequence(prefix="MITM-M", last_number=0))
        db.session.commit()

    student_app, student_db = _create_student_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "UPLOAD_ROOT": shared_uploads,
            "DOCUMENT_UPLOAD_DIR": shared_uploads / "documents",
            "CERTIFICATE_UPLOAD_DIR": shared_uploads / "certificates",
            "PROFILE_UPLOAD_DIR": shared_uploads / "profiles",
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-student-secret",
        }
    )
    with student_app.app_context():
        student_db.create_all()

    m1 = _register_mentor_api(mentor_app.test_client(), "Dr. Ananya Rao", "FAC-301", "ananya@college.edu")
    m2 = _register_mentor_api(mentor_app.test_client(), "Prof. Karthik Bhat", "FAC-302", "karthik@college.edu")
    assert m1["mentor_id"] == "MITM-M001"
    assert m2["mentor_id"] == "MITM-M002"

    # 1. Student registers in SEPARATE Student Portal using MITM-M001
    c_student = student_app.test_client()
    verify_res = c_student.get("/api/mentors/verify/MITM-M001")
    assert verify_res.status_code == 200
    assert verify_res.get_json()["mentor"]["mentor_name"] == "Dr. Ananya Rao"

    s_csrf = get_api_csrf(c_student)
    reg_s = c_student.post(
        "/api/students/register",
        headers={"X-CSRFToken": s_csrf},
        json={
            "full_name": "Aarav Kulkarni",
            "usn": "4SF23CS101",
            "department": "Computer Science & Engineering",
            "semester": "5th",
            "section": "A",
            "academic_year": "2026-27",
            "college_email": "aarav101@college.edu",
            "mobile_number": "9876543210",
            "mentor_id": "MITM-M001",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert reg_s.status_code == 201

    assert c_student.post(
        "/api/students/login",
        headers={"X-CSRFToken": s_csrf},
        json={"identifier": "4SF23CS101", "password": "Password123"},
    ).status_code == 200

    # Student submits leave with PDF proof in Student Portal (tries to tamper mentor_id -> ignored)
    s_csrf = get_api_csrf(c_student)
    start_iso = (date.today() + timedelta(days=2)).isoformat()
    apply_res = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s_csrf},
        data={
            "leave_type": "Medical Leave",
            "leave_duration": "Full Day",
            "start_date": start_iso,
            "end_date": start_iso,
            "reason_text": "Medical consultation and prescribed rest for fever.",
            "mentor_id": "MITM-M002",
            "document_categories": ["Medical Certificate"],
            "documents": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "medical.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert apply_res.status_code == 201
    app_data = apply_res.get_json()["application"]
    app_id = app_data["id"]
    doc_id = app_data["documents"][0]["id"]
    assert app_data["mentor_id"] == "MITM-M001"

    # 2. Cross-mentor access prevention: Mentor 2 (MITM-M002) MUST NOT access Student or App
    c_m2 = mentor_app.test_client()
    assert c_m2.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": get_api_csrf(c_m2)},
        json={"mentor_id": "MITM-M002", "password": "MentorPassword1"},
    ).status_code == 200
    assert len(c_m2.get("/api/mentors/my-students").get_json()["students"]) == 0
    assert len(c_m2.get("/api/mentors/applications").get_json()["applications"]) == 0
    assert c_m2.get(f"/api/mentors/applications/{app_id}").status_code == 403
    assert c_m2.get(f"/api/mentors/documents/{doc_id}").status_code == 403
    assert (
        c_m2.patch(
            f"/api/mentors/applications/{app_id}/status",
            headers={"X-CSRFToken": get_api_csrf(c_m2)},
            json={"status": "Approved", "remarks": "Tamper"},
        ).status_code
        == 403
    )

    # 3. Mentor 1 (MITM-M001) logs into SEPARATE Mentor Portal
    c_m1 = mentor_app.test_client()
    assert c_m1.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": get_api_csrf(c_m1)},
        json={"mentor_id": "MITM-M001", "password": "MentorPassword1"},
    ).status_code == 200

    stats_json = c_m1.get("/api/mentors/statistics").get_json()
    assert stats_json["total_students"] == 1
    assert stats_json["total_applications"] == 1
    assert stats_json["pending"] == 1

    notif_res = c_m1.get("/api/mentors/notifications")
    assert notif_res.get_json()["unread_count"] == 1
    notif_id = notif_res.get_json()["notifications"][0]["id"]
    assert (
        c_m1.patch(
            f"/api/mentors/notifications/{notif_id}/read",
            headers={"X-CSRFToken": get_api_csrf(c_m1)},
        ).status_code
        == 200
    )

    students_res = c_m1.get("/api/mentors/my-students?q=4SF23CS101")
    assert len(students_res.get_json()["students"]) == 1

    xlsx_res = c_m1.get("/students/export.xlsx")
    assert xlsx_res.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_res.data))
    assert wb.active.cell(row=4, column=1).value == "4SF23CS101"

    assert c_m1.get(f"/api/mentors/documents/{doc_id}").data.startswith(b"%PDF-1.4")
    assert c_m1.get(f"/applications/{app_id}/letter.pdf").data.startswith(b"%PDF-")

    m1_csrf = get_api_csrf(c_m1)
    assert (
        c_m1.patch(
            f"/api/mentors/applications/{app_id}/status",
            headers={"X-CSRFToken": m1_csrf},
            json={"status": "Rejected", "remarks": ""},
        ).status_code
        == 400
    )

    approve_res = c_m1.patch(
        f"/api/mentors/applications/{app_id}/status",
        headers={"X-CSRFToken": m1_csrf},
        json={"status": "Approved", "remarks": "Approved with medical certificate."},
    )
    assert approve_res.status_code == 200
    assert approve_res.get_json()["application"]["status"] == "Approved"

    # Verify Student Portal sees Approved status + notification
    s_apps = c_student.get("/api/leave/my-applications").get_json()["applications"]
    assert s_apps[0]["status"] == "Approved"
    assert s_apps[0]["mentor_remarks"] == "Approved with medical certificate."
    assert b"Approved with medical certificate." in c_student.get("/notifications/").data

    with mentor_app.app_context():
        actions = {log.action for log in MentorAuditLog.query.all()}
        assert "MENTOR_REGISTERED_AND_ACTIVATED" in actions
        assert "APPLICATION_APPROVED" in actions
        assert "STUDENT_ROSTER_EXPORTED" in actions


def test_my_mentees_add_edit_search_duplicate_usn_and_bulk_import(shared_env):
    """Verify full My Mentees module: sidebar, single add, edit, search, duplicate USN block, CSV/XLSX bulk import."""
    from openpyxl import Workbook

    app = shared_env["mentor_app"]
    c_m1 = app.test_client()
    c_m2 = app.test_client()

    m1 = _register_mentor_api(c_m1, "Dr. Priya Deshpande", "FAC-401", "priya401@college.edu")
    m2 = _register_mentor_api(c_m2, "Prof. Vikram Hegde", "FAC-402", "vikram402@college.edu")

    assert c_m1.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": get_api_csrf(c_m1)},
        json={"identifier": "priya401@college.edu", "password": "MentorPassword1"},
    ).status_code == 200
    assert c_m2.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": get_api_csrf(c_m2)},
        json={"identifier": "vikram402@college.edu", "password": "MentorPassword1"},
    ).status_code == 200

    # 1. My Mentees page renders from sidebar link
    mentees_page = c_m1.get("/students/")
    assert mentees_page.status_code == 200
    assert b"My Mentees" in mentees_page.data
    csrf1 = extract_csrf(mentees_page.data)

    # 2. Add a student via HTML form (Name, USN, Mobile, Department, Semester)
    add_res = c_m1.post(
        "/students/add",
        data={
            "csrf_token": csrf1,
            "full_name": "Neha Kulkarni",
            "usn": "4sf23cs011",
            "mobile_number": "9876543210",
            "department": "Computer Science & Engineering",
            "semester": "5th",
        },
        follow_redirects=True,
    )
    assert add_res.status_code == 200
    assert b"Added Neha Kulkarni (4SF23CS011) to My Mentees" in add_res.data
    assert b"4SF23CS011" in add_res.data

    with app.app_context():
        from backend.models import Student

        st = Student.query.filter_by(usn="4SF23CS011").first()
        assert st is not None
        assert st.mentor_id == m1["mentor_id"]
        st_id = st.id

    # 3. Prevent duplicate USN under same mentor AND across another mentor
    dup_same = c_m1.post(
        "/students/add",
        data={
            "csrf_token": csrf1,
            "full_name": "Duplicate Same",
            "usn": "4SF23CS011",
            "mobile_number": "9876543211",
            "department": "Computer Science & Engineering",
            "semester": "5th",
        },
        follow_redirects=True,
    )
    assert b"already registered in your My Mentees list" in dup_same.data

    dup_cross = c_m2.post(
        "/api/mentors/mentees",
        headers={"X-CSRFToken": get_api_csrf(c_m2)},
        json={
            "full_name": "Cross Mentor Dup",
            "usn": "4SF23CS011",
            "mobile_number": "9876543212",
            "department": "Computer Science & Engineering",
            "semester": "5th",
        },
    )
    assert dup_cross.status_code == 400
    assert "only one active assigned mentor" in dup_cross.get_json()["error"]

    # 4. Edit student details (owner allowed; other mentor gets 403)
    assert c_m2.post(
        f"/students/{st_id}/edit",
        data={
            "csrf_token": extract_csrf(c_m2.get("/students/").data),
            "full_name": "Hack",
            "usn": "4SF23CS011",
            "mobile_number": "9876543210",
            "department": "Computer Science & Engineering",
            "semester": "6th",
        },
    ).status_code == 403

    edit_res = c_m1.post(
        f"/students/{st_id}/edit",
        data={
            "csrf_token": csrf1,
            "full_name": "Neha Kulkarni Updated",
            "usn": "4SF23CS011",
            "mobile_number": "9988776655",
            "department": "Computer Science & Engineering",
            "semester": "6th",
        },
        follow_redirects=True,
    )
    assert edit_res.status_code == 200
    assert b"Neha Kulkarni Updated" in edit_res.data
    assert b"9988776655" in edit_res.data

    # 5. CSV & Excel bulk import (skips duplicate USN 4SF23CS011, adds new students)
    csv_data = (
        "Student Name,USN,Mobile Number,Department,Semester\n"
        "Neha Dup,4SF23CS011,9876543210,Computer Science & Engineering,5th\n"
        "Rohan Shetty,4SF23CS012,9876501122,Computer Science & Engineering,5\n"
    ).encode("utf-8")
    csv_res = c_m1.post(
        "/students/import",
        data={"csrf_token": csrf1, "import_file": (io.BytesIO(csv_data), "mentees.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert csv_res.status_code == 200
    assert b"Successfully imported 1 student(s)" in csv_res.data
    assert b"Skipped 1 duplicate/invalid row(s)" in csv_res.data
    assert b"Rohan Shetty" in csv_res.data

    wb = Workbook()
    ws = wb.active
    ws.append(["Student Name", "USN", "Mobile Number", "Department", "Semester"])
    ws.append(["Kavya Nair", "4SF23CS013", "9876509988", "Information Science & Engineering", "4th"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_buf.seek(0)

    xlsx_res = c_m1.post(
        "/api/mentors/mentees/import",
        headers={"X-CSRFToken": get_api_csrf(c_m1)},
        data={"import_file": (xlsx_buf, "mentees.xlsx")},
        content_type="multipart/form-data",
    )
    assert xlsx_res.status_code == 200
    assert xlsx_res.get_json()["created_count"] == 1
    assert xlsx_res.get_json()["created_usns"] == ["4SF23CS013"]

    # 6. Search by Student Name or USN
    by_name = c_m1.get("/students/?q=Rohan")
    assert b"4SF23CS012" in by_name.data
    assert b"4SF23CS013" not in by_name.data

    by_usn = c_m1.get("/students/?q=4SF23CS013")
    assert b"Kavya Nair" in by_usn.data
    assert b"4SF23CS012" not in by_usn.data

    # 7. Download sample CSV template
    tpl = c_m1.get("/students/import-template.csv")
    assert tpl.status_code == 200
    assert b"Student Name,USN,Mobile Number,Department,Semester" in tpl.data

    with app.app_context():
        assert Student.query.filter_by(mentor_id=m1["mentor_id"]).count() == 3
        actions = {log.action for log in MentorAuditLog.query.all()}
        assert "MENTEE_ADDED" in actions
        assert "MENTEE_UPDATED" in actions
        assert "MENTEES_BULK_IMPORTED" in actions

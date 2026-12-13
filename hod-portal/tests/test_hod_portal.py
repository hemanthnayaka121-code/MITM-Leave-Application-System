"""Comprehensive integration & cross-portal test suite for the HOD Leave Approval Portal."""

import importlib
import io
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas as rl_canvas

HOD_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = HOD_PORTAL_DIR.parent
MENTOR_PORTAL_DIR = WORKSPACE_ROOT / "mentor-portal"
if str(HOD_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(HOD_PORTAL_DIR))

from backend.app import create_app as create_hod_app
from backend.models import db


def _make_sample_signature_pdf(text: str = "Dr. Ramesh Hegde") -> bytes:
    """Create a real 1-page PDF signature buffer for testing."""
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(220, 80))
    c.setFont("Helvetica-Oblique", 16)
    c.drawString(20, 35, text)
    c.save()
    buf.seek(0)
    return buf.read()


def _create_isolated_portal_app(root_dir: Path, config_override: dict):
    """Instantiate an untouched existing portal (Student or Mentor) in an isolated module namespace."""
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
    assert match, "CSRF token not found"
    return match.group(1)


def get_api_csrf(client) -> str:
    res = client.get("/api/csrf-token")
    assert res.status_code == 200
    return res.get_json()["csrf_token"]


@pytest.fixture
def three_portal_env(tmp_path):
    """Shared SQLite DB + upload roots across untouched Student, Mentor, and HOD Portals."""
    db_path = tmp_path / "shared_three_portals.sqlite"
    shared_uploads = tmp_path / "student_uploads"
    mentor_uploads = tmp_path / "mentor_uploads"
    hod_uploads = tmp_path / "hod_uploads"

    hod_app = create_hod_app(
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
        }
    )

    with hod_app.app_context():
        db.create_all()

    student_app, student_db = _create_isolated_portal_app(
        WORKSPACE_ROOT,
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_ROOT": shared_uploads,
            "MENTOR_UPLOAD_ROOT": mentor_uploads,
            "HOD_UPLOAD_ROOT": hod_uploads,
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

    yield {
        "hod_app": hod_app,
        "student_app": student_app,
        "mentor_app": mentor_app,
    }

    with hod_app.app_context():
        db.session.remove()
        db.drop_all()


def _register_hod_api(client, full_name, employee_id, department, email, sig_pdf_bytes=None, sig_filename="hod_signature.pdf"):
    csrf = get_api_csrf(client)
    sig_bytes = sig_pdf_bytes if sig_pdf_bytes is not None else _make_sample_signature_pdf(full_name)
    return client.post(
        "/api/hod/register",
        headers={"X-CSRFToken": csrf},
        data={
            "full_name": full_name,
            "employee_id": employee_id,
            "department": department,
            "email": email,
            "mobile_number": "9876543210",
            "password": "HodPassword1",
            "confirm_password": "HodPassword1",
            "signature_pdf": (io.BytesIO(sig_bytes), sig_filename),
        },
        content_type="multipart/form-data",
    )


def test_hod_registration_mandatory_signature_pdf_and_permanent_lock(three_portal_env):
    hod_app = three_portal_env["hod_app"]
    c = hod_app.test_client()

    # Signature management routes must NOT exist
    assert c.get("/profile/").status_code == 404
    assert c.get("/api/hod/signature").status_code == 404

    # Registration without signature PDF must fail
    c_api = hod_app.test_client()
    no_sig = c_api.post(
        "/api/hod/register",
        headers={"X-CSRFToken": get_api_csrf(c_api)},
        json={
            "full_name": "Dr. Missing Sig",
            "employee_id": "HOD-NO-SIG",
            "department": "Computer Science & Engineering",
            "email": "nosig@college.edu",
            "mobile_number": "9876543210",
            "password": "HodPassword1",
            "confirm_password": "HodPassword1",
        },
    )
    assert no_sig.status_code == 400
    assert "signature upload" in no_sig.get_json()["error"].lower()

    # Spoofed non-PDF signature file must fail
    bad_sig = _register_hod_api(
        c_api,
        "Dr. Spoofed Sig",
        "HOD-BAD-SIG",
        "Computer Science & Engineering",
        "badsig@college.edu",
        sig_pdf_bytes=b"not-a-pdf-file",
    )
    assert bad_sig.status_code == 400
    assert "failed pdf signature validation" in bad_sig.get_json()["error"].lower()

    # Register CSE HOD with valid signature PDF via HTML form -> MITM-HOD-CSE
    reg_page = c.get("/register")
    assert reg_page.status_code == 200
    assert b"Official Digital Signature (PDF / PNG / JPG)" in reg_page.data
    res_cse = c.post(
        "/register",
        data={
            "csrf_token": extract_csrf(reg_page.data),
            "full_name": "Dr. Ramesh Hegde",
            "employee_id": "HOD-CSE-01",
            "department": "Computer Science & Engineering",
            "email": "hod.cse@college.edu",
            "mobile_number": "9876543210",
            "password": "HodPassword1",
            "confirm_password": "HodPassword1",
            "signature_pdf": (io.BytesIO(_make_sample_signature_pdf("Dr. Ramesh Hegde")), "cse_sig.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert res_cse.status_code == 200
    assert b"MITM-HOD-CSE" in res_cse.data

    # Log in immediately & verify dashboard has NO Profile & Signature menu
    login_res = c.post(
        "/login",
        data={
            "csrf_token": extract_csrf(res_cse.data),
            "identifier": "MITM-HOD-CSE",
            "password": "HodPassword1",
        },
        follow_redirects=True,
    )
    assert login_res.status_code == 200
    assert b"Dr. Ramesh Hegde" in login_res.data
    assert b"MITM-HOD-CSE" in login_res.data
    assert b"Profile &amp; Signature" not in login_res.data
    assert b"/profile/" not in login_res.data

    # Duplicate department HOD blocked
    dup_dept = _register_hod_api(
        c_api, "Second CSE HOD", "HOD-CSE-02", "Computer Science & Engineering", "hod.cse2@college.edu"
    )
    assert dup_dept.status_code in (400, 409)
    assert "already exists" in dup_dept.get_json()["error"]

    # ISE (PNG) and ECE (JPG) generate MITM-HOD-ISE and MITM-HOD-ECE
    ise_res = _register_hod_api(
        c_api,
        "Dr. Kavitha Rao",
        "HOD-ISE-01",
        "Information Science & Engineering",
        "hod.ise@college.edu",
        sig_pdf_bytes=b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
        sig_filename="hod_ise.png",
    )
    ece_res = _register_hod_api(
        c_api,
        "Dr. Mohan Bhat",
        "HOD-ECE-01",
        "Electronics & Communication Engineering",
        "hod.ece@college.edu",
        sig_pdf_bytes=b"\xff\xd8\xff\xe0\x00\x10JFIF",
        sig_filename="hod_ece.jpg",
    )
    assert ise_res.status_code == 201
    assert ise_res.get_json()["hod"]["hod_id"] == "MITM-HOD-ISE"
    assert ece_res.status_code == 201
    assert ece_res.get_json()["hod"]["hod_id"] == "MITM-HOD-ECE"


def test_full_three_portal_approval_rejection_and_automatic_signature_attachment(three_portal_env):
    hod_app = three_portal_env["hod_app"]
    student_app = three_portal_env["student_app"]
    mentor_app = three_portal_env["mentor_app"]

    # 1. Register CSE HOD (with PDF signature) and ISE HOD
    c_hod_cse = hod_app.test_client()
    c_hod_ise = hod_app.test_client()
    assert _register_hod_api(
        c_hod_cse, "Dr. Ramesh Hegde", "HOD-CSE-01", "Computer Science & Engineering", "hod.cse@college.edu"
    ).status_code == 201
    assert _register_hod_api(
        c_hod_ise, "Dr. Kavitha Rao", "HOD-ISE-01", "Information Science & Engineering", "hod.ise@college.edu"
    ).status_code == 201

    assert c_hod_cse.post(
        "/api/hod/login",
        headers={"X-CSRFToken": get_api_csrf(c_hod_cse)},
        json={"hod_id": "MITM-HOD-CSE", "password": "HodPassword1"},
    ).status_code == 200
    assert c_hod_ise.post(
        "/api/hod/login",
        headers={"X-CSRFToken": get_api_csrf(c_hod_ise)},
        json={"hod_id": "MITM-HOD-ISE", "password": "HodPassword1"},
    ).status_code == 200

    # 2. Register Mentor in separate Mentor Portal (with mandatory digital signature)
    c_mentor = mentor_app.test_client()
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
            "signature_file": (io.BytesIO(_make_sample_signature_pdf("Prof. Ananya Deshmukh")), "mentor_sig.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert m_reg.status_code == 201
    assert m_reg.get_json()["mentor"]["has_signature"] is True
    mentor_id = m_reg.get_json()["mentor"]["mentor_id"]
    assert c_mentor.post(
        "/api/mentors/login",
        headers={"X-CSRFToken": get_api_csrf(c_mentor)},
        json={"mentor_id": mentor_id, "password": "MentorPassword1"},
    ).status_code == 200

    # 3. Register CSE Student in separate Student Portal & submit TWO applications
    c_student = student_app.test_client()
    assert c_student.post(
        "/api/students/register",
        headers={"X-CSRFToken": get_api_csrf(c_student)},
        json={
            "full_name": "Aarav Sharma",
            "usn": "4SF23CS001",
            "department": "Computer Science & Engineering",
            "semester": "5th",
            "section": "A",
            "academic_year": "2026-27",
            "college_email": "aarav@college.edu",
            "mobile_number": "9876543210",
            "mentor_id": mentor_id,
            "password": "Password123",
            "confirm_password": "Password123",
        },
    ).status_code == 201
    assert c_student.post(
        "/api/students/login",
        headers={"X-CSRFToken": get_api_csrf(c_student)},
        json={"identifier": "4SF23CS001", "password": "Password123"},
    ).status_code == 200

    s_csrf = get_api_csrf(c_student)
    start_iso = (date.today() + timedelta(days=3)).isoformat()
    app1_res = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s_csrf},
        data={
            "leave_type": "Medical Leave",
            "leave_duration": "Full Day",
            "start_date": start_iso,
            "end_date": start_iso,
            "reason_text": "Doctor advised rest due to fever.",
            "document_categories": ["Medical Certificate"],
            "documents": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "med_proof.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert app1_res.status_code == 201
    app1_id = app1_res.get_json()["application"]["id"]
    doc1_id = app1_res.get_json()["application"]["documents"][0]["id"]

    start2_iso = (date.today() + timedelta(days=10)).isoformat()
    app2_res = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s_csrf},
        json={
            "leave_type": "Personal Leave",
            "leave_duration": "Full Day",
            "start_date": start2_iso,
            "end_date": start2_iso,
            "reason_text": "Attending outstation family ceremony.",
        },
    )
    assert app2_res.status_code == 201
    app2_id = app2_res.get_json()["application"]["id"]

    # Also register an ISE Mentor in Mentor Portal to verify HOD Department Mentors isolation
    c_mentor_ise = mentor_app.test_client()
    m_ise_reg = c_mentor_ise.post(
        "/api/mentors/register",
        headers={"X-CSRFToken": get_api_csrf(c_mentor_ise)},
        data={
            "full_name": "Prof. Vikram Bhat",
            "employee_id": "FAC-ISE-01",
            "department": "Information Science & Engineering",
            "designation": "Professor",
            "email": "vikram.ise@college.edu",
            "mobile_number": "9876543219",
            "password": "MentorPassword1",
            "confirm_password": "MentorPassword1",
            "signature_file": (io.BytesIO(_make_sample_signature_pdf("Prof. Vikram Bhat")), "ise_mentor_sig.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert m_ise_reg.status_code == 201
    assert m_ise_reg.get_json()["mentor"]["hod_id"] == "MITM-HOD-ISE"

    # Module 1: HOD Department Mentors directory strictly scopes & syncs mentors to HOD's own department
    cse_mentors_page = c_hod_cse.get("/mentors/")
    assert cse_mentors_page.status_code == 200
    assert b"Prof. Ananya Deshmukh" in cse_mentors_page.data
    assert b"Prof. Vikram Bhat" not in cse_mentors_page.data

    cse_mentors_api = c_hod_cse.get(f"/api/hod/mentors?q={mentor_id}").get_json()
    assert cse_mentors_api["total_count"] == 1
    assert cse_mentors_api["active_count"] == 1
    assert len(cse_mentors_api["mentors"]) == 1
    assert cse_mentors_api["mentors"][0]["mentor_id"] == mentor_id
    assert cse_mentors_api["mentors"][0]["hod_id"] == "MITM-HOD-CSE"

    # Case 4: Before Mentor approves, CSE HOD MUST NOT see applications; Student has NO signed copy button
    import pymupdf

    pre_student_detail = c_student.get(f"/leave/applications/{app1_id}")
    assert b"Download Signed Copy" not in pre_student_detail.data
    assert b"Signed copy will be available after approval." in pre_student_detail.data
    assert c_student.get(f"/leave/applications/{app1_id}/signed-copy.pdf").status_code == 403
    pre_pdf = c_student.get(f"/leave/applications/{app1_id}/letter.pdf")
    pre_doc = pymupdf.open(stream=pre_pdf.data, filetype="pdf")
    assert len(pre_doc[0].get_images(full=True)) == 0
    pre_doc.close()

    assert c_hod_cse.get("/api/hod/dashboard").get_json()["total"] == 0
    assert c_hod_cse.get(f"/api/hod/applications/{app1_id}").status_code == 403

    # Cannot send unapproved application to HOD
    m_csrf = get_api_csrf(c_mentor)
    assert (
        c_mentor.post(
            f"/api/mentors/applications/{app1_id}/send-to-hod",
            headers={"X-CSRFToken": m_csrf},
        ).status_code
        == 400
    )

    # 4. Mentor approves both applications -> mentor signature attached & Mentor-signed PDF saved,
    #    but NOT yet visible to HOD until Mentor explicitly clicks "Send to HOD"
    for aid in (app1_id, app2_id):
        m_ok = c_mentor.patch(
            f"/api/mentors/applications/{aid}/status",
            headers={"X-CSRFToken": m_csrf},
            json={"status": "Approved", "remarks": "Verified by mentor."},
        )
        assert m_ok.status_code == 200
        assert m_ok.get_json()["application"]["has_mentor_signature"] is True
        assert m_ok.get_json()["application"]["can_send_to_hod"] is True
        assert m_ok.get_json()["application"]["forwarded_to_hod"] is False

    # Mentor Portal UI displays "Send to HOD" button; HOD still MUST NOT see unforwarded apps!
    mentor_detail_page = c_mentor.get(f"/applications/{app1_id}")
    assert mentor_detail_page.status_code == 200
    assert b"Send to HOD" in mentor_detail_page.data
    assert c_hod_cse.get("/api/hod/dashboard").get_json()["total"] == 0
    assert c_hod_cse.get(f"/api/hod/applications/{app1_id}").status_code == 403

    # Case 1: Student Portal displays ONE single "Download Signed Copy" button (Mentor signature only = 1 image)
    mid_student_detail = c_student.get(f"/leave/applications/{app1_id}")
    assert b"Download Signed Copy" in mid_student_detail.data
    assert b"Download Mentor Signed Letter" not in mid_student_detail.data
    assert b"Download Final HOD Approved Letter" not in mid_student_detail.data

    mentor_signed_pdf = c_student.get(f"/leave/applications/{app1_id}/signed-copy.pdf")
    assert mentor_signed_pdf.status_code == 200
    assert mentor_signed_pdf.mimetype == "application/pdf"
    ms_doc = pymupdf.open(stream=mentor_signed_pdf.data, filetype="pdf")
    assert len(ms_doc) == 1
    ms_text = ms_doc[0].get_text("text")
    assert "STUDENT LEAVE APPLICATION" in ms_text
    assert "MENTOR APPROVAL" in ms_text
    assert "Mentor Name:" in ms_text
    assert "Mentor ID:" in ms_text
    assert "Department:" in ms_text
    assert "Approved Date:" in ms_text
    assert "Status: APPROVED" in ms_text
    assert len(ms_doc[0].get_images(full=True)) == 1
    ms_doc.close()

    mentor_dl_pdf = c_mentor.get(f"/applications/{app1_id}/letter.pdf?copy=mentor&download=1")
    md_doc = pymupdf.open(stream=mentor_dl_pdf.data, filetype="pdf")
    assert "MENTOR APPROVAL" in md_doc[0].get_text("text")
    assert len(md_doc[0].get_images(full=True)) == 1
    md_doc.close()

    # 5. Mentor clicks "Send to HOD" for app1 (via HTML form) and app2 (via API) -> forwards to CSE HOD
    send_html = c_mentor.post(
        f"/applications/{app1_id}/send-to-hod",
        data={"csrf_token": extract_csrf(mentor_detail_page.data)},
        follow_redirects=True,
    )
    assert send_html.status_code == 200
    assert b"Sent to HOD" in send_html.data

    send_api = c_mentor.post(
        f"/api/mentors/applications/{app2_id}/send-to-hod",
        headers={"X-CSRFToken": m_csrf},
    )
    assert send_api.status_code == 200
    assert send_api.get_json()["application"]["forwarded_to_hod"] is True
    assert send_api.get_json()["application"]["hod_id"] == "MITM-HOD-CSE"

    # Duplicate forwarding prevented
    dup_send = c_mentor.post(
        f"/api/mentors/applications/{app1_id}/send-to-hod",
        headers={"X-CSRFToken": m_csrf},
    )
    assert dup_send.status_code == 400
    assert "already been sent" in dup_send.get_json()["error"].lower()

    hod_notifs = c_hod_cse.get("/api/hod/notifications")
    assert hod_notifs.status_code == 200
    assert hod_notifs.get_json()["unread_count"] >= 2

    # Cross-department isolation: ISE HOD gets 403 on app1 & doc1
    assert c_hod_ise.get(f"/api/hod/applications/{app1_id}").status_code == 403
    assert c_hod_ise.get(f"/api/hod/documents/{doc1_id}").status_code == 403

    # HOD examines forwarded Mentor-signed PDF and supporting docs BEFORE approval; HOD signature MUST NOT appear
    pending_page = c_hod_cse.get("/applications/pending")
    assert pending_page.status_code == 200
    assert b"Aarav Sharma" in pending_page.data
    assert b"Mentor PDF" in pending_page.data

    hod_mentor_pdf = c_hod_cse.get(f"/api/hod/applications/{app1_id}/mentor-signed.pdf")
    assert hod_mentor_pdf.status_code == 200
    hmp_doc = pymupdf.open(stream=hod_mentor_pdf.data, filetype="pdf")
    assert len(hmp_doc[0].get_images(full=True)) == 1
    hmp_doc.close()

    pre_detail = c_hod_cse.get(f"/applications/{app1_id}")
    assert pre_detail.status_code == 200
    assert b"/hod-signature" not in pre_detail.data
    assert c_hod_cse.get(f"/applications/{app1_id}/hod-signature").status_code == 404
    assert c_hod_cse.get(f"/api/hod/applications/{app1_id}/signature").status_code == 404

    # CSE HOD previews document, adds remarks, and APPROVES -> HOD signature automatically attached alongside Mentor signature
    assert c_hod_cse.get(f"/api/hod/documents/{doc1_id}").data.startswith(b"%PDF-1.4")
    h_csrf = get_api_csrf(c_hod_cse)
    assert (
        c_hod_cse.patch(
            f"/api/hod/applications/{app1_id}/decision",
            headers={"X-CSRFToken": h_csrf},
            json={"action": "remarks", "remarks": "Medical proof verified."},
        ).status_code
        == 200
    )
    app_ok = c_hod_cse.patch(
        f"/api/hod/applications/{app1_id}/decision",
        headers={"X-CSRFToken": h_csrf},
        json={"action": "approve", "remarks": "Final HOD approval granted."},
    )
    assert app_ok.status_code == 200
    assert app_ok.get_json()["application"]["has_hod_signature"] is True

    post_detail = c_hod_cse.get(f"/applications/{app1_id}")
    assert b"/hod-signature" in post_detail.data
    assert b"Dr. Ramesh Hegde (MITM-HOD-CSE)" in post_detail.data
    assert b"Computer Science &amp; Engineering" in post_detail.data
    assert c_hod_cse.get(f"/applications/{app1_id}/hod-signature").data.startswith(b"%PDF-")
    assert c_hod_cse.get(f"/applications/{app1_id}/hod-signature?preview=png").data.startswith(b"\x89PNG")

    pdf_res = c_hod_cse.get(f"/applications/{app1_id}/letter.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF-")

    # Rejecting app2 without reason fails (400); with reason updates status & hides signature
    assert (
        c_hod_cse.patch(
            f"/api/hod/applications/{app2_id}/decision",
            headers={"X-CSRFToken": h_csrf},
            json={"action": "reject", "remarks": ""},
        ).status_code
        == 400
    )
    rej_ok = c_hod_cse.patch(
        f"/api/hod/applications/{app2_id}/decision",
        headers={"X-CSRFToken": h_csrf},
        json={"action": "reject", "remarks": "Internal assessment scheduled."},
    )
    assert rej_ok.status_code == 200
    assert rej_ok.get_json()["application"]["has_hod_signature"] is False
    assert b"/hod-signature" not in c_hod_cse.get(f"/applications/{app2_id}").data
    assert c_hod_cse.get(f"/applications/{app2_id}/hod-signature").status_code == 404

    # Student & Mentor portals reflect 7-stage status and BOTH Mentor-signed & Final HOD-approved PDFs are downloadable
    s_apps = {a["id"]: a for a in c_student.get("/api/leave/my-applications").get_json()["applications"]}
    assert s_apps[app1_id]["status"] == "Approved"
    assert s_apps[app1_id]["has_mentor_signature"] is True
    assert s_apps[app1_id]["has_hod_signature"] is True
    assert s_apps[app1_id]["detailed_status_badge"] == "Final Signed PDF Available"
    assert s_apps[app2_id]["status"] == "Rejected"
    assert s_apps[app2_id]["has_hod_signature"] is False
    assert "Internal assessment scheduled." in s_apps[app2_id]["mentor_remarks"]

    # Case 2: Student still sees ONLY ONE "Download Signed Copy" button, now downloading 2-signature PDF (Mentor + HOD)
    final_student_detail = c_student.get(f"/leave/applications/{app1_id}")
    assert b"Download Signed Copy" in final_student_detail.data
    assert b"Download Mentor Signed Letter" not in final_student_detail.data
    assert b"Download Final HOD Approved Letter" not in final_student_detail.data
    assert b"Final Signed PDF Available" in final_student_detail.data

    final_student_pdf = c_student.get(f"/leave/applications/{app1_id}/signed-copy.pdf")
    assert final_student_pdf.status_code == 200
    assert final_student_pdf.data.startswith(b"%PDF-")
    assert "Signed_Copy.pdf" in final_student_pdf.headers.get("Content-Disposition", "")
    fin_doc = pymupdf.open(stream=final_student_pdf.data, filetype="pdf")
    fin_text = fin_doc[0].get_text("text")
    assert "STUDENT LEAVE APPLICATION" in fin_text
    assert "MENTOR APPROVAL" in fin_text
    assert "HOD APPROVAL" in fin_text
    assert "HOD Name:" in fin_text
    assert "HOD ID:" in fin_text
    assert len(fin_doc[0].get_images(full=True)) == 2
    fin_doc.close()

    final_mentor_pdf = c_mentor.get(f"/applications/{app1_id}/letter.pdf")
    assert final_mentor_pdf.status_code == 200
    assert final_mentor_pdf.data.startswith(b"%PDF-")
    fm_doc = pymupdf.open(stream=final_mentor_pdf.data, filetype="pdf")
    assert len(fm_doc[0].get_images(full=True)) == 2
    fm_doc.close()

    final_hod_pdf = c_hod_cse.get(f"/applications/{app1_id}/letter.pdf?download=1")
    fh_doc = pymupdf.open(stream=final_hod_pdf.data, filetype="pdf")
    assert len(fh_doc[0].get_images(full=True)) == 2
    fh_doc.close()

    m_notifs = c_mentor.get("/api/mentors/notifications").get_json()["notifications"]
    titles = [n["title"] for n in m_notifs]
    assert any("HOD Approved" in t for t in titles)
    assert any("HOD Rejected" in t for t in titles)

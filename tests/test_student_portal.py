"""Comprehensive test suite for the Student Portal module."""

import io
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import create_app
from backend.models import ApplicationStatusHistory, EventCertificate, HOD, LeaveApplication, LeaveDocument, Mentor, MentorReassignmentLog, Notification, Student, db
from backend.services.auth_service import hash_password
from backend.services.leave_service import utcnow
from backend.services.notification_service import notify_status_update


def extract_csrf_token(html_bytes: bytes) -> str:
    html = html_bytes.decode("utf-8", errors="ignore")
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert match, "CSRF token not found in HTML response"
    return match.group(1)


@pytest.fixture
def app_ctx(tmp_path):
    """Create an isolated Flask app & database for testing."""
    db_path = tmp_path / "test_leave_portal.sqlite"
    upload_root = tmp_path / "uploads"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_ROOT": upload_root,
            "DOCUMENT_UPLOAD_DIR": upload_root / "documents",
            "CERTIFICATE_UPLOAD_DIR": upload_root / "certificates",
            "PROFILE_UPLOAD_DIR": upload_root / "profiles",
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-secret-key",
        }
    )
    with app.app_context():
        db.create_all()
        db.session.add_all(
            [
                Mentor(
                    mentor_id="MNT101",
                    mentor_name="Dr. Rajeshwari Kulkarni",
                    email="mentor101@college.edu",
                    department="Computer Science & Engineering",
                    password_hash=hash_password("MentorPass101!"),
                    status="active",
                ),
                Mentor(
                    mentor_id="MNT102",
                    mentor_name="Prof. Karthik Hegde",
                    email="mentor102@college.edu",
                    department="Information Science & Engineering",
                    password_hash=hash_password("MentorPass102!"),
                    status="active",
                ),
                Mentor(
                    mentor_id="MNT999",
                    mentor_name="Prof. Former Mentor",
                    email="mentor999@college.edu",
                    department="Mechanical Engineering",
                    password_hash=hash_password("MentorPass999!"),
                    status="inactive",
                ),
            ]
        )
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app_ctx):
    return app_ctx.test_client()


def get_api_csrf(client):
    res = client.get("/api/csrf-token")
    assert res.status_code == 200
    return res.get_json()["csrf_token"]


def register_student(
    client,
    usn="4SF23CS001",
    email="aarav@college.edu",
    name="Aarav Sharma",
    mentor_id="MNT101",
    pre_seed=True,
):
    if pre_seed:
        with client.application.app_context():
            norm_usn = usn.strip().upper()
            if not Student.query.filter_by(usn=norm_usn).first():
                db.session.add(
                    Student(
                        full_name=name,
                        usn=norm_usn,
                        department="Computer Science & Engineering",
                        semester="5th",
                        section="A",
                        academic_year="2026-27",
                        college_name="Maharaja Institute of Technology Mysuru",
                        college_email=f"{norm_usn.lower()}@mentee.mitm.edu",
                        email_verified=False,
                        mobile_number="9876543210",
                        mentor_id=mentor_id,
                        password_hash=hash_password(f"{norm_usn}@123"),
                        role="student",
                        is_active=True,
                    )
                )
                db.session.commit()

    res = client.get("/register")
    token = extract_csrf_token(res.data)
    return client.post(
        "/register",
        data={
            "csrf_token": token,
            "full_name": name,
            "usn": usn,
            "department": "Computer Science & Engineering",
            "semester": "5th",
            "section": "A",
            "academic_year": "2026-27",
            "college_email": email,
            "mobile_number": "9876543210",
            "confirm_details": "1",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )


def login_student(client, identifier="4SF23CS001", password="Password123"):
    res = client.get("/login")
    token = extract_csrf_token(res.data)
    return client.post(
        "/login",
        data={
            "csrf_token": token,
            "identifier": identifier,
            "password": password,
        },
        follow_redirects=True,
    )


def test_protected_routes_require_login(client):
    for route in ["/dashboard", "/leave/apply", "/leave/applications", "/profile/", "/notifications/"]:
        res = client.get(route, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]


def test_registration_duplicate_prevention_and_login_logout(client, app_ctx):
    res = register_student(client)
    assert res.status_code == 200
    assert b"Registration successful" in res.data

    # Duplicate USN blocked
    dup_usn = register_student(client, usn="4SF23CS001", email="other@college.edu")
    assert b"already registered" in dup_usn.data

    # Duplicate Email blocked
    dup_email = register_student(client, usn="4SF23CS002", email="aarav@college.edu")
    assert b"already registered" in dup_email.data

    # Verify password is hashed in DB
    with app_ctx.app_context():
        student = Student.query.filter_by(usn="4SF23CS001").first()
        assert student is not None
        assert student.password_hash != "Password123"

    # Login
    login_res = login_student(client)
    assert b"Welcome back, Aarav Sharma" in login_res.data

    # Logout
    dash = client.get("/dashboard")
    csrf = extract_csrf_token(dash.data)
    logout_res = client.post("/logout", data={"csrf_token": csrf}, follow_redirects=True)
    assert b"signed out securely" in logout_res.data
    assert client.get("/dashboard", follow_redirects=False).status_code == 302


def test_forgot_and_reset_password(client, app_ctx):
    register_student(client)
    res = client.get("/forgot-password")
    csrf = extract_csrf_token(res.data)
    app_ctx.debug = True
    forgot_res = client.post(
        "/forgot-password",
        data={"csrf_token": csrf, "identifier": "aarav@college.edu"},
        follow_redirects=True,
    )
    assert forgot_res.status_code == 200
    match = re.search(r"/reset-password/([A-Za-z0-9._-]+)", forgot_res.data.decode("utf-8"))
    assert match, "Reset link should appear in debug mode when SMTP is unconfigured"
    reset_path = f"/reset-password/{match.group(1)}"

    reset_page = client.get(reset_path)
    reset_csrf = extract_csrf_token(reset_page.data)
    done = client.post(
        reset_path,
        data={
            "csrf_token": reset_csrf,
            "password": "NewPassword99",
            "confirm_password": "NewPassword99",
        },
        follow_redirects=True,
    )
    assert b"Password reset successfully" in done.data
    assert b"Welcome back, Aarav Sharma" in login_student(client, password="NewPassword99").data


def test_apply_leave_documents_pdf_tracking_cancel_and_isolation(client, app_ctx):
    register_student(client, usn="4SF23CS001", email="aarav@college.edu", name="Aarav Sharma")
    register_student(client, usn="4SF23CS099", email="priya@college.edu", name="Priya Nair")

    login_student(client, identifier="4SF23CS001")
    apply_page = client.get("/leave/apply")
    assert b"4SF23CS001" in apply_page.data
    csrf = extract_csrf_token(apply_page.data)

    # Preview PDF before submission
    start = date.today() + timedelta(days=1)
    end = start + timedelta(days=2)
    preview_pdf = client.post(
        "/leave/preview-pdf",
        data={
            "csrf_token": csrf,
            "leave_type": "Medical Leave",
            "leave_duration": "Multiple Days",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "reason_text": "Recovering from viral fever as advised by doctor.",
            "letter_recipient": "The Class Mentor",
            "letter_subject": "Request for Medical Leave",
            "letter_body": "Kindly grant me 3 days of medical leave.",
            "download": "1",
        },
    )
    assert preview_pdf.status_code == 200
    assert preview_pdf.data.startswith(b"%PDF-")

    # Reject invalid spoofed file signature
    bad_upload = client.post(
        "/leave/apply",
        data={
            "csrf_token": csrf,
            "leave_type": "Medical Leave",
            "leave_duration": "Multiple Days",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "reason_text": "Recovering from viral fever as advised by doctor.",
            "letter_recipient": "The Class Mentor",
            "letter_subject": "Request for Medical Leave",
            "letter_body": "Kindly grant me 3 days of medical leave.",
            "document_categories": ["Medical Certificate"],
            "documents": (io.BytesIO(b"not-a-real-pdf"), "fake.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"failed content signature validation" in bad_upload.data

    # Submit valid application with valid PDF + PNG attachments
    valid_pdf = io.BytesIO(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF")
    valid_png = io.BytesIO(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    submit_res = client.post(
        "/leave/apply",
        data={
            "csrf_token": csrf,
            "leave_type": "Medical Leave",
            "leave_duration": "Multiple Days",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "reason_text": "Recovering from viral fever and advised bed rest for three days.",
            "letter_recipient": "The Class Mentor",
            "letter_subject": "Request for Medical Leave",
            "letter_body": "Kindly grant me medical leave for three days.",
            "document_categories": ["Medical Certificate", "Prescription"],
            "documents": [
                (valid_pdf, "medical_cert.pdf"),
                (valid_png, "prescription.png"),
            ],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert submit_res.status_code == 200
    assert b"submitted successfully" in submit_res.data
    assert b"Application Created" in submit_res.data
    assert b"Application Submitted" in submit_res.data
    assert b"Mentor Reviewing" in submit_res.data
    assert b"3 Days" in submit_res.data

    with app_ctx.app_context():
        app_obj = LeaveApplication.query.first()
        assert app_obj is not None
        assert float(app_obj.total_days) == 3.0
        docs = LeaveDocument.query.filter_by(application_id=app_obj.id).all()
        assert len(docs) == 2
        app_id = app_obj.id
        doc_id = docs[0].id

    # Download generated formal PDF letter
    letter_res = client.get(f"/leave/applications/{app_id}/letter.pdf")
    assert letter_res.status_code == 200
    assert letter_res.data.startswith(b"%PDF-")

    # Download private supporting document
    doc_res = client.get(f"/documents/{doc_id}")
    assert doc_res.status_code == 200
    assert doc_res.data.startswith(b"%PDF-1.4")

    # Cross-student isolation check: Student B cannot access Student A's application or doc
    dash_res = client.get("/dashboard")
    client.post("/logout", data={"csrf_token": extract_csrf_token(dash_res.data)})
    login_student(client, identifier="4SF23CS099")
    assert client.get(f"/leave/applications/{app_id}").status_code == 403
    assert client.get(f"/leave/applications/{app_id}/letter.pdf").status_code == 403
    assert client.get(f"/documents/{doc_id}").status_code == 403

    # Log back in as Student A and cancel Pending application
    dash_b = client.get("/dashboard")
    client.post("/logout", data={"csrf_token": extract_csrf_token(dash_b.data)})
    login_student(client, identifier="4SF23CS001")
    detail_page = client.get(f"/leave/applications/{app_id}")
    cancel_csrf = extract_csrf_token(detail_page.data)
    cancel_res = client.post(
        f"/leave/applications/{app_id}/cancel",
        data={"csrf_token": cancel_csrf},
        follow_redirects=True,
    )
    assert b"cancelled successfully" in cancel_res.data

    # Cancelling again must be blocked because it is no longer Pending
    second_cancel = client.post(
        f"/leave/applications/{app_id}/cancel",
        data={"csrf_token": extract_csrf_token(cancel_res.data)},
        follow_redirects=True,
    )
    assert b"Only Pending applications can be cancelled" in second_cancel.data


def test_profile_resubmission_and_notifications(client, app_ctx):
    register_student(client)
    login_student(client)

    # Profile mobile update & email verification flow
    prof_page = client.get("/profile/")
    csrf = extract_csrf_token(prof_page.data)
    mob_res = client.post(
        "/profile/update-mobile",
        data={"csrf_token": csrf, "mobile_number": "9123456789"},
        follow_redirects=True,
    )
    assert b"Mobile number updated successfully" in mob_res.data

    app_ctx.debug = True
    email_req = client.post(
        "/profile/request-email-change",
        data={"csrf_token": extract_csrf_token(mob_res.data), "new_email": "aarav.new@college.edu"},
        follow_redirects=True,
    )
    match = re.search(r"/verify-email/([A-Za-z0-9._-]+)", email_req.data.decode("utf-8"))
    assert match
    verify_res = client.get(f"/verify-email/{match.group(1)}", follow_redirects=True)
    assert b"Email address verified and updated" in verify_res.data
    assert b"aarav.new@college.edu" in verify_res.data

    # Profile picture upload
    pic_res = client.post(
        "/profile/upload-picture",
        data={
            "csrf_token": extract_csrf_token(verify_res.data),
            "profile_picture": (io.BytesIO(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"), "avatar.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Profile picture updated successfully" in pic_res.data
    assert client.get("/profile/avatar").status_code == 200

    # Create a Half Day leave & simulate mentor requesting resubmission
    apply_page = client.get("/leave/apply")
    apply_csrf = extract_csrf_token(apply_page.data)
    today_iso = date.today().isoformat()
    client.post(
        "/leave/apply",
        data={
            "csrf_token": apply_csrf,
            "leave_type": "Hackathon / Competition",
            "leave_duration": "Half Day",
            "half_day_session": "Afternoon",
            "start_date": today_iso,
            "end_date": today_iso,
            "reason_text": "Participating in Smart India Hackathon preliminary round.",
        },
        follow_redirects=True,
    )

    with app_ctx.app_context():
        student = Student.query.filter_by(usn="4SF23CS001").first()
        app_obj = LeaveApplication.query.filter_by(student_id=student.id).first()
        assert float(app_obj.total_days) == 0.5
        app_obj.status = "Resubmission Required"
        app_obj.mentor_remarks = "Please upload official hackathon invitation letter."
        app_obj.status_updated_at = utcnow()
        notify_status_update(
            student,
            app_obj,
            "Resubmission Required",
            mentor_remarks=app_obj.mentor_remarks,
        )
        db.session.commit()
        app_id = app_obj.id

    notif_page = client.get("/notifications/")
    assert b"Please upload official hackathon invitation letter." in notif_page.data
    mark_res = client.post(
        "/notifications/mark-all-read",
        data={"csrf_token": extract_csrf_token(notif_page.data)},
        follow_redirects=True,
    )
    assert b"All notifications marked as read" in mark_res.data

    # Resubmit application with proof
    detail_page = client.get(f"/leave/applications/{app_id}")
    resub = client.post(
        f"/leave/applications/{app_id}/resubmit",
        data={
            "csrf_token": extract_csrf_token(detail_page.data),
            "reason_text": "Participating in Smart India Hackathon preliminary round with official invite attached.",
            "document_categories": ["Hackathon Invitation"],
            "documents": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "invite.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Application resubmitted successfully" in resub.data
    assert b"Pending" in resub.data


# ---------------- Mentor ID Routing & API Integration Tests ---------------- #


def test_mentor_verification_and_registration_rules(client, app_ctx):
    # 1. Verify active mentor
    v_ok = client.get("/api/mentors/verify/mnt101")
    assert v_ok.status_code == 200
    v_data = v_ok.get_json()
    assert v_data["valid"] is True
    assert v_data["mentor"]["mentor_id"] == "MNT101"
    assert v_data["mentor"]["mentor_name"] == "Dr. Rajeshwari Kulkarni"

    # 2. Unadded USN lookup & HTML registration return exact message
    miss_lookup = client.get("/api/students/lookup-usn/4SF23CS010")
    assert miss_lookup.status_code == 404
    assert miss_lookup.get_json()["error"] == "Your student record is not available. Please contact your assigned mentor."

    bad_html = register_student(client, usn="4SF23CS010", email="s10@college.edu", pre_seed=False)
    assert b"Your student record is not available. Please contact your assigned mentor." in bad_html.data

    # 2b. Mentor-added student lookup returns fetched Name, Dept, Semester, Mentor ID & Mentor Name
    with app_ctx.app_context():
        db.session.add(
            Student(
                full_name="Sneha Bhat",
                usn="4SF23CS088",
                department="Computer Science & Engineering",
                semester="6th",
                section="A",
                academic_year="2026-27",
                college_name="Maharaja Institute of Technology Mysuru",
                college_email="4sf23cs088@mentee.mitm.edu",
                email_verified=False,
                mobile_number="9876508888",
                mentor_id="MNT101",
                password_hash=hash_password("4SF23CS088@123"),
                role="student",
                is_active=True,
            )
        )
        db.session.commit()

    found_lookup = client.get("/api/students/lookup-usn/4sf23cs088")
    assert found_lookup.status_code == 200
    found_json = found_lookup.get_json()
    assert found_json["found"] is True
    assert found_json["student"]["full_name"] == "Sneha Bhat"
    assert found_json["student"]["department"] == "Computer Science & Engineering"
    assert found_json["student"]["semester"] == "6th"
    assert found_json["student"]["mentor_id"] == "MNT101"
    assert found_json["student"]["mentor_name"] == "Dr. Rajeshwari Kulkarni"

    # Mismatched mobile number or missing confirmation fails; student cannot switch mentor via tampered mentor_id
    r_csrf = extract_csrf_token(client.get("/register").data)
    wrong_mob = client.post(
        "/register",
        data={
            "csrf_token": r_csrf,
            "usn": "4SF23CS088",
            "section": "B",
            "academic_year": "2026-27",
            "college_email": "sneha.bhat@college.edu",
            "mobile_number": "9999999999",
            "confirm_details": "1",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert b"does not match your mentor-registered student record" in wrong_mob.data

    no_confirm = client.post(
        "/register",
        data={
            "csrf_token": r_csrf,
            "usn": "4SF23CS088",
            "section": "B",
            "academic_year": "2026-27",
            "college_email": "sneha.bhat@college.edu",
            "mobile_number": "9876508888",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert b"Please confirm your fetched student details" in no_confirm.data

    ok_activate = client.post(
        "/register",
        data={
            "csrf_token": r_csrf,
            "usn": "4SF23CS088",
            "mentor_id": "MNT102",
            "section": "B",
            "academic_year": "2026-27",
            "college_email": "sneha.bhat@college.edu",
            "mobile_number": "9876508888",
            "confirm_details": "1",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert b"Registration successful" in ok_activate.data
    with app_ctx.app_context():
        activated = Student.query.filter_by(usn="4SF23CS088").first()
        assert activated.mentor_id == "MNT101"
        assert activated.email_verified is True

    assert client.get("/api/students/lookup-usn/4SF23CS088").status_code == 409

    csrf = get_api_csrf(client)
    bad_api = client.post(
        "/api/students/register",
        headers={"X-CSRFToken": csrf},
        json={
            "full_name": "Invalid Mentor Student",
            "usn": "4SF23CS011",
            "department": "Computer Science & Engineering",
            "semester": "5th",
            "section": "A",
            "college_email": "s11@college.edu",
            "mobile_number": "9876543210",
            "mentor_id": "INVALID01",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert bad_api.status_code == 400
    assert "not found" in bad_api.get_json()["error"]

    # 3. Inactive Mentor ID blocks registration (HTML pre-added & API)
    inactive_html = register_student(client, usn="4SF23CS012", email="s12@college.edu", mentor_id="MNT999")
    assert b"inactive" in inactive_html.data

    inactive_api = client.post(
        "/api/students/register",
        headers={"X-CSRFToken": csrf},
        json={
            "full_name": "Inactive Mentor Student",
            "usn": "4SF23CS013",
            "department": "Computer Science & Engineering",
            "semester": "5th",
            "section": "A",
            "college_email": "s13@college.edu",
            "mobile_number": "9876543210",
            "mentor_id": "MNT999",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert inactive_api.status_code == 400
    assert "inactive" in inactive_api.get_json()["error"]

    # 4. Valid active Mentor ID allows API registration
    ok_api = client.post(
        "/api/students/register",
        headers={"X-CSRFToken": csrf},
        json={
            "full_name": "Valid Mentor Student",
            "usn": "4SF23CS014",
            "department": "Computer Science & Engineering",
            "semester": "5th",
            "section": "A",
            "college_email": "s14@college.edu",
            "mobile_number": "9876543210",
            "mentor_id": "mnt101",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert ok_api.status_code == 201
    assert ok_api.get_json()["student"]["mentor_id"] == "MNT101"


def test_leave_routing_tamper_protection_mentor_isolation_and_history(app_ctx):
    c_student = app_ctx.test_client()
    c_mentor_a = app_ctx.test_client()
    c_mentor_b = app_ctx.test_client()

    # Register Student under MNT101 via API
    s_csrf = get_api_csrf(c_student)
    reg = c_student.post(
        "/api/students/register",
        headers={"X-CSRFToken": s_csrf},
        json={
            "full_name": "Rohan Verma",
            "usn": "4SF23CS050",
            "department": "Computer Science & Engineering",
            "semester": "6th",
            "section": "B",
            "college_email": "rohan@college.edu",
            "mobile_number": "9876501234",
            "mentor_id": "MNT101",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert reg.status_code == 201

    # Login student via API & check profile
    login_s = c_student.post(
        "/api/students/login",
        headers={"X-CSRFToken": s_csrf},
        json={"identifier": "4SF23CS050", "password": "Password123"},
    )
    assert login_s.status_code == 200
    s_csrf = get_api_csrf(c_student)
    prof = c_student.get("/api/students/profile")
    assert prof.status_code == 200
    assert prof.get_json()["student"]["mentor_id"] == "MNT101"

    # Student tries to tamper mentor_id in POST /api/leave/apply -> MUST still route to MNT101!
    start_iso = (date.today() + timedelta(days=1)).isoformat()
    apply_res = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s_csrf},
        json={
            "leave_type": "Workshop / Seminar",
            "leave_duration": "Full Day",
            "start_date": start_iso,
            "end_date": start_iso,
            "reason_text": "Attending cloud architecture workshop at university.",
            "mentor_id": "MNT102",
        },
    )
    assert apply_res.status_code == 201
    app_data = apply_res.get_json()["application"]
    app_id = app_data["id"]
    assert app_data["mentor_id"] == "MNT101"

    # Mentor B (MNT102) logs in and MUST NOT see or modify MNT101's application
    mb_csrf = get_api_csrf(c_mentor_b)
    assert c_mentor_b.post(
        "/api/mentor/login",
        headers={"X-CSRFToken": mb_csrf},
        json={"mentor_id": "MNT102", "password": "MentorPass102!"},
    ).status_code == 200
    mb_csrf = get_api_csrf(c_mentor_b)

    mb_list = c_mentor_b.get("/api/mentor/applications")
    assert mb_list.status_code == 200
    assert len(mb_list.get_json()["applications"]) == 0
    assert c_mentor_b.get(f"/api/mentor/applications/{app_id}").status_code == 403
    assert (
        c_mentor_b.patch(
            f"/api/mentor/applications/{app_id}/status",
            headers={"X-CSRFToken": mb_csrf},
            json={"status": "Approved", "remarks": "Unauthorized attempt"},
        ).status_code
        == 403
    )

    # Mentor A (MNT101) logs in and views assigned application
    ma_csrf = get_api_csrf(c_mentor_a)
    assert c_mentor_a.post(
        "/api/mentor/login",
        headers={"X-CSRFToken": ma_csrf},
        json={"mentor_id": "MNT101", "password": "MentorPass101!"},
    ).status_code == 200
    ma_csrf = get_api_csrf(c_mentor_a)

    ma_list = c_mentor_a.get("/api/mentor/applications")
    assert ma_list.status_code == 200
    assert len(ma_list.get_json()["applications"]) == 1
    assert c_mentor_a.get(f"/api/mentor/applications/{app_id}").status_code == 200

    # Reject without remarks must fail with 400
    no_remarks = c_mentor_a.patch(
        f"/api/mentor/applications/{app_id}/status",
        headers={"X-CSRFToken": ma_csrf},
        json={"status": "Rejected", "remarks": ""},
    )
    assert no_remarks.status_code == 400

    # Mentor A moves to Under Review, then Approved
    under_rev = c_mentor_a.patch(
        f"/api/mentor/applications/{app_id}/status",
        headers={"X-CSRFToken": ma_csrf},
        json={"status": "Under Review", "remarks": "Verifying workshop schedule."},
    )
    assert under_rev.status_code == 200
    assert under_rev.get_json()["application"]["status"] == "Under Review"

    approved = c_mentor_a.patch(
        f"/api/mentor/applications/{app_id}/status",
        headers={"X-CSRFToken": ma_csrf},
        json={"status": "Approved", "remarks": "Approved for academic workshop."},
    )
    assert approved.status_code == 200
    approved_app = approved.get_json()["application"]
    assert approved_app["status"] == "Approved"
    assert approved_app["reviewed_at"] is not None

    # Student receives updated status, history, and notifications
    my_apps = c_student.get("/api/leave/my-applications")
    assert my_apps.status_code == 200
    s_app = my_apps.get_json()["applications"][0]
    assert s_app["status"] == "Approved"
    assert s_app["mentor_remarks"] == "Approved for academic workshop."
    stages = [h["stage"] for h in s_app["status_history"]]
    assert stages == [
        "Application Created",
        "Application Submitted",
        "Mentor Reviewing",
        "Approved",
    ]

    notif_page = c_student.get("/notifications/")
    assert b"Approved for academic workshop." in notif_page.data
    dash_page = c_student.get("/dashboard")
    assert b"Dr. Rajeshwari Kulkarni" in dash_page.data


def test_two_step_leave_and_certificate_lock_rules(app_ctx):
    """Verify Step 2 stays locked until BOTH Mentor and HOD approve, and keeps docs separate."""
    c_s1 = app_ctx.test_client()
    c_s2 = app_ctx.test_client()
    register_student(c_s1, usn="4SF23CS201", email="s201@college.edu", name="Karthik Student")
    register_student(c_s2, usn="4SF23CS202", email="s202@college.edu", name="Other Student")

    login_student(c_s1, identifier="4SF23CS201")
    s1_csrf = get_api_csrf(c_s1)
    start_iso = (date.today() + timedelta(days=2)).isoformat()

    # Step 1: Submit with requested new leave type + supporting document
    apply_res = c_s1.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s1_csrf},
        data={
            "leave_type": "Technical Event / Hackathon",
            "leave_duration": "Full Day",
            "start_date": start_iso,
            "end_date": start_iso,
            "reason_text": "Selected for national hackathon finals with team.",
            "document_categories": ["Hackathon Invitation"],
            "documents": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "event_circular.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert apply_res.status_code == 201
    app_id = apply_res.get_json()["application"]["id"]
    assert apply_res.get_json()["application"]["step2_unlocked"] is False

    # Condition 1: Pending -> Step 2 LOCKED (403)
    lock_pending = c_s1.post(
        f"/api/leave/applications/{app_id}/certificates",
        headers={"X-CSRFToken": s1_csrf},
        data={
            "event_name": "Hackathon 2026",
            "event_date": start_iso,
            "certificate_category": "Participation Certificate",
            "certificates": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "cert.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert lock_pending.status_code == 403
    assert b"Step 2 is Locked" in c_s1.get(f"/leave/applications/{app_id}").data

    # Condition 2: Mentor approval ALONE -> Step 2 MUST STILL BE LOCKED!
    with app_ctx.app_context():
        app_obj = db.session.get(LeaveApplication, app_id)
        app_obj.status = "Approved"
        app_obj.hod_status = "Pending"
        db.session.commit()

    lock_mentor_only = c_s1.post(
        f"/api/leave/applications/{app_id}/certificates",
        headers={"X-CSRFToken": s1_csrf},
        data={
            "event_name": "Hackathon 2026",
            "event_date": start_iso,
            "certificate_category": "Participation Certificate",
            "certificates": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "cert.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert lock_mentor_only.status_code == 403
    assert c_s1.post(
        f"/leave/applications/{app_id}/certificates",
        data={
            "csrf_token": extract_csrf_token(c_s1.get(f"/leave/applications/{app_id}").data),
            "event_name": "Hackathon 2026",
            "event_date": start_iso,
            "certificate_category": "Participation Certificate",
            "certificates": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "cert.pdf"),
        },
        content_type="multipart/form-data",
    ).status_code == 403

    # Condition 3: HOD approval ALONE (without Mentor approval) -> Step 2 MUST BE LOCKED!
    with app_ctx.app_context():
        app_obj = db.session.get(LeaveApplication, app_id)
        app_obj.status = "Pending"
        app_obj.hod_status = "Approved"
        db.session.commit()

    assert (
        c_s1.post(
            f"/api/leave/applications/{app_id}/certificates",
            headers={"X-CSRFToken": s1_csrf},
            data={
                "event_name": "Hackathon 2026",
                "event_date": start_iso,
                "certificate_category": "Participation Certificate",
                "certificates": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "cert.pdf"),
            },
            content_type="multipart/form-data",
        ).status_code
        == 403
    )

    # Condition 4: BOTH Mentor and HOD approved -> Step 2 UNLOCKS!
    with app_ctx.app_context():
        app_obj = db.session.get(LeaveApplication, app_id)
        app_obj.status = "Approved"
        app_obj.hod_status = "Approved"
        app_obj.hod_id = "MITM-HOD-CSE"
        db.session.commit()

    dash = c_s1.get("/dashboard")
    assert b"Step 1" in dash.data or b"STEP 1" in dash.data
    assert b"STEP 2" in dash.data
    assert b"Unlocked" in dash.data

    # Upload multiple Step 2 certificates (PDF + PNG)
    up_res = c_s1.post(
        f"/api/leave/applications/{app_id}/certificates",
        headers={"X-CSRFToken": s1_csrf},
        data={
            "event_name": "National Hackathon 2026",
            "event_date": start_iso,
            "certificate_category": "Winner Certificate",
            "description": "Won 1st prize in cloud track.",
            "certificates": [
                (io.BytesIO(b"%PDF-1.4\n%%EOF"), "winner_cert.pdf"),
                (io.BytesIO(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"), "trophy_cert.png"),
            ],
        },
        content_type="multipart/form-data",
    )
    assert up_res.status_code == 201
    certs = up_res.get_json()["certificates"]
    assert len(certs) == 2
    cert_id = certs[0]["id"]

    # Step 2 certificates are stored separately from Step 1 supporting documents
    with app_ctx.app_context():
        app_obj = db.session.get(LeaveApplication, app_id)
        assert len(app_obj.documents) == 1
        assert len(app_obj.certificates) == 2
        assert EventCertificate.query.count() == 2

    # Owning student can view/download certificate & see /leave/certificates hub
    assert c_s1.get(f"/certificates/{cert_id}").status_code == 200
    assert c_s1.get(f"/api/certificates/{cert_id}").data.startswith(b"%PDF-1.4")
    hub = c_s1.get("/leave/certificates")
    assert hub.status_code == 200
    assert b"National Hackathon 2026" in hub.data
    assert b"Winner Certificate" in hub.data

    # Another student CANNOT access or upload certificates for Student 1's leave
    login_student(c_s2, identifier="4SF23CS202")
    s2_csrf = get_api_csrf(c_s2)
    assert c_s2.get(f"/certificates/{cert_id}").status_code == 403
    assert c_s2.get(f"/api/certificates/{cert_id}").status_code == 403
    assert (
        c_s2.post(
            f"/api/leave/applications/{app_id}/certificates",
            headers={"X-CSRFToken": s2_csrf},
            data={
                "event_name": "Tamper",
                "event_date": start_iso,
                "certificate_category": "Participation Certificate",
                "certificates": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "x.pdf"),
            },
            content_type="multipart/form-data",
        ).status_code
        == 403
    )


def test_qr_scanner_ui_live_dashboard_status_and_authorized_mentor_reassignment(app_ctx):
    c_student = app_ctx.test_client()
    c_mentor_a = app_ctx.test_client()
    c_mentor_b = app_ctx.test_client()

    # 1. Registration page no longer exposes QR Scanner modal or Mentor ID input
    reg_page = c_student.get("/register")
    assert reg_page.status_code == 200
    assert b"Scan Mentor QR Code" not in reg_page.data
    assert b"qrScannerModal" not in reg_page.data
    assert b'name="mentor_id"' not in reg_page.data

    # 2. Seed an active Department HOD in shared database
    with app_ctx.app_context():
        hod = HOD(
            hod_id="MITM-HOD-CSE",
            employee_id="EMP-HOD-01",
            full_name="Dr. Kavitha Rao",
            department="Computer Science & Engineering",
            email="hod.cse@college.edu",
            mobile_number="9876543200",
            password_hash=hash_password("HodPass123!"),
            status="active",
        )
        db.session.add(hod)
        db.session.commit()

    # Register & login student under MNT101
    register_student(client=c_student, usn="4SF23CS301", email="qrstudent@college.edu", name="Meera Iyer", mentor_id="MNT101")
    login_student(c_student, identifier="4SF23CS301")
    s_csrf = get_api_csrf(c_student)

    # Submit a leave application
    start_iso = (date.today() + timedelta(days=2)).isoformat()
    apply_res = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s_csrf},
        json={
            "leave_type": "Technical Event / Hackathon",
            "leave_duration": "Full Day",
            "start_date": start_iso,
            "end_date": start_iso,
            "reason_text": "Participating in national level hackathon event.",
            "letter_recipient": "The Class Mentor",
            "letter_subject": "Hackathon Leave",
            "letter_body": "Requesting permission to attend the hackathon.",
        },
    )
    assert apply_res.status_code == 201
    app_id = apply_res.get_json()["application"]["id"]

    # 3. Real-time /api/dashboard/status reflects My Mentor, My HOD, and live workflow stage
    status_res = c_student.get("/api/dashboard/status")
    assert status_res.status_code == 200
    payload = status_res.get_json()
    assert payload["mentor"]["mentor_id"] == "MNT101"
    assert payload["mentor"]["connection_status"] == "Connected"
    assert payload["hod"]["hod_id"] == "MITM-HOD-CSE"
    assert payload["hod"]["full_name"] == "Dr. Kavitha Rao"
    assert payload["unlocked_count"] == 0
    assert payload["applications"][0]["mentor_approval_status"] == "Pending"
    assert payload["applications"][0]["hod_approval_status"] == "Pending"
    assert payload["applications"][0]["workflow_status_label"] == "Mentor approval pending"
    assert payload["applications"][0]["step2_unlocked"] is False

    # Mentor approves -> status shifts to HOD approval pending; then HOD approves -> Step 2 unlocked
    with app_ctx.app_context():
        app_obj = db.session.get(LeaveApplication, app_id)
        app_obj.status = "Approved"
        app_obj.hod_status = "Pending"
        db.session.commit()

    mid_status = c_student.get("/api/dashboard/status").get_json()
    assert mid_status["applications"][0]["mentor_approval_status"] == "Approved"
    assert mid_status["applications"][0]["workflow_status_label"] == "Mentor approved · HOD approval pending"
    assert mid_status["applications"][0]["step2_unlocked"] is False

    with app_ctx.app_context():
        app_obj = db.session.get(LeaveApplication, app_id)
        app_obj.status = "Approved"
        app_obj.hod_status = "Approved"
        app_obj.hod_id = "MITM-HOD-CSE"
        student_id = app_obj.student_id
        db.session.commit()

    final_status = c_student.get("/api/dashboard/status").get_json()
    assert final_status["unlocked_count"] == 1
    assert final_status["applications"][0]["hod_approval_status"] == "Approved"
    assert final_status["applications"][0]["workflow_status_label"] == "HOD approved · Step 2 unlocked"
    assert final_status["applications"][0]["step2_unlocked"] is True

    # 4. Authorized Mentor Reassignment checks
    # Unauthenticated / student client cannot call mentor reassignment
    unauth_reassign = c_student.post(
        f"/api/students/{student_id}/reassign-mentor",
        headers={"X-CSRFToken": s_csrf},
        json={"new_mentor_id": "MNT102", "reason": "Student trying self-change"},
    )
    assert unauth_reassign.status_code == 401

    # Non-owning mentor (MNT102) gets 403 Forbidden
    mb_csrf = get_api_csrf(c_mentor_b)
    assert c_mentor_b.post(
        "/api/mentor/login",
        headers={"X-CSRFToken": mb_csrf},
        json={"mentor_id": "MNT102", "password": "MentorPass102!"},
    ).status_code == 200
    mb_csrf = get_api_csrf(c_mentor_b)
    assert (
        c_mentor_b.post(
            f"/api/students/{student_id}/reassign-mentor",
            headers={"X-CSRFToken": mb_csrf},
            json={"new_mentor_id": "MNT102", "reason": "Unauthorized transfer attempt"},
        ).status_code
        == 403
    )

    # Owning mentor (MNT101) logs in: blank reason rejected (400), invalid mentor rejected (400), valid succeeds (200)
    ma_csrf = get_api_csrf(c_mentor_a)
    assert c_mentor_a.post(
        "/api/mentor/login",
        headers={"X-CSRFToken": ma_csrf},
        json={"mentor_id": "MNT101", "password": "MentorPass101!"},
    ).status_code == 200
    ma_csrf = get_api_csrf(c_mentor_a)

    assert (
        c_mentor_a.post(
            f"/api/students/{student_id}/reassign-mentor",
            headers={"X-CSRFToken": ma_csrf},
            json={"new_mentor_id": "MNT102", "reason": "no"},
        ).status_code
        == 400
    )
    assert (
        c_mentor_a.post(
            f"/api/students/{student_id}/reassign-mentor",
            headers={"X-CSRFToken": ma_csrf},
            json={"new_mentor_id": "NOPE999", "reason": "Departmental mentor rotation"},
        ).status_code
        == 400
    )

    ok_reassign = c_mentor_a.post(
        f"/api/students/{student_id}/reassign-mentor",
        headers={"X-CSRFToken": ma_csrf},
        json={"new_mentor_id": "MNT102", "reason": "Section faculty reallocation for semester 6"},
    )
    assert ok_reassign.status_code == 200
    assert ok_reassign.get_json()["student"]["mentor_id"] == "MNT102"

    # Log entry & notification recorded; new leave routes to MNT102
    with app_ctx.app_context():
        logs = MentorReassignmentLog.query.filter_by(student_id=student_id).all()
        assert len(logs) == 1
        assert logs[0].old_mentor_id == "MNT101"
        assert logs[0].new_mentor_id == "MNT102"
        assert Notification.query.filter_by(student_id=student_id).count() >= 1

    start_iso_2 = (date.today() + timedelta(days=5)).isoformat()
    next_leave = c_student.post(
        "/api/leave/apply",
        headers={"X-CSRFToken": s_csrf},
        json={
            "leave_type": "Workshop / Seminar",
            "leave_duration": "Full Day",
            "start_date": start_iso_2,
            "end_date": start_iso_2,
            "reason_text": "Attending cloud security seminar after mentor reassignment.",
            "letter_recipient": "The Class Mentor",
            "letter_subject": "Seminar Leave",
            "letter_body": "Requesting leave for cloud security seminar.",
        },
    )
    assert next_leave.status_code == 201
    assert next_leave.get_json()["application"]["mentor_id"] == "MNT102"

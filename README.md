# Maharaja Institute of Technology Mysuru — Smart Student Leave Application Management System

A complete, multi-portal Leave Application, Digital Signature Approval, and Step 2 Achievement Verification System built for **Maharaja Institute of Technology Mysuru** using four independent Flask web portals connected through a shared MySQL database (`student_leave_portal`).

<p align="center">
  <img src="backend/static/images/mit_mysore_logo.png" alt="Maharaja Institute of Technology Mysuru Logo" width="120" />
</p>

## Portal Links

| Portal | Local URL | Login Link | Registration Link | Source Folder |
| :--- | :--- | :--- | :--- | :--- |
| **1. Student Portal** | http://127.0.0.1:5000 | http://127.0.0.1:5000/login | http://127.0.0.1:5000/register | [`backend/`](backend/) |
| **2. Mentor Portal** | http://127.0.0.1:5001 | http://127.0.0.1:5001/login | http://127.0.0.1:5001/register | [`mentor-portal/`](mentor-portal/) |
| **3. HOD Portal** | http://127.0.0.1:5002 | http://127.0.0.1:5002/login | http://127.0.0.1:5002/register | [`hod-portal/`](hod-portal/) |
| **4. Attendance Coordinator Portal** | http://127.0.0.1:5003 | http://127.0.0.1:5003/login | http://127.0.0.1:5003/register | [`attendance-coordinator-portal/`](attendance-coordinator-portal/) |

## End-to-End Approval & Digital Signature Workflow

1. **Mentor Registers Mentees**: Faculty mentor registers directly ([Mentor Portal](http://127.0.0.1:5001/register)), uploads their permanent digital signature (PNG/JPG/PDF), receives an auto-generated `MITM-Mxxx` Mentor ID, and adds assigned students in **My Mentees**.
2. **Student Account Verification & Step 1 Leave Submission**: Student verifies their USN ([Student Portal](http://127.0.0.1:5000/register)), automatically links to their assigned mentor, and submits a leave application with Step 1 supporting documents.
3. **Mentor Approval & Forwarding**: Mentor reviews the application, approves it (automatically embedding the Mentor's registered signature), and forwards it to the department HOD.
4. **HOD Final Approval**: Department HOD (`MITM-HOD-<DEPT>`) registers once with their permanent signature ([HOD Portal](http://127.0.0.1:5002/register)), reviews forwarded applications, and approves them (preserving the Mentor's signature and embedding the HOD's signature).
5. **Step 2 Unlock & Certificate Upload**: Once both Mentor and HOD approve, Step 2 unlocks in the Student Portal so the student can upload event/participation/winner certificates.
6. **Attendance Coordinator Verification**: Department Attendance Coordinator (`MITM-AC-<DEPT>-01`) registers once with their permanent signature ([Coordinator Portal](http://127.0.0.1:5003/register)), views the complete application letter with **both Mentor and HOD signatures**, verifies Step 2 certificates, and seals the final 3-signature PDF.
7. **Unified Student Download**: Students always use the single **Download Signed Copy** button to download the latest signed PDF version (`1`, `2`, or `3` signatures depending on current approval stage).

## Project Structure

- [`config/`](config/) & [`database/`](database/) — Shared MySQL DDL (`schema.sql`), initialization (`init_db.py`), and environment configuration (`settings.py`).
- [`backend/`](backend/) — Student Portal Flask app, models, services, routes, templates, and static assets (`http://127.0.0.1:5000`).
- [`mentor-portal/`](mentor-portal/) — Separate Mentor Management & Approval Portal (`http://127.0.0.1:5001`).
- [`hod-portal/`](hod-portal/) — Separate HOD Leave Approval Portal (`http://127.0.0.1:5002`).
- [`attendance-coordinator-portal/`](attendance-coordinator-portal/) — Separate Attendance Coordinator Portal (`http://127.0.0.1:5003`).
- [`tests/`](tests/) — Automated pytest integration tests for the Student Portal alongside per-portal test suites.

## Setup & Running Locally

1. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
2. **Start MySQL** (e.g., XAMPP MySQL on `127.0.0.1:3306`) and configure `.env` from [`.env.example`](.env.example) if needed.
3. **Initialize the shared MySQL schema** (in order):
   ```bash
   python database/init_db.py
   python mentor-portal/database/init_db.py
   python hod-portal/database/init_db.py
   python attendance-coordinator-portal/database/init_db.py
   ```
4. **Run all four portals** (each in its own terminal):
   ```bash
   python run.py                                  # Student Portal -> http://127.0.0.1:5000
   python mentor-portal/run.py                    # Mentor Portal  -> http://127.0.0.1:5001
   python hod-portal/run.py                       # HOD Portal     -> http://127.0.0.1:5002
   python attendance-coordinator-portal/run.py    # Coordinator    -> http://127.0.0.1:5003
   ```
5. **Run automated test suites** (one portal per pytest invocation):
   ```bash
   pytest tests/test_student_portal.py -v
   pytest mentor-portal/tests/test_mentor_portal.py -v
   pytest hod-portal/tests/test_hod_portal.py -v
   pytest attendance-coordinator-portal/tests/test_coordinator_portal.py -v
   ```

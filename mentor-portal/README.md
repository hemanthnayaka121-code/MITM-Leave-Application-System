# Mentor Management & Approval Portal

A separate Flask + MySQL faculty portal for the Smart Student Leave Application Management System. It runs independently from the Student Portal (default port `5001`) while sharing the `student_leave_portal` MySQL database and REST integration endpoints.

## Workflow

1. **Direct Mentor Registration** (`/register` or `POST /api/mentors/register`) — validates fields, prevents duplicate Employee IDs and emails, atomically generates a permanent unique Mentor ID (`MITM-M001`, `MITM-M002`, ...), and activates the mentor account immediately.
2. **Mentor Login & Dashboard** (`/login`, `/dashboard`) — mentors sign in right away, view their generated Mentor ID with Copy ID & QR/ID Card PDF actions, and see real-time statistics.
3. **Student Portal Integration** — students enter the Mentor ID in the separate Student Portal (`http://127.0.0.1:5000`); the Student Portal verifies the ID against the shared `mentors` table, displays the mentor's name, and routes leave applications directly to that mentor.

## Setup & Running Locally

1. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
2. **Initialize shared database additions**:
   ```bash
   python database/init_db.py
   ```
3. **Start the Mentor Portal**:
   ```bash
   python run.py
   ```
   Open `http://127.0.0.1:5001` in your browser.
4. **Run automated tests**:
   ```bash
   pytest -v
   ```

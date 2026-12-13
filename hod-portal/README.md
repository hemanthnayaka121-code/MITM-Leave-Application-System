# HOD Leave Approval Portal

An independent Flask + MySQL portal for Department Heads (HODs) in the Smart Student Leave Application Management System. Runs separately on port `5002` while integrating with the existing Student Portal (`5000`) and Mentor Portal (`5001`) through the shared `student_leave_portal` MySQL database.

## Setup & Running Locally

1. **Initialize shared database additions**:
   ```bash
   python hod-portal/database/init_db.py
   ```
2. **Start the HOD Portal**:
   ```bash
   python hod-portal/run.py
   ```
   Open `http://127.0.0.1:5002` in your browser.
3. **Run automated tests**:
   ```bash
   pytest hod-portal/tests/test_hod_portal.py -v
   ```

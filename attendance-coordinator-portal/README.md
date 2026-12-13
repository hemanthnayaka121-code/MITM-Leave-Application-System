# Attendance Coordinator Portal

Independent fourth portal for the **Smart Student Leave Application & Approval Management System**, connected to the shared MySQL database (`student_leave_portal`) alongside the Student Portal (`:5000`), Mentor Portal (`:5001`), and HOD Portal (`:5002`).

## Run Locally

```powershell
python attendance-coordinator-portal/database/init_db.py
python attendance-coordinator-portal/run.py
```

Default URL: `http://127.0.0.1:5003`

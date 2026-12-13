"""Read-only department-scoped shared data queries for the Attendance Coordinator Portal."""

from sqlalchemy import or_

from backend.models import (
    HOD,
    AttendanceCoordinator,
    Department,
    EventCertificate,
    LeaveApplication,
    LeaveDocument,
    Mentor,
    Student,
)


def get_department_dashboard_summary(coordinator: AttendanceCoordinator) -> dict:
    """Compute real-time department overview counts from existing shared tables."""
    dept_name = coordinator.department
    dept_record = Department.query.filter_by(department_name=dept_name).first()
    dept_hod = HOD.query.filter_by(department=dept_name, status="active").first()

    total_mentors = Mentor.query.filter_by(department=dept_name).count()
    active_mentors = Mentor.query.filter_by(department=dept_name, status="active").count()
    total_students = Student.query.filter_by(department=dept_name).count()

    dept_apps_q = LeaveApplication.query.join(Student, LeaveApplication.student_id == Student.id).filter(
        Student.department == dept_name
    )
    total_applications = dept_apps_q.count()
    approved_leaves = dept_apps_q.filter(
        LeaveApplication.status == "Approved",
        LeaveApplication.hod_status == "Approved",
    ).count()
    rejected_leaves = dept_apps_q.filter(LeaveApplication.status == "Rejected").count()

    pending_certificates_count = (
        EventCertificate.query.join(Student, EventCertificate.student_id == Student.id)
        .filter(Student.department == dept_name)
        .count()
    )
    supporting_docs_count = (
        LeaveDocument.query.join(Student, LeaveDocument.student_id == Student.id)
        .filter(Student.department == dept_name)
        .count()
    )

    recent_students = (
        Student.query.filter_by(department=dept_name)
        .order_by(Student.created_at.desc())
        .limit(5)
        .all()
    )
    recent_mentors = (
        Mentor.query.filter_by(department=dept_name)
        .order_by(Mentor.mentor_name.asc())
        .limit(5)
        .all()
    )

    return {
        "department_record": dept_record,
        "department_hod": dept_hod,
        "total_mentors": total_mentors,
        "active_mentors": active_mentors,
        "total_students": total_students,
        "total_applications": total_applications,
        "approved_leaves": approved_leaves,
        "rejected_leaves": rejected_leaves,
        "pending_certificates_count": pending_certificates_count,
        "supporting_docs_count": supporting_docs_count,
        "recent_students": recent_students,
        "recent_mentors": recent_mentors,
    }


def get_department_mentors(coordinator: AttendanceCoordinator, search_query: str = ""):
    """Fetch existing Mentor Portal records strictly for this coordinator's department."""
    q = Mentor.query.filter_by(department=coordinator.department)
    cleaned = (search_query or "").strip()
    if cleaned:
        like_term = f"%{cleaned}%"
        q = q.filter(or_(Mentor.mentor_name.ilike(like_term), Mentor.mentor_id.ilike(like_term)))
    return q.order_by(Mentor.mentor_name.asc(), Mentor.mentor_id.asc()).all()


def get_department_students(coordinator: AttendanceCoordinator, search_query: str = "", semester: str = ""):
    """Fetch existing Student Portal records strictly for this coordinator's department."""
    q = Student.query.filter_by(department=coordinator.department)
    cleaned = (search_query or "").strip()
    if cleaned:
        like_term = f"%{cleaned}%"
        q = q.filter(or_(Student.full_name.ilike(like_term), Student.usn.ilike(like_term)))
    if semester:
        q = q.filter(Student.semester == semester.strip())
    return q.order_by(Student.full_name.asc(), Student.usn.asc()).all()


def get_department_certificates(coordinator: AttendanceCoordinator):
    """Fetch submitted Step 2 certificates strictly in this coordinator's department (read-only)."""
    return (
        EventCertificate.query.join(Student, EventCertificate.student_id == Student.id)
        .filter(Student.department == coordinator.department)
        .order_by(EventCertificate.uploaded_at.desc())
        .all()
    )


def get_department_documents_by_status(coordinator: AttendanceCoordinator, doc_scope: str):
    """Fetch leave applications/documents strictly within department by approval state (read-only)."""
    q = LeaveApplication.query.join(Student, LeaveApplication.student_id == Student.id).filter(
        Student.department == coordinator.department
    )
    if doc_scope == "verified":
        q = q.filter(LeaveApplication.status == "Approved", LeaveApplication.hod_status == "Approved")
    elif doc_scope == "rejected":
        q = q.filter(LeaveApplication.status == "Rejected")
    return q.order_by(LeaveApplication.submitted_at.desc()).all()

"""Department-scoped mentor directory & synchronization service for the HOD Portal."""

from collections import OrderedDict

from sqlalchemy import or_

from backend.models import HOD, Department, Mentor, db


def sync_department_mentors(hod: HOD):
    """Ensure Department record and Mentor -> Department -> HOD associations are synchronized."""
    dept = Department.get_or_create(hod.department, hod_id=hod.hod_id)
    changed = False
    if dept and hod.department_id != dept.id:
        hod.department_id = dept.id
        changed = True
    if dept and dept.hod_id != hod.hod_id:
        dept.hod_id = hod.hod_id
        changed = True

    # Link all mentors registered in this HOD's department
    dept_mentors = Mentor.query.filter_by(department=hod.department).all()
    for m in dept_mentors:
        if dept and m.department_id != dept.id:
            m.department_id = dept.id
            changed = True
        if m.hod_id != hod.hod_id:
            m.hod_id = hod.hod_id
            changed = True

    # Clear stale hod_id if a mentor changed away from this department
    stale_mentors = Mentor.query.filter(
        Mentor.hod_id == hod.hod_id,
        Mentor.department != hod.department,
    ).all()
    for stale in stale_mentors:
        other_dept = Department.get_or_create(stale.department)
        other_hod = HOD.query.filter_by(department=stale.department, status="active").first()
        stale.department_id = other_dept.id if other_dept else None
        stale.hod_id = other_hod.hod_id if other_hod else (other_dept.hod_id if other_dept else None)
        changed = True

    if changed:
        db.session.commit()
    return dept


def get_department_mentors(hod: HOD, search_query: str = "", status_filter: str = ""):
    """Return deduplicated mentors belonging strictly to the authenticated HOD's department."""
    dept = sync_department_mentors(hod)

    all_dept_mentors = (
        Mentor.query.filter_by(department=hod.department)
        .order_by(Mentor.mentor_name.asc(), Mentor.mentor_id.asc())
        .all()
    )

    dedup_all = OrderedDict()
    for m in all_dept_mentors:
        if m.mentor_id not in dedup_all:
            dedup_all[m.mentor_id] = m
    all_unique = list(dedup_all.values())

    total_count = len(all_unique)
    active_count = sum(1 for m in all_unique if m.status == "active")
    inactive_count = sum(1 for m in all_unique if m.status != "active")

    filtered_query = Mentor.query.filter_by(department=hod.department)
    cleaned_status = (status_filter or "").strip().lower()
    if cleaned_status in {"active", "inactive"}:
        filtered_query = filtered_query.filter(Mentor.status == cleaned_status)

    cleaned_search = (search_query or "").strip()
    if cleaned_search:
        like_term = f"%{cleaned_search}%"
        filtered_query = filtered_query.filter(
            or_(
                Mentor.mentor_name.ilike(like_term),
                Mentor.mentor_id.ilike(like_term),
            )
        )

    matched = filtered_query.order_by(Mentor.mentor_name.asc(), Mentor.mentor_id.asc()).all()
    dedup_matched = OrderedDict()
    for m in matched:
        if m.mentor_id not in dedup_matched:
            dedup_matched[m.mentor_id] = m

    return {
        "department": dept,
        "mentors": list(dedup_matched.values()),
        "total_count": total_count,
        "active_count": active_count,
        "inactive_count": inactive_count,
    }

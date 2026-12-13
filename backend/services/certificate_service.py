"""Step 2 Event & Achievement Certificate validation and private storage service."""

import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from flask import current_app

from backend.models import ApplicationStatusHistory, EventCertificate, LeaveApplication, db
from backend.services.document_service import resolve_private_upload_path, validate_uploaded_file
from backend.services.notification_service import create_notification

CERTIFICATE_CATEGORIES = [
    "Participation Certificate",
    "Winner Certificate",
    "Runner-up Certificate",
    "Achievement Certificate",
    "Workshop Completion Certificate",
    "Internship Certificate",
    "Other Certificates",
]


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def validate_and_save_event_certificates(application: LeaveApplication, student, form_data: dict, files: list):
    """Validate Step 2 unlock condition (Mentor + HOD approval), metadata, and files, then persist."""
    if application.student_id != student.id:
        return [], ["Forbidden: you cannot upload certificates for another student's application."], 403

    if not application.is_step2_unlocked:
        return (
            [],
            [
                "Step 2 is locked. Both Mentor approval and Department HOD approval are required "
                "before uploading event certificates."
            ],
            403,
        )

    event_name = (form_data.get("event_name") or "").strip()
    event_date_raw = (form_data.get("event_date") or "").strip()
    certificate_category = (form_data.get("certificate_category") or "").strip()
    description = (form_data.get("description") or "").strip() or None

    errors = []
    if len(event_name) < 2 or len(event_name) > 180:
        errors.append("Please enter a valid Event Name (2-180 characters).")

    try:
        event_date = date.fromisoformat(event_date_raw)
    except ValueError:
        event_date = None
        errors.append("Please enter a valid Event Date.")

    if certificate_category not in CERTIFICATE_CATEGORIES:
        errors.append("Please select a valid Certificate Category.")

    valid_files = [f for f in (files or []) if f and f.filename and f.filename.strip()]
    if not valid_files:
        errors.append("Please attach at least one certificate file (PDF, JPG, or PNG).")

    prepared = []
    for file_storage in valid_files:
        meta, file_err = validate_uploaded_file(
            file_storage,
            current_app.config["ALLOWED_DOCUMENT_EXTENSIONS"],
        )
        if file_err:
            errors.append(file_err)
        else:
            prepared.append((file_storage, meta))

    if errors:
        return [], errors, 400

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    target_dir = (
        Path(current_app.config["CERTIFICATE_UPLOAD_DIR"]).resolve()
        / f"student_{student.id}"
        / application.application_code
    )
    target_dir.mkdir(parents=True, exist_ok=True)

    now = utcnow()
    saved_certs = []
    for file_storage, meta in prepared:
        stored_name = f"cert_{uuid.uuid4().hex}_{meta['safe_name']}"
        dest_path = (target_dir / stored_name).resolve()
        if upload_root not in dest_path.parents:
            raise ValueError("Invalid certificate storage path resolved.")

        file_storage.save(str(dest_path))
        rel_path = dest_path.relative_to(upload_root).as_posix()

        cert = EventCertificate(
            application_id=application.id,
            student_id=student.id,
            event_name=event_name,
            event_date=event_date,
            certificate_category=certificate_category,
            description=description,
            original_filename=meta["original_filename"],
            stored_filename=stored_name,
            storage_rel_path=rel_path,
            mime_type=meta["mime_type"],
            file_size=meta["file_size"],
            uploaded_at=now,
        )
        db.session.add(cert)
        saved_certs.append(cert)

    db.session.add(
        ApplicationStatusHistory(
            application_id=application.id,
            stage="Step 2 Certificate Uploaded",
            remarks=(
                f"Uploaded {len(saved_certs)} certificate(s) for '{event_name}' "
                f"({certificate_category})."
            ),
            changed_by=student.full_name,
            created_at=now,
        )
    )
    create_notification(
        student=student,
        application=application,
        title=f"Step 2 Certificate Submitted ({application.application_code})",
        message=(
            f"{len(saved_certs)} certificate(s) uploaded for '{event_name}' "
            f"under {certificate_category}."
        ),
        notification_type="info",
        send_email=False,
    )
    return saved_certs, [], 201


def delete_stored_certificate(certificate: EventCertificate):
    """Remove a stored Step 2 certificate file and DB row."""
    resolved = resolve_private_upload_path(certificate.storage_rel_path)
    if resolved:
        try:
            resolved.unlink()
        except OSError:
            pass
    db.session.delete(certificate)

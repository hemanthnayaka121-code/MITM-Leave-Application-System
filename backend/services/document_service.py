"""Secure document and profile picture upload/retrieval service."""

import os
import uuid
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

from backend.models import LeaveDocument, db

DOCUMENT_CATEGORIES = [
    "Medical Certificate",
    "Prescription",
    "Hospital Bill",
    "Hackathon Invitation",
    "Workshop Certificate",
    "Event Participation Proof",
    "Other Document",
]

MIME_MAP = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}

MAGIC_SIGNATURES = {
    "pdf": [b"%PDF-"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
}


def _get_extension(filename: str) -> str:
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].lower().strip()


def _validate_magic_bytes(stream, ext: str) -> bool:
    pos = stream.tell()
    header = stream.read(16)
    stream.seek(pos)
    signatures = MAGIC_SIGNATURES.get(ext, [])
    return any(header.startswith(sig) for sig in signatures)


def validate_uploaded_file(file_storage, allowed_extensions=None):
    """Validate filename, extension, file size, and magic bytes."""
    if not file_storage or not file_storage.filename:
        return None, "Empty file provided."

    allowed = allowed_extensions or current_app.config["ALLOWED_DOCUMENT_EXTENSIONS"]
    original_name = os.path.basename(file_storage.filename)
    safe_name = secure_filename(original_name)
    ext = _get_extension(original_name)

    if not safe_name or ext not in allowed:
        allowed_str = ", ".join(sorted(e.upper() for e in allowed))
        return None, f"Unsupported file type for '{original_name}'. Allowed: {allowed_str}."

    # Determine actual size safely
    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    file_size = stream.tell()
    stream.seek(0)

    if file_size <= 0:
        return None, f"File '{original_name}' is empty."

    max_size = current_app.config["MAX_SINGLE_FILE_SIZE"]
    if file_size > max_size:
        max_mb = max_size / (1024 * 1024)
        return None, f"File '{original_name}' exceeds the {max_mb:.0f} MB per-file limit."

    if not _validate_magic_bytes(stream, ext):
        return None, f"File '{original_name}' failed content signature validation for .{ext}."

    return {
        "original_filename": original_name[:250],
        "safe_name": safe_name,
        "ext": ext,
        "mime_type": MIME_MAP[ext],
        "file_size": file_size,
    }, None


def save_leave_documents(files, categories, application, student):
    """Validate and store multiple supporting documents privately for a leave application."""
    valid_files = [f for f in files if f and f.filename and f.filename.strip()]
    if not valid_files:
        return [], []

    errors = []
    prepared = []

    for idx, file_storage in enumerate(valid_files):
        meta, err = validate_uploaded_file(
            file_storage,
            current_app.config["ALLOWED_DOCUMENT_EXTENSIONS"],
        )
        if err:
            errors.append(err)
            continue

        category = (
            categories[idx].strip()
            if idx < len(categories) and categories[idx].strip() in DOCUMENT_CATEGORIES
            else "Other Document"
        )
        prepared.append((file_storage, meta, category))

    if errors:
        return [], errors

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    target_dir = Path(current_app.config["DOCUMENT_UPLOAD_DIR"]).resolve() / f"student_{student.id}" / application.application_code
    target_dir.mkdir(parents=True, exist_ok=True)

    saved_docs = []
    for file_storage, meta, category in prepared:
        stored_name = f"{uuid.uuid4().hex}_{meta['safe_name']}"
        dest_path = (target_dir / stored_name).resolve()
        # Containment check
        if upload_root not in dest_path.parents:
            raise ValueError("Invalid storage path resolved.")

        file_storage.save(str(dest_path))
        rel_path = dest_path.relative_to(upload_root).as_posix()

        doc = LeaveDocument(
            application_id=application.id,
            student_id=student.id,
            document_category=category,
            original_filename=meta["original_filename"],
            stored_filename=stored_name,
            storage_rel_path=rel_path,
            mime_type=meta["mime_type"],
            file_size=meta["file_size"],
        )
        db.session.add(doc)
        saved_docs.append(doc)

    return saved_docs, []


def save_profile_picture(file_storage, student):
    """Validate and store a student's profile picture privately."""
    meta, err = validate_uploaded_file(
        file_storage,
        current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
    )
    if err:
        return None, err

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    profile_dir = Path(current_app.config["PROFILE_UPLOAD_DIR"]).resolve() / f"student_{student.id}"
    profile_dir.mkdir(parents=True, exist_ok=True)

    # Remove old profile picture if present
    if student.profile_picture:
        old_path = (upload_root / student.profile_picture).resolve()
        if upload_root in old_path.parents and old_path.is_file():
            try:
                old_path.unlink()
            except OSError:
                pass

    stored_name = f"avatar_{uuid.uuid4().hex}.{meta['ext']}"
    dest_path = (profile_dir / stored_name).resolve()
    if upload_root not in dest_path.parents:
        return None, "Invalid storage destination."

    file_storage.save(str(dest_path))
    rel_path = dest_path.relative_to(upload_root).as_posix()
    student.profile_picture = rel_path
    return rel_path, None


def resolve_private_upload_path(storage_rel_path: str):
    """Safely resolve a stored relative path inside UPLOAD_ROOT."""
    if not storage_rel_path:
        return None
    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    resolved = (upload_root / storage_rel_path).resolve()
    if upload_root not in resolved.parents or not resolved.is_file():
        return None
    return resolved


def delete_stored_document(document: LeaveDocument):
    """Delete a stored document file and database row."""
    resolved = resolve_private_upload_path(document.storage_rel_path)
    if resolved:
        try:
            resolved.unlink()
        except OSError:
            pass
    db.session.delete(document)

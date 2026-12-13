"""One-time Mentor signature (PDF/PNG/JPG) validation, protected storage, and rendering service."""

import os
import uuid
from io import BytesIO
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

SIGNATURE_MAGIC = {
    "pdf": [b"%PDF-"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
}


def validate_signature_file(file_storage):
    """Validate mandatory one-time signature upload (PDF, PNG, JPG/JPEG) by extension, size, and magic bytes."""
    if not file_storage or not file_storage.filename or not file_storage.filename.strip():
        return None, None, "Digital signature upload (PDF, PNG, or JPG) is required during Mentor registration."

    original_name = os.path.basename(file_storage.filename)
    ext = original_name.rsplit(".", 1)[1].lower().strip() if "." in original_name else ""
    allowed = current_app.config.get("ALLOWED_SIGNATURE_EXTENSIONS", {"pdf", "png", "jpg", "jpeg"})
    if ext not in allowed:
        return None, None, "Signature file must be in PDF, PNG, or JPG format."

    stream = file_storage.stream
    pos = stream.tell()
    raw_bytes = stream.read()
    stream.seek(pos)

    if not raw_bytes:
        return None, None, "Uploaded signature file is empty."

    max_size = current_app.config.get("MAX_SINGLE_FILE_SIZE", 5 * 1024 * 1024)
    if len(raw_bytes) > max_size:
        return None, None, "Signature file exceeds the 5 MB size limit."

    valid_sigs = SIGNATURE_MAGIC.get(ext, [])
    if not any(raw_bytes.startswith(sig) for sig in valid_sigs):
        return None, None, f"File '{original_name}' failed {ext.upper()} signature content validation."

    return raw_bytes, ext, None


def save_mentor_registration_signature(mentor_id: str, file_storage):
    """Persist mentor's one-time registration signature permanently in protected backend storage."""
    raw_bytes, ext, err = validate_signature_file(file_storage)
    if err:
        return None, err

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    target_dir = (
        Path(current_app.config["MENTOR_SIGNATURE_UPLOAD_DIR"]).resolve()
        / secure_filename(mentor_id)
    )
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"sig_{secure_filename(mentor_id)}_{uuid.uuid4().hex}.{ext}"
    dest_path = (target_dir / stored_name).resolve()
    if upload_root not in dest_path.parents:
        return None, "Invalid signature storage destination."

    dest_path.write_bytes(raw_bytes)
    rel_path = dest_path.relative_to(upload_root).as_posix()
    return rel_path, None


def resolve_signature_path(rel_path: str, peer_portal_folder: str = None):
    """Safely resolve a protected Mentor or HOD signature file without exposing public URLs."""
    if not rel_path:
        return None

    candidate_roots = [Path(current_app.config["UPLOAD_ROOT"]).resolve()]
    for key in ("SHARED_UPLOAD_ROOT", "MENTOR_UPLOAD_ROOT", "HOD_UPLOAD_ROOT"):
        if current_app.config.get(key):
            candidate_roots.append(Path(current_app.config[key]).resolve())

    workspace_root = Path(__file__).resolve().parents[3]
    for folder in ("mentor-portal", "hod-portal"):
        candidate_roots.append((workspace_root / folder / "backend" / "uploads").resolve())
    if peer_portal_folder:
        candidate_roots.insert(0, (workspace_root / peer_portal_folder / "backend" / "uploads").resolve())

    for root in candidate_roots:
        resolved = (root / rel_path).resolve()
        if root in resolved.parents and resolved.is_file():
            return resolved
    return None


def render_signature_image_bytes(sig_path: Path) -> BytesIO | None:
    """Return RGB PNG bytes ready for ReportLab embedding (handles transparent PNG/JPG and PDF)."""
    if not sig_path or not sig_path.is_file():
        return None
    ext = sig_path.suffix.lower().lstrip(".")
    if ext in {"png", "jpg", "jpeg"}:
        try:
            from PIL import Image as PILImage

            with PILImage.open(sig_path) as im:
                if im.mode in {"RGBA", "LA"} or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = PILImage.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb = bg
                else:
                    rgb = im.convert("RGB")
                out = BytesIO()
                rgb.save(out, format="PNG")
                out.seek(0)
                return out
        except Exception:
            return BytesIO(sig_path.read_bytes())
    if ext == "pdf":
        try:
            import pymupdf

            doc = pymupdf.open(str(sig_path))
            if doc.page_count < 1:
                doc.close()
                return None
            pix = doc[0].get_pixmap(dpi=160, alpha=False)
            png_bytes = pix.tobytes("png")
            doc.close()
            return BytesIO(png_bytes)
        except Exception:
            return None
    return None

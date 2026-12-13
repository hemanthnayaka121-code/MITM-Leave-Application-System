"""One-time HOD signature (PDF/PNG/JPG) validation, permanent storage, and rendering service."""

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
    """Validate that a mandatory signature file is a real, non-empty PDF, PNG, or JPG within size limits."""
    if not file_storage or not file_storage.filename or not file_storage.filename.strip():
        return None, None, "Digital signature upload (PDF, PNG, or JPG) is required during HOD registration."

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

    if not any(raw_bytes.startswith(sig) for sig in SIGNATURE_MAGIC.get(ext, [])):
        return None, None, f"File '{original_name}' failed {ext.upper()} signature validation."

    return raw_bytes, ext, None


def validate_signature_pdf(file_storage):
    """Backward-compatible wrapper returning (raw_bytes, err)."""
    raw_bytes, _ext, err = validate_signature_file(file_storage)
    return raw_bytes, err


def save_hod_registration_signature_pdf(hod_id: str, file_storage):
    """Persist the HOD's one-time registration signature permanently under protected UPLOAD_ROOT."""
    raw_bytes, ext, err = validate_signature_file(file_storage)
    if err:
        return None, err

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    target_dir = (
        Path(current_app.config["HOD_SIGNATURE_UPLOAD_DIR"]).resolve()
        / secure_filename(hod_id)
    )
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"sig_{secure_filename(hod_id)}_{uuid.uuid4().hex}.{ext}"
    dest_path = (target_dir / stored_name).resolve()
    if upload_root not in dest_path.parents:
        return None, "Invalid signature storage destination."

    dest_path.write_bytes(raw_bytes)
    rel_path = dest_path.relative_to(upload_root).as_posix()
    return rel_path, None


def resolve_hod_signature_path(rel_path: str):
    """Safely resolve a stored HOD signature inside UPLOAD_ROOT or shared workspace signature roots."""
    if not rel_path:
        return None
    candidate_roots = [Path(current_app.config["UPLOAD_ROOT"]).resolve()]
    for key in ("SHARED_UPLOAD_ROOT", "MENTOR_UPLOAD_ROOT", "HOD_UPLOAD_ROOT"):
        if current_app.config.get(key):
            candidate_roots.append(Path(current_app.config[key]).resolve())
    workspace_root = Path(__file__).resolve().parents[3]
    for folder in ("hod-portal", "mentor-portal"):
        candidate_roots.append((workspace_root / folder / "backend" / "uploads").resolve())

    for root in candidate_roots:
        resolved = (root / rel_path).resolve()
        if root in resolved.parents and resolved.is_file():
            return resolved
    return None


def render_signature_pdf_to_png_bytes(sig_path: Path) -> BytesIO | None:
    """Render PDF/PNG/JPG signature into RGB PNG bytes ready for ReportLab embedding or preview."""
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
    try:
        import pymupdf

        doc = pymupdf.open(str(sig_path))
        if doc.page_count < 1:
            doc.close()
            return None
        page = doc[0]
        pix = page.get_pixmap(dpi=160, alpha=False)
        png_bytes = pix.tobytes("png")
        doc.close()
        return BytesIO(png_bytes)
    except Exception:
        return None

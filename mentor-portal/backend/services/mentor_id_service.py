"""Atomic unique Mentor ID generator, QR code generator, and ReportLab ID Card PDF builder."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import qrcode
from flask import current_app
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.models import Mentor, MentorIdSequence, db

NAVY = colors.HexColor("#0F294A")
BLUE = colors.HexColor("#2563EB")
LIGHT_BG = colors.HexColor("#EFF6FF")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
BORDER = colors.HexColor("#CBD5E1")


def generate_next_mentor_id(prefix: str = None) -> str:
    """Atomically increment DB sequence and return a guaranteed-unique Mentor ID (e.g., MITM-M001)."""
    seq_prefix = (prefix or current_app.config.get("MENTOR_ID_PREFIX", "MITM-M")).strip().upper()

    # Lock sequence row in transaction (SELECT ... FOR UPDATE on MySQL; serialized on SQLite)
    seq = (
        db.session.query(MentorIdSequence)
        .filter(MentorIdSequence.prefix == seq_prefix)
        .with_for_update()
        .first()
    )
    if not seq:
        seq = MentorIdSequence(prefix=seq_prefix, last_number=0)
        db.session.add(seq)
        db.session.flush()

    while True:
        seq.last_number += 1
        candidate = f"{seq_prefix}{seq.last_number:03d}"
        if not db.session.get(Mentor, candidate):
            db.session.flush()
            return candidate


def generate_mentor_qr_png(mentor_id: str) -> BytesIO:
    """Generate a PNG QR code encoding the official Mentor ID."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(mentor_id)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0F294A", back_color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def generate_mentor_id_card_pdf(mentor: Mentor, photo_path: Path = None) -> BytesIO:
    """Render an official Mentor ID Card PDF containing name, department, ID, and Mentor ID QR code."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=22 * mm,
        bottomMargin=22 * mm,
        title=f"Mentor ID Card - {mentor.mentor_id}",
        author=current_app.config.get("COLLEGE_NAME", "Maharaja Institute of Technology Mysuru"),
    )

    styles = getSampleStyleSheet()
    college_style = ParagraphStyle(
        "CardCollege",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        textColor=colors.white,
        alignment=TA_CENTER,
    )
    subtitle_style = ParagraphStyle(
        "CardSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#DBEAFE"),
        alignment=TA_CENTER,
    )
    label_style = ParagraphStyle(
        "CardLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=MUTED,
        alignment=TA_LEFT,
    )
    value_style = ParagraphStyle(
        "CardValue",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=NAVY,
        alignment=TA_LEFT,
    )
    id_badge_style = ParagraphStyle(
        "MentorIdBadge",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=BLUE,
        alignment=TA_LEFT,
    )
    footer_style = ParagraphStyle(
        "CardFooter",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=SLATE,
        alignment=TA_CENTER,
    )

    college_name = current_app.config.get("COLLEGE_NAME", "Maharaja Institute of Technology Mysuru")

    header_table = Table(
        [
            [
                Paragraph(escape(college_name.upper()), college_style),
            ],
            [
                Paragraph("OFFICIAL FACULTY MENTOR IDENTITY CARD", subtitle_style),
            ],
        ],
        colWidths=[166 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), NAVY),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )

    qr_buf = generate_mentor_qr_png(mentor.mentor_id)
    qr_img = Image(qr_buf, width=36 * mm, height=36 * mm)

    if photo_path and photo_path.is_file():
        try:
            avatar_cell = Image(ImageReader(str(photo_path)), width=28 * mm, height=32 * mm)
        except Exception:
            avatar_cell = Paragraph(f"<b>{escape(mentor.initials)}</b>", id_badge_style)
    else:
        avatar_cell = Paragraph(
            f"<font size='18' color='#0F294A'><b>{escape(mentor.initials)}</b></font><br/>"
            f"<font size='7.5' color='#64748B'>FACULTY MENTOR</font>",
            ParagraphStyle("InitBox", parent=styles["Normal"], alignment=TA_CENTER, leading=14),
        )

    info_rows = [
        [Paragraph("OFFICIAL MENTOR ID", label_style)],
        [Paragraph(escape(mentor.mentor_id), id_badge_style)],
        [Paragraph("MENTOR NAME", label_style)],
        [Paragraph(escape(mentor.mentor_name), value_style)],
        [Paragraph("DEPARTMENT", label_style)],
        [Paragraph(escape(mentor.department), value_style)],
        [Paragraph("DESIGNATION / EMPLOYEE ID", label_style)],
        [
            Paragraph(
                f"{escape(mentor.designation or 'Faculty Mentor')} &bull; "
                f"{escape(mentor.employee_id or 'N/A')}",
                value_style,
            )
        ],
    ]
    info_table = Table(info_rows, colWidths=[82 * mm])
    info_table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )

    qr_panel = Table(
        [
            [qr_img],
            [Paragraph(f"<b>{escape(mentor.mentor_id)}</b>", footer_style)],
            [Paragraph("Scan for Mentor ID", ParagraphStyle("QrSub", parent=footer_style, fontSize=7.5, textColor=MUTED))],
        ],
        colWidths=[42 * mm],
    )
    qr_panel.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    body_table = Table(
        [[avatar_cell, info_table, qr_panel]],
        colWidths=[34 * mm, 88 * mm, 44 * mm],
    )
    body_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, 0), "CENTER"),
                ("BOX", (0, 0), (-1, -1), 1.0, NAVY),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("TOPPADDING", (0, 0), (-1, -1), 12),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )

    story = [
        header_table,
        body_table,
        Spacer(1, 10),
        HRFlowable(width="100%", thickness=0.6, color=BORDER, spaceAfter=6),
        Paragraph(
            f"Issued via {escape(current_app.config.get('PORTAL_NAME', 'Mentor Management Portal'))}. "
            f"Students use Mentor ID <b>{escape(mentor.mentor_id)}</b> when registering in the Student Leave Portal.",
            footer_style,
        ),
    ]
    doc.build(story)
    buffer.seek(0)
    return buffer

"""Initialize and safely extend the shared MySQL database for the Attendance Coordinator Portal."""

import sys
from pathlib import Path

import pymysql

COORDINATOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = COORDINATOR_PORTAL_DIR.parent
if str(COORDINATOR_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(COORDINATOR_PORTAL_DIR))

from config.settings import Config


def _column_exists(cursor, table_name: str, column_name: str) -> bool:
    cursor.execute(
        """
        SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND COLUMN_NAME = %s
        """,
        (Config.DB_NAME, table_name, column_name),
    )
    return cursor.fetchone()[0] > 0


def _index_exists(cursor, table_name: str, index_name: str) -> bool:
    cursor.execute(
        """
        SELECT COUNT(*) FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s
        """,
        (Config.DB_NAME, table_name, index_name),
    )
    return cursor.fetchone()[0] > 0


def _execute_sql_file(cursor, path: Path):
    sql_script = path.read_text(encoding="utf-8")
    statements = [stmt.strip() for stmt in sql_script.split(";") if stmt.strip()]
    for stmt in statements:
        lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
        cleaned = "\n".join(lines).strip()
        if cleaned:
            cursor.execute(cleaned)


def _upgrade_shared_tables_for_coordinator(cursor):
    """Safely add coordinator_id mapping column on departments without touching other portal data."""
    cursor.execute(f"USE `{Config.DB_NAME}`")

    if not _column_exists(cursor, "departments", "coordinator_id"):
        cursor.execute(
            "ALTER TABLE `departments` ADD COLUMN `coordinator_id` VARCHAR(40) NULL AFTER `hod_id`"
        )
    if not _index_exists(cursor, "departments", "uq_departments_coordinator_id"):
        cursor.execute(
            "ALTER TABLE `departments` ADD UNIQUE KEY `uq_departments_coordinator_id` (`coordinator_id`)"
        )

    coord_col_defs = [
        ("signature_path", "ALTER TABLE `attendance_coordinators` ADD COLUMN `signature_path` VARCHAR(255) NULL AFTER `password_hash`"),
        ("signature_updated_at", "ALTER TABLE `attendance_coordinators` ADD COLUMN `signature_updated_at` DATETIME NULL AFTER `signature_path`"),
    ]
    for col_name, ddl in coord_col_defs:
        if not _column_exists(cursor, "attendance_coordinators", col_name):
            cursor.execute(ddl)

    app_col_defs = [
        ("coordinator_id", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_id` VARCHAR(40) NULL AFTER `hod_id`"),
        ("coordinator_status", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_status` ENUM('Pending', 'Verified', 'Rejected') NULL AFTER `hod_status`"),
        ("coordinator_remarks", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_remarks` TEXT NULL AFTER `hod_remarks`"),
        ("coordinator_reviewed_at", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_reviewed_at` DATETIME NULL AFTER `hod_reviewed_at`"),
        ("coordinator_signature_path", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_signature_path` VARCHAR(255) NULL AFTER `final_signed_pdf_path`"),
        ("coordinator_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_signed_pdf_path` VARCHAR(255) NULL AFTER `coordinator_signature_path`"),
    ]
    for col_name, ddl in app_col_defs:
        if not _column_exists(cursor, "leave_applications", col_name):
            cursor.execute(ddl)

    cert_col_defs = [
        ("verification_status", "ALTER TABLE `event_certificates` ADD COLUMN `verification_status` ENUM('Pending', 'Verified', 'Rejected') NOT NULL DEFAULT 'Pending' AFTER `file_size`"),
        ("verified_by_coordinator_id", "ALTER TABLE `event_certificates` ADD COLUMN `verified_by_coordinator_id` VARCHAR(40) NULL AFTER `verification_status`"),
        ("verification_remarks", "ALTER TABLE `event_certificates` ADD COLUMN `verification_remarks` TEXT NULL AFTER `verified_by_coordinator_id`"),
        ("verified_at", "ALTER TABLE `event_certificates` ADD COLUMN `verified_at` DATETIME NULL AFTER `verification_remarks`"),
    ]
    for col_name, ddl in cert_col_defs:
        if not _column_exists(cursor, "event_certificates", col_name):
            cursor.execute(ddl)

    # Seed standard departments if not already seeded
    std_depts = [
        ("CSE", "Computer Science & Engineering"),
        ("ISE", "Information Science & Engineering"),
        ("AIML", "Artificial Intelligence & Machine Learning"),
        ("ECE", "Electronics & Communication Engineering"),
        ("CE", "Computer & Engineering"),
        ("EEE", "Electrical & Electronics Engineering"),
        ("ME", "Mechanical Engineering"),
        ("CV", "Civil Engineering"),
        ("RA", "Robotics & Automation"),
    ]
    for code, name in std_depts:
        cursor.execute(
            """
            INSERT IGNORE INTO `departments` (`department_code`, `department_name`)
            VALUES (%s, %s)
            """,
            (code, name),
        )


def initialize_coordinator_database():
    """Apply Attendance Coordinator schema additions to the shared MySQL database."""
    base_schema = WORKSPACE_ROOT / "database" / "schema.sql"
    coord_schema = Path(__file__).resolve().parent / "schema_coordinator_extension.sql"

    connection = pymysql.connect(
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with connection.cursor() as cursor:
            if base_schema.is_file():
                _execute_sql_file(cursor, base_schema)
            _execute_sql_file(cursor, coord_schema)
            _upgrade_shared_tables_for_coordinator(cursor)
    finally:
        connection.close()

    print(f"Shared database '{Config.DB_NAME}' upgraded for Attendance Coordinator Portal successfully.")


if __name__ == "__main__":
    initialize_coordinator_database()

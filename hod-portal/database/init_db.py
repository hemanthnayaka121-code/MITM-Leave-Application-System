"""Initialize and safely extend the shared MySQL database for the HOD Leave Approval Portal."""

import sys
from pathlib import Path

import pymysql

HOD_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = HOD_PORTAL_DIR.parent
if str(HOD_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(HOD_PORTAL_DIR))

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


def _upgrade_leave_applications_for_hod(cursor):
    """Safely add nullable HOD approval columns to leave_applications (backward-compatible)."""
    cursor.execute(f"USE `{Config.DB_NAME}`")

    hod_col_defs = [
        ("department_id", "ALTER TABLE `hods` ADD COLUMN `department_id` INT NULL AFTER `department`"),
        ("signature_path", "ALTER TABLE `hods` ADD COLUMN `signature_path` VARCHAR(255) NULL AFTER `password_hash`"),
        ("signature_updated_at", "ALTER TABLE `hods` ADD COLUMN `signature_updated_at` DATETIME NULL AFTER `signature_path`"),
    ]
    for col_name, ddl in hod_col_defs:
        if not _column_exists(cursor, "hods", col_name):
            cursor.execute(ddl)

    mentor_col_defs = [
        ("department_id", "ALTER TABLE `mentors` ADD COLUMN `department_id` INT NULL AFTER `department`"),
        ("hod_id", "ALTER TABLE `mentors` ADD COLUMN `hod_id` VARCHAR(40) NULL AFTER `department_id`"),
    ]
    for col_name, ddl in mentor_col_defs:
        if not _column_exists(cursor, "mentors", col_name):
            cursor.execute(ddl)

    col_defs = [
        ("hod_id", "ALTER TABLE `leave_applications` ADD COLUMN `hod_id` VARCHAR(40) NULL AFTER `mentor_id`"),
        ("department_id", "ALTER TABLE `leave_applications` ADD COLUMN `department_id` INT NULL AFTER `hod_id`"),
        (
            "hod_status",
            "ALTER TABLE `leave_applications` ADD COLUMN `hod_status` ENUM('Pending', 'Approved', 'Rejected') NULL AFTER `status`",
        ),
        ("forwarded_to_hod_at", "ALTER TABLE `leave_applications` ADD COLUMN `forwarded_to_hod_at` DATETIME NULL AFTER `hod_status`"),
        ("forwarded_by_mentor_id", "ALTER TABLE `leave_applications` ADD COLUMN `forwarded_by_mentor_id` VARCHAR(32) NULL AFTER `forwarded_to_hod_at`"),
        ("hod_remarks", "ALTER TABLE `leave_applications` ADD COLUMN `hod_remarks` TEXT NULL AFTER `mentor_remarks`"),
        ("hod_reviewed_at", "ALTER TABLE `leave_applications` ADD COLUMN `hod_reviewed_at` DATETIME NULL AFTER `reviewed_at`"),
        ("mentor_signature_path", "ALTER TABLE `leave_applications` ADD COLUMN `mentor_signature_path` VARCHAR(255) NULL AFTER `hod_reviewed_at`"),
        ("hod_signature_path", "ALTER TABLE `leave_applications` ADD COLUMN `hod_signature_path` VARCHAR(255) NULL AFTER `mentor_signature_path`"),
        ("mentor_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `mentor_signed_pdf_path` VARCHAR(255) NULL AFTER `hod_signature_path`"),
        ("final_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `final_signed_pdf_path` VARCHAR(255) NULL AFTER `mentor_signed_pdf_path`"),
    ]
    for col_name, ddl in col_defs:
        if not _column_exists(cursor, "leave_applications", col_name):
            cursor.execute(ddl)

    if not _index_exists(cursor, "leave_applications", "idx_leave_hod_status"):
        cursor.execute("ALTER TABLE `leave_applications` ADD KEY `idx_leave_hod_status` (`hod_id`, `hod_status`)")
    if not _index_exists(cursor, "leave_applications", "idx_leave_forwarded"):
        cursor.execute("ALTER TABLE `leave_applications` ADD KEY `idx_leave_forwarded` (`forwarded_to_hod_at`)")

    # Seed standard departments and backfill department_id + hod_id associations idempotently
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

    cursor.execute(
        """
        UPDATE `departments` d
        JOIN `hods` h ON h.department = d.department_name
        SET d.hod_id = h.hod_id, h.department_id = d.id
        """
    )
    cursor.execute(
        """
        UPDATE `mentors` m
        JOIN `departments` d ON d.department_name = m.department
        SET m.department_id = d.id,
            m.hod_id = d.hod_id
        """
    )
    cursor.execute(
        """
        UPDATE `leave_applications` la
        JOIN `students` s ON s.id = la.student_id
        JOIN `departments` d ON d.department_name = s.department
        SET la.department_id = d.id
        WHERE la.department_id IS NULL
        """
    )
    cursor.execute(
        """
        UPDATE `leave_applications`
        SET `forwarded_to_hod_at` = COALESCE(`forwarded_to_hod_at`, `reviewed_at`, `status_updated_at`),
            `forwarded_by_mentor_id` = COALESCE(`forwarded_by_mentor_id`, `mentor_id`)
        WHERE `hod_status` IS NOT NULL AND `forwarded_to_hod_at` IS NULL
        """
    )


def initialize_hod_database():
    """Create hods table and backward-compatible HOD approval columns on shared DB."""
    base_schema = WORKSPACE_ROOT / "database" / "schema.sql"
    hod_schema = Path(__file__).resolve().parent / "schema_hod_extension.sql"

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
            _execute_sql_file(cursor, hod_schema)
            _upgrade_leave_applications_for_hod(cursor)
    finally:
        connection.close()

    print(f"Shared database '{Config.DB_NAME}' upgraded for HOD Portal successfully.")


if __name__ == "__main__":
    initialize_hod_database()

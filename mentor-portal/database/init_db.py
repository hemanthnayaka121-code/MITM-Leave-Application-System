"""Initialize and safely extend the shared MySQL database for the Mentor Portal."""

import sys
from pathlib import Path

import pymysql

MENTOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = MENTOR_PORTAL_DIR.parent
if str(MENTOR_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(MENTOR_PORTAL_DIR))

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


def _upgrade_shared_tables(cursor):
    """Safely extend shared mentors and application_status_history tables without breaking Student Portal."""
    cursor.execute(f"USE `{Config.DB_NAME}`")

    mentor_col_defs = [
        ("employee_id", "ALTER TABLE `mentors` ADD COLUMN `employee_id` VARCHAR(40) NULL AFTER `mentor_id`"),
        ("department_id", "ALTER TABLE `mentors` ADD COLUMN `department_id` INT NULL AFTER `department`"),
        ("hod_id", "ALTER TABLE `mentors` ADD COLUMN `hod_id` VARCHAR(40) NULL AFTER `department_id`"),
        ("designation", "ALTER TABLE `mentors` ADD COLUMN `designation` VARCHAR(100) NOT NULL DEFAULT 'Assistant Professor' AFTER `department`"),
        ("mobile_number", "ALTER TABLE `mentors` ADD COLUMN `mobile_number` VARCHAR(20) NULL AFTER `email`"),
        ("profile_photo", "ALTER TABLE `mentors` ADD COLUMN `profile_photo` VARCHAR(255) NULL AFTER `password_hash`"),
        ("signature_path", "ALTER TABLE `mentors` ADD COLUMN `signature_path` VARCHAR(255) NULL AFTER `profile_photo`"),
        ("signature_updated_at", "ALTER TABLE `mentors` ADD COLUMN `signature_updated_at` DATETIME NULL AFTER `signature_path`"),
        ("email_verified", "ALTER TABLE `mentors` ADD COLUMN `email_verified` TINYINT(1) NOT NULL DEFAULT 1 AFTER `signature_updated_at`"),
        ("notify_email", "ALTER TABLE `mentors` ADD COLUMN `notify_email` TINYINT(1) NOT NULL DEFAULT 1 AFTER `status`"),
        ("notify_in_app", "ALTER TABLE `mentors` ADD COLUMN `notify_in_app` TINYINT(1) NOT NULL DEFAULT 1 AFTER `notify_email`"),
    ]
    for col_name, ddl in mentor_col_defs:
        if not _column_exists(cursor, "mentors", col_name):
            cursor.execute(ddl)

    app_col_defs = [
        ("department_id", "ALTER TABLE `leave_applications` ADD COLUMN `department_id` INT NULL AFTER `hod_id`"),
        ("forwarded_to_hod_at", "ALTER TABLE `leave_applications` ADD COLUMN `forwarded_to_hod_at` DATETIME NULL AFTER `hod_status`"),
        ("forwarded_by_mentor_id", "ALTER TABLE `leave_applications` ADD COLUMN `forwarded_by_mentor_id` VARCHAR(32) NULL AFTER `forwarded_to_hod_at`"),
        ("mentor_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `mentor_signed_pdf_path` VARCHAR(255) NULL AFTER `hod_signature_path`"),
        ("final_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `final_signed_pdf_path` VARCHAR(255) NULL AFTER `mentor_signed_pdf_path`"),
    ]
    for col_name, ddl in app_col_defs:
        if not _column_exists(cursor, "leave_applications", col_name):
            cursor.execute(ddl)

    cursor.execute("SELECT `mentor_id` FROM `mentors` WHERE `employee_id` IS NULL OR `employee_id` = ''")
    rows = cursor.fetchall()
    for (mid,) in rows:
        cursor.execute(
            "UPDATE `mentors` SET `employee_id` = %s WHERE `mentor_id` = %s",
            (f"EMP-{mid}", mid),
        )

    if not _index_exists(cursor, "mentors", "uq_mentors_employee_id"):
        cursor.execute("ALTER TABLE `mentors` ADD UNIQUE KEY `uq_mentors_employee_id` (`employee_id`)")

    history_col_defs = [
        ("mentor_id", "ALTER TABLE `application_status_history` ADD COLUMN `mentor_id` VARCHAR(32) NULL AFTER `application_id`"),
        ("previous_status", "ALTER TABLE `application_status_history` ADD COLUMN `previous_status` VARCHAR(40) NULL AFTER `stage`"),
        ("new_status", "ALTER TABLE `application_status_history` ADD COLUMN `new_status` VARCHAR(40) NULL AFTER `previous_status`"),
    ]
    for col_name, ddl in history_col_defs:
        if not _column_exists(cursor, "application_status_history", col_name):
            cursor.execute(ddl)


def _seed_sequence(cursor):
    """Seed Mentor ID sequence counter if not present."""
    cursor.execute(f"USE `{Config.DB_NAME}`")
    prefix = Config.MENTOR_ID_PREFIX
    cursor.execute("SELECT `last_number` FROM `mentor_id_sequences` WHERE `prefix` = %s", (prefix,))
    if not cursor.fetchone():
        cursor.execute(
            "INSERT INTO `mentor_id_sequences` (`prefix`, `last_number`) VALUES (%s, 0)",
            (prefix,),
        )


def _execute_sql_file(cursor, path: Path):
    sql_script = path.read_text(encoding="utf-8")
    statements = [stmt.strip() for stmt in sql_script.split(";") if stmt.strip()]
    for stmt in statements:
        lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
        cleaned = "\n".join(lines).strip()
        if cleaned:
            cursor.execute(cleaned)


def initialize_mentor_database():
    """Apply Mentor Portal schema extensions to the shared MySQL database."""
    base_schema = WORKSPACE_ROOT / "database" / "schema.sql"
    ext_schema = Path(__file__).resolve().parent / "schema_mentor_extension.sql"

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
            _upgrade_shared_tables(cursor)
            _execute_sql_file(cursor, ext_schema)
            _seed_sequence(cursor)
    finally:
        connection.close()

    print(
        f"Shared database '{Config.DB_NAME}' upgraded for Mentor Portal successfully. "
        f"Sequence prefix: '{Config.MENTOR_ID_PREFIX}'."
    )


if __name__ == "__main__":
    initialize_mentor_database()

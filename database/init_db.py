"""Initialize and migrate the MySQL database schema, then seed default mentors."""

import sys
from pathlib import Path

import pymysql

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.settings import Config
from database.seed_mentors import seed_mentors


def _column_exists(cursor, table_name: str, column_name: str) -> bool:
    cursor.execute(
        """
        SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND COLUMN_NAME = %s
        """,
        (Config.DB_NAME, table_name, column_name),
    )
    return cursor.fetchone()[0] > 0


def _fk_exists(cursor, table_name: str, constraint_name: str) -> bool:
    cursor.execute(
        """
        SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s
        """,
        (Config.DB_NAME, table_name, constraint_name),
    )
    return cursor.fetchone()[0] > 0


def _migrate_existing_tables(cursor):
    """Safely upgrade pre-existing tables to include Mentor ID routing columns & FKs."""
    cursor.execute(f"USE `{Config.DB_NAME}`")

    # Ensure default mentor exists if migrating pre-existing student rows
    cursor.execute("SELECT COUNT(*) FROM `mentors` WHERE `mentor_id` = 'MNT101'")
    if cursor.fetchone()[0] == 0:
        from werkzeug.security import generate_password_hash

        cursor.execute(
            """
            INSERT INTO `mentors` (`mentor_id`, `mentor_name`, `email`, `department`, `password_hash`, `status`)
            VALUES (%s, %s, %s, %s, %s, 'active')
            """,
            (
                "MNT101",
                "Dr. Rajeshwari Kulkarni",
                "rajeshwari.kulkarni@college.edu",
                "Computer Science & Engineering",
                generate_password_hash("MentorPass101!"),
            ),
        )

    # Upgrade students.mentor_id if missing
    if not _column_exists(cursor, "students", "mentor_id"):
        cursor.execute(
            "ALTER TABLE `students` ADD COLUMN `mentor_id` VARCHAR(32) NOT NULL DEFAULT 'MNT101' AFTER `mobile_number`"
        )
        cursor.execute("ALTER TABLE `students` ALTER COLUMN `mentor_id` DROP DEFAULT")
    if not _fk_exists(cursor, "students", "fk_students_mentor"):
        cursor.execute("UPDATE `students` SET `mentor_id` = 'MNT101' WHERE `mentor_id` = '' OR `mentor_id` IS NULL")
        cursor.execute(
            """
            ALTER TABLE `students`
            ADD KEY `idx_students_mentor_id` (`mentor_id`),
            ADD CONSTRAINT `fk_students_mentor`
              FOREIGN KEY (`mentor_id`) REFERENCES `mentors` (`mentor_id`)
              ON DELETE RESTRICT ON UPDATE CASCADE
            """
        )

    # Upgrade leave_applications.mentor_id, reviewed_at, and status enum
    if not _column_exists(cursor, "leave_applications", "mentor_id"):
        cursor.execute(
            "ALTER TABLE `leave_applications` ADD COLUMN `mentor_id` VARCHAR(32) NOT NULL DEFAULT 'MNT101' AFTER `student_id`"
        )
        cursor.execute("ALTER TABLE `leave_applications` ALTER COLUMN `mentor_id` DROP DEFAULT")
    if not _column_exists(cursor, "leave_applications", "reviewed_at"):
        cursor.execute(
            "ALTER TABLE `leave_applications` ADD COLUMN `reviewed_at` DATETIME NULL AFTER `submitted_at`"
        )
    for col_name, ddl in [
        ("signature_path", "ALTER TABLE `mentors` ADD COLUMN `signature_path` VARCHAR(255) NULL AFTER `password_hash`"),
        ("signature_updated_at", "ALTER TABLE `mentors` ADD COLUMN `signature_updated_at` DATETIME NULL AFTER `signature_path`"),
        ("department_id", "ALTER TABLE `mentors` ADD COLUMN `department_id` INT NULL AFTER `department`"),
        ("hod_id", "ALTER TABLE `mentors` ADD COLUMN `hod_id` VARCHAR(40) NULL AFTER `department_id`"),
    ]:
        if not _column_exists(cursor, "mentors", col_name):
            cursor.execute(ddl)

    for col_name, ddl in [
        ("department_id", "ALTER TABLE `hods` ADD COLUMN `department_id` INT NULL AFTER `department`"),
    ]:
        if not _column_exists(cursor, "hods", col_name):
            cursor.execute(ddl)

    for col_name, ddl in [
        ("hod_id", "ALTER TABLE `leave_applications` ADD COLUMN `hod_id` VARCHAR(40) NULL AFTER `mentor_id`"),
        ("department_id", "ALTER TABLE `leave_applications` ADD COLUMN `department_id` INT NULL AFTER `hod_id`"),
        ("hod_status", "ALTER TABLE `leave_applications` ADD COLUMN `hod_status` ENUM('Pending', 'Approved', 'Rejected') NULL AFTER `status`"),
        ("forwarded_to_hod_at", "ALTER TABLE `leave_applications` ADD COLUMN `forwarded_to_hod_at` DATETIME NULL AFTER `hod_status`"),
        ("forwarded_by_mentor_id", "ALTER TABLE `leave_applications` ADD COLUMN `forwarded_by_mentor_id` VARCHAR(32) NULL AFTER `forwarded_to_hod_at`"),
        ("hod_remarks", "ALTER TABLE `leave_applications` ADD COLUMN `hod_remarks` TEXT NULL AFTER `mentor_remarks`"),
        ("hod_reviewed_at", "ALTER TABLE `leave_applications` ADD COLUMN `hod_reviewed_at` DATETIME NULL AFTER `reviewed_at`"),
        ("mentor_signature_path", "ALTER TABLE `leave_applications` ADD COLUMN `mentor_signature_path` VARCHAR(255) NULL AFTER `hod_reviewed_at`"),
        ("hod_signature_path", "ALTER TABLE `leave_applications` ADD COLUMN `hod_signature_path` VARCHAR(255) NULL AFTER `mentor_signature_path`"),
        ("mentor_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `mentor_signed_pdf_path` VARCHAR(255) NULL AFTER `hod_signature_path`"),
        ("final_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `final_signed_pdf_path` VARCHAR(255) NULL AFTER `mentor_signed_pdf_path`"),
        ("coordinator_id", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_id` VARCHAR(40) NULL AFTER `hod_id`"),
        ("coordinator_status", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_status` ENUM('Pending', 'Verified', 'Rejected') NULL AFTER `hod_status`"),
        ("coordinator_remarks", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_remarks` TEXT NULL AFTER `hod_remarks`"),
        ("coordinator_reviewed_at", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_reviewed_at` DATETIME NULL AFTER `hod_reviewed_at`"),
        ("coordinator_signature_path", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_signature_path` VARCHAR(255) NULL AFTER `final_signed_pdf_path`"),
        ("coordinator_signed_pdf_path", "ALTER TABLE `leave_applications` ADD COLUMN `coordinator_signed_pdf_path` VARCHAR(255) NULL AFTER `coordinator_signature_path`"),
    ]:
        if not _column_exists(cursor, "leave_applications", col_name):
            cursor.execute(ddl)

    for col_name, ddl in [
        ("verification_status", "ALTER TABLE `event_certificates` ADD COLUMN `verification_status` ENUM('Pending', 'Verified', 'Rejected') NOT NULL DEFAULT 'Pending' AFTER `file_size`"),
        ("verified_by_coordinator_id", "ALTER TABLE `event_certificates` ADD COLUMN `verified_by_coordinator_id` VARCHAR(40) NULL AFTER `verification_status`"),
        ("verification_remarks", "ALTER TABLE `event_certificates` ADD COLUMN `verification_remarks` TEXT NULL AFTER `verified_by_coordinator_id`"),
        ("verified_at", "ALTER TABLE `event_certificates` ADD COLUMN `verified_at` DATETIME NULL AFTER `verification_remarks`"),
    ]:
        if not _column_exists(cursor, "event_certificates", col_name):
            cursor.execute(ddl)
    cursor.execute(
        """
        ALTER TABLE `leave_applications`
        MODIFY COLUMN `status` ENUM(
          'Pending', 'Under Review', 'Approved', 'Rejected', 'Resubmission Required', 'Cancelled'
        ) NOT NULL DEFAULT 'Pending'
        """
    )
    if not _fk_exists(cursor, "leave_applications", "fk_leave_applications_mentor"):
        cursor.execute(
            """
            UPDATE `leave_applications` la
            JOIN `students` s ON s.id = la.student_id
            SET la.mentor_id = s.mentor_id
            WHERE la.mentor_id = '' OR la.mentor_id IS NULL
            """
        )
        cursor.execute(
            """
            ALTER TABLE `leave_applications`
            ADD KEY `idx_leave_mentor_status` (`mentor_id`, `status`),
            ADD CONSTRAINT `fk_leave_applications_mentor`
              FOREIGN KEY (`mentor_id`) REFERENCES `mentors` (`mentor_id`)
              ON DELETE RESTRICT ON UPDATE CASCADE
            """
        )


def initialize_mysql_database():
    """Create the MySQL database, execute schema.sql, migrate if needed, and seed mentors."""
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    sql_script = schema_path.read_text(encoding="utf-8")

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
            statements = [stmt.strip() for stmt in sql_script.split(";") if stmt.strip()]
            for stmt in statements:
                lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
                cleaned = "\n".join(lines).strip()
                if cleaned:
                    cursor.execute(cleaned)
            _migrate_existing_tables(cursor)
    finally:
        connection.close()

    from backend.app import create_app

    app = create_app()
    with app.app_context():
        seeded = seed_mentors()
        print(
            f"Database '{Config.DB_NAME}' verified/upgraded successfully. "
            f"Seeded {seeded} new mentor record(s)."
        )


if __name__ == "__main__":
    initialize_mysql_database()

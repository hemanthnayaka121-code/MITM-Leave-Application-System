-- Smart Student Leave Application & Approval Management System
-- MySQL Database Schema (Student Module + Mentor Routing)

CREATE DATABASE IF NOT EXISTS `student_leave_portal`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `student_leave_portal`;

-- 0a. departments table (links Department ID <-> Department Name <-> HOD ID)
CREATE TABLE IF NOT EXISTS `departments` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `department_code` VARCHAR(20) NOT NULL,
  `department_name` VARCHAR(100) NOT NULL,
  `hod_id` VARCHAR(40) NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_departments_code` (`department_code`),
  UNIQUE KEY `uq_departments_name` (`department_name`),
  UNIQUE KEY `uq_departments_hod_id` (`hod_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 0. mentors table (managed by Admin / Mentor module)
CREATE TABLE IF NOT EXISTS `mentors` (
  `mentor_id` VARCHAR(32) NOT NULL,
  `mentor_name` VARCHAR(120) NOT NULL,
  `email` VARCHAR(150) NOT NULL,
  `department` VARCHAR(100) NOT NULL,
  `department_id` INT NULL,
  `hod_id` VARCHAR(40) NULL,
  `password_hash` VARCHAR(255) NOT NULL,
  `signature_path` VARCHAR(255) NULL,
  `signature_updated_at` DATETIME NULL,
  `status` ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`mentor_id`),
  UNIQUE KEY `uq_mentors_email` (`email`),
  KEY `idx_mentors_status_dept` (`status`, `department`),
  KEY `idx_mentors_department_id` (`department_id`),
  KEY `idx_mentors_hod_id` (`hod_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 1. students table
CREATE TABLE IF NOT EXISTS `students` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `full_name` VARCHAR(120) NOT NULL,
  `usn` VARCHAR(30) NOT NULL,
  `department` VARCHAR(100) NOT NULL,
  `semester` VARCHAR(20) NOT NULL,
  `section` VARCHAR(10) NOT NULL,
  `academic_year` VARCHAR(20) NOT NULL,
  `college_name` VARCHAR(180) NOT NULL DEFAULT 'Maharaja Institute of Technology Mysuru',
  `college_email` VARCHAR(150) NOT NULL,
  `pending_email` VARCHAR(150) NULL,
  `email_verified` TINYINT(1) NOT NULL DEFAULT 1,
  `mobile_number` VARCHAR(20) NOT NULL,
  `mentor_id` VARCHAR(32) NOT NULL,
  `password_hash` VARCHAR(255) NOT NULL,
  `profile_picture` VARCHAR(255) NULL,
  `role` VARCHAR(20) NOT NULL DEFAULT 'student',
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_students_usn` (`usn`),
  UNIQUE KEY `uq_students_college_email` (`college_email`),
  KEY `idx_students_department_sem` (`department`, `semester`),
  KEY `idx_students_mentor_id` (`mentor_id`),
  CONSTRAINT `fk_students_mentor`
    FOREIGN KEY (`mentor_id`) REFERENCES `mentors` (`mentor_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. leave_applications table
CREATE TABLE IF NOT EXISTS `leave_applications` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `application_code` VARCHAR(32) NOT NULL,
  `student_id` INT NOT NULL,
  `mentor_id` VARCHAR(32) NOT NULL,
  `leave_type` VARCHAR(60) NOT NULL,
  `leave_duration` VARCHAR(50) NOT NULL,
  `start_date` DATE NOT NULL,
  `end_date` DATE NOT NULL,
  `total_days` DECIMAL(4,1) NOT NULL,
  `half_day_session` VARCHAR(20) NULL,
  `predefined_reason` VARCHAR(180) NULL,
  `reason_text` TEXT NOT NULL,
  `letter_recipient` VARCHAR(150) NOT NULL DEFAULT 'The Class Mentor',
  `letter_subject` VARCHAR(255) NOT NULL DEFAULT 'Request for Leave',
  `letter_body` TEXT NOT NULL,
  `status` ENUM('Pending', 'Under Review', 'Approved', 'Rejected', 'Resubmission Required', 'Cancelled') NOT NULL DEFAULT 'Pending',
  `hod_id` VARCHAR(40) NULL,
  `department_id` INT NULL,
  `hod_status` ENUM('Pending', 'Approved', 'Rejected') NULL,
  `forwarded_to_hod_at` DATETIME NULL,
  `forwarded_by_mentor_id` VARCHAR(32) NULL,
  `mentor_remarks` TEXT NULL,
  `hod_remarks` TEXT NULL,
  `submitted_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `reviewed_at` DATETIME NULL,
  `hod_reviewed_at` DATETIME NULL,
  `mentor_signature_path` VARCHAR(255) NULL,
  `hod_signature_path` VARCHAR(255) NULL,
  `mentor_signed_pdf_path` VARCHAR(255) NULL,
  `final_signed_pdf_path` VARCHAR(255) NULL,
  `coordinator_id` VARCHAR(40) NULL,
  `coordinator_status` ENUM('Pending', 'Verified', 'Rejected') NULL,
  `coordinator_remarks` TEXT NULL,
  `coordinator_reviewed_at` DATETIME NULL,
  `coordinator_signature_path` VARCHAR(255) NULL,
  `coordinator_signed_pdf_path` VARCHAR(255) NULL,
  `status_updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_leave_application_code` (`application_code`),
  KEY `idx_leave_student_status` (`student_id`, `status`),
  KEY `idx_leave_mentor_status` (`mentor_id`, `status`),
  KEY `idx_leave_dates` (`start_date`, `end_date`),
  CONSTRAINT `fk_leave_applications_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_leave_applications_mentor`
    FOREIGN KEY (`mentor_id`) REFERENCES `mentors` (`mentor_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. leave_documents table
CREATE TABLE IF NOT EXISTS `leave_documents` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `application_id` INT NOT NULL,
  `student_id` INT NOT NULL,
  `document_category` VARCHAR(80) NOT NULL,
  `original_filename` VARCHAR(255) NOT NULL,
  `stored_filename` VARCHAR(255) NOT NULL,
  `storage_rel_path` VARCHAR(500) NOT NULL,
  `mime_type` VARCHAR(100) NOT NULL,
  `file_size` INT NOT NULL,
  `verification_status` ENUM('Pending', 'Verified', 'Rejected') NOT NULL DEFAULT 'Pending',
  `verified_by_coordinator_id` VARCHAR(40) NULL,
  `verification_remarks` TEXT NULL,
  `verified_at` DATETIME NULL,
  `uploaded_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_leave_documents_stored_filename` (`stored_filename`),
  KEY `idx_leave_documents_application` (`application_id`),
  KEY `idx_leave_documents_student` (`student_id`),
  CONSTRAINT `fk_leave_documents_application`
    FOREIGN KEY (`application_id`) REFERENCES `leave_applications` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_leave_documents_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. application_status_history table
CREATE TABLE IF NOT EXISTS `application_status_history` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `application_id` INT NOT NULL,
  `stage` VARCHAR(60) NOT NULL,
  `remarks` TEXT NULL,
  `changed_by` VARCHAR(100) NOT NULL DEFAULT 'System',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_status_history_application` (`application_id`, `created_at`),
  CONSTRAINT `fk_status_history_application`
    FOREIGN KEY (`application_id`) REFERENCES `leave_applications` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. notifications table
CREATE TABLE IF NOT EXISTS `notifications` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `student_id` INT NOT NULL,
  `application_id` INT NULL,
  `title` VARCHAR(150) NOT NULL,
  `message` TEXT NOT NULL,
  `mentor_remarks` TEXT NULL,
  `notification_type` VARCHAR(50) NOT NULL DEFAULT 'info',
  `is_read` TINYINT(1) NOT NULL DEFAULT 0,
  `email_sent` TINYINT(1) NOT NULL DEFAULT 0,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_notifications_student_read` (`student_id`, `is_read`, `created_at`),
  KEY `idx_notifications_application` (`application_id`),
  CONSTRAINT `fk_notifications_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_notifications_application`
    FOREIGN KEY (`application_id`) REFERENCES `leave_applications` (`id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. event_certificates table (Step 2 achievement/participation certificates, separate from Step 1 proof)
CREATE TABLE IF NOT EXISTS `event_certificates` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `application_id` INT NOT NULL,
  `student_id` INT NOT NULL,
  `event_name` VARCHAR(180) NOT NULL,
  `event_date` DATE NOT NULL,
  `certificate_category` VARCHAR(80) NOT NULL,
  `description` TEXT NULL,
  `original_filename` VARCHAR(255) NOT NULL,
  `stored_filename` VARCHAR(255) NOT NULL,
  `storage_rel_path` VARCHAR(500) NOT NULL,
  `mime_type` VARCHAR(100) NOT NULL,
  `file_size` INT NOT NULL,
  `verification_status` ENUM('Pending', 'Verified', 'Rejected') NOT NULL DEFAULT 'Pending',
  `verified_by_coordinator_id` VARCHAR(40) NULL,
  `verification_remarks` TEXT NULL,
  `verified_at` DATETIME NULL,
  `uploaded_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_event_certificates_stored_filename` (`stored_filename`),
  KEY `idx_event_certificates_application` (`application_id`),
  KEY `idx_event_certificates_student` (`student_id`),
  CONSTRAINT `fk_event_certificates_application`
    FOREIGN KEY (`application_id`) REFERENCES `leave_applications` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_event_certificates_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 7. hods table (shared with HOD Portal)
CREATE TABLE IF NOT EXISTS `hods` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `hod_id` VARCHAR(40) NOT NULL,
  `employee_id` VARCHAR(40) NOT NULL,
  `full_name` VARCHAR(120) NOT NULL,
  `department` VARCHAR(100) NOT NULL,
  `department_id` INT NULL,
  `email` VARCHAR(150) NOT NULL,
  `mobile_number` VARCHAR(20) NOT NULL,
  `password_hash` VARCHAR(255) NOT NULL,
  `signature_path` VARCHAR(255) NULL,
  `signature_updated_at` DATETIME NULL,
  `status` ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_hods_hod_id` (`hod_id`),
  UNIQUE KEY `uq_hods_employee_id` (`employee_id`),
  UNIQUE KEY `uq_hods_department` (`department`),
  UNIQUE KEY `uq_hods_email` (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 8. mentor_reassignment_logs table (authorized student mentor reassignment audit)
CREATE TABLE IF NOT EXISTS `mentor_reassignment_logs` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `student_id` INT NOT NULL,
  `old_mentor_id` VARCHAR(32) NOT NULL,
  `new_mentor_id` VARCHAR(32) NOT NULL,
  `authorized_by` VARCHAR(120) NOT NULL,
  `reason` TEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_reassign_student` (`student_id`, `created_at`),
  CONSTRAINT `fk_reassign_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9. hod_notifications table (department HOD alerts when mentor approves leave)
CREATE TABLE IF NOT EXISTS `hod_notifications` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `hod_id` VARCHAR(40) NOT NULL,
  `application_id` INT NULL,
  `student_id` INT NULL,
  `event_key` VARCHAR(120) NULL,
  `title` VARCHAR(150) NOT NULL,
  `message` TEXT NOT NULL,
  `notification_type` VARCHAR(50) NOT NULL DEFAULT 'info',
  `is_read` TINYINT(1) NOT NULL DEFAULT 0,
  `email_sent` TINYINT(1) NOT NULL DEFAULT 0,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_hod_notif_event` (`hod_id`, `event_key`),
  KEY `idx_hod_notif_read` (`hod_id`, `is_read`, `created_at`),
  CONSTRAINT `fk_hod_notif_app`
    FOREIGN KEY (`application_id`) REFERENCES `leave_applications` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_hod_notif_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

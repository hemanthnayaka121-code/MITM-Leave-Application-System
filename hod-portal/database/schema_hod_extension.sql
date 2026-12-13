-- Smart Student Leave Application & Approval Management System
-- HOD Leave Approval Portal Shared MySQL Schema Additions

USE `student_leave_portal`;

-- 0. Departments mapping table (Department ID <-> Department Name <-> HOD ID)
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

-- 1. Department HOD accounts (one unique HOD & HOD ID per department)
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

-- 2. Department HOD internal notifications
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

-- 3. Append-only HOD security & approval audit logs
CREATE TABLE IF NOT EXISTS `hod_audit_logs` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `actor_id` VARCHAR(64) NOT NULL,
  `actor_role` VARCHAR(30) NOT NULL,
  `action` VARCHAR(80) NOT NULL,
  `target_type` VARCHAR(50) NULL,
  `target_id` VARCHAR(64) NULL,
  `ip_address` VARCHAR(64) NULL,
  `details` TEXT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_hod_audit_actor` (`actor_id`, `created_at`),
  KEY `idx_hod_audit_action` (`action`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

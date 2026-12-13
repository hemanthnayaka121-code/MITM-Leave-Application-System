-- Smart Student Leave Application & Approval Management System
-- Mentor Portal Shared MySQL Schema Additions (compatible with existing Student Portal schema)

USE `student_leave_portal`;

-- Clean up any legacy administration tables if present
DROP TABLE IF EXISTS `mentor_registrations`;
DROP TABLE IF EXISTS `admins`;

-- 1. Database-controlled sequence table for atomic Mentor ID generation (e.g., MITM-M001)
CREATE TABLE IF NOT EXISTS `mentor_id_sequences` (
  `prefix` VARCHAR(20) NOT NULL,
  `last_number` INT NOT NULL DEFAULT 0,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`prefix`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Mentor internal notifications
CREATE TABLE IF NOT EXISTS `mentor_notifications` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `mentor_id` VARCHAR(32) NOT NULL,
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
  UNIQUE KEY `uq_mentor_notif_event` (`mentor_id`, `event_key`),
  KEY `idx_mentor_notif_read` (`mentor_id`, `is_read`, `created_at`),
  CONSTRAINT `fk_mentor_notif_mentor`
    FOREIGN KEY (`mentor_id`) REFERENCES `mentors` (`mentor_id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_mentor_notif_app`
    FOREIGN KEY (`application_id`) REFERENCES `leave_applications` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_mentor_notif_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Append-only Mentor security & workflow audit logs
CREATE TABLE IF NOT EXISTS `mentor_audit_logs` (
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
  KEY `idx_mentor_audit_actor` (`actor_id`, `created_at`),
  KEY `idx_mentor_audit_action` (`action`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

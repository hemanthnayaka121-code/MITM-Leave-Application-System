-- Smart Student Leave Application & Approval Management System
-- Attendance Coordinator Portal Shared MySQL Schema Additions

USE `student_leave_portal`;

-- 1. Sequence table for atomic department Coordinator ID generation (e.g., MITM-AC-CSE-01)
CREATE TABLE IF NOT EXISTS `coordinator_id_sequences` (
  `prefix` VARCHAR(32) NOT NULL,
  `last_number` INT NOT NULL DEFAULT 0,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`prefix`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Attendance Coordinator accounts (one active coordinator per department by default, supports reassignment)
CREATE TABLE IF NOT EXISTS `attendance_coordinators` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `coordinator_id` VARCHAR(40) NOT NULL,
  `full_name` VARCHAR(120) NOT NULL,
  `email` VARCHAR(150) NOT NULL,
  `mobile_number` VARCHAR(20) NOT NULL,
  `department` VARCHAR(100) NOT NULL,
  `department_id` INT NULL,
  `status` ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
  `password_hash` VARCHAR(255) NOT NULL,
  `signature_path` VARCHAR(255) NULL,
  `signature_updated_at` DATETIME NULL,
  `reassigned_from_id` VARCHAR(40) NULL,
  `reassignment_reason` TEXT NULL,
  `deactivated_at` DATETIME NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_coordinators_coordinator_id` (`coordinator_id`),
  UNIQUE KEY `uq_coordinators_email` (`email`),
  KEY `idx_coordinators_dept_status` (`department`, `status`),
  KEY `idx_coordinators_department_id` (`department_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Append-only audit logs for Attendance Coordinator actions and reassignments
CREATE TABLE IF NOT EXISTS `attendance_coordinator_audit_logs` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `actor_id` VARCHAR(64) NOT NULL,
  `actor_role` VARCHAR(40) NOT NULL,
  `action` VARCHAR(80) NOT NULL,
  `target_type` VARCHAR(50) NULL,
  `target_id` VARCHAR(64) NULL,
  `ip_address` VARCHAR(64) NULL,
  `details` TEXT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_coord_audit_actor` (`actor_id`, `created_at`),
  KEY `idx_coord_audit_action` (`action`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

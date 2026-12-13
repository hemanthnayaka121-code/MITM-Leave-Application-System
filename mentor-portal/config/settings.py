"""Mentor Portal configuration loaded from environment variables."""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

MENTOR_PORTAL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = MENTOR_PORTAL_DIR.parent

load_dotenv(WORKSPACE_ROOT / ".env")
load_dotenv(MENTOR_PORTAL_DIR / ".env", override=True)


class Config:
    """Base configuration for the separate Mentor Management Portal."""

    SECRET_KEY = os.environ.get(
        "MENTOR_PORTAL_SECRET_KEY",
        os.environ.get("SECRET_KEY", "mentor-portal-dev-secret-key-change-in-prod-7b4d9a"),
    )
    SESSION_COOKIE_NAME = os.environ.get("MENTOR_SESSION_COOKIE_NAME", "mentor_portal_session")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=int(os.environ.get("SESSION_HOURS", "8")))
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Institution & Portal Metadata
    COLLEGE_NAME = os.environ.get("COLLEGE_NAME", "Maharaja Institute of Technology Mysuru")
    PORTAL_NAME = os.environ.get("MENTOR_PORTAL_NAME", "Mentor Management & Approval Portal")
    MENTOR_ID_PREFIX = os.environ.get("MENTOR_ID_PREFIX", "MITM-M")
    STUDENT_PORTAL_API_BASE = os.environ.get("STUDENT_PORTAL_API_BASE", "http://127.0.0.1:5000")

    # Shared MySQL Database Configuration (same DB as Student Portal)
    DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.environ.get("DB_PORT", "3306"))
    DB_USER = os.environ.get("DB_USER", "root")
    DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
    DB_NAME = os.environ.get("DB_NAME", "student_leave_portal")

    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }

    # Storage: private mentor uploads + read-only access to shared student leave documents
    UPLOAD_ROOT = MENTOR_PORTAL_DIR / "backend" / "uploads"
    MENTOR_PROFILE_UPLOAD_DIR = UPLOAD_ROOT / "mentor_profiles"
    MENTOR_SIGNATURE_UPLOAD_DIR = UPLOAD_ROOT / "mentor_signatures"
    SHARED_UPLOAD_ROOT = Path(
        os.environ.get("SHARED_UPLOAD_ROOT", str(WORKSPACE_ROOT / "backend" / "uploads"))
    )
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH_MB", "10")) * 1024 * 1024
    MAX_SINGLE_FILE_SIZE = int(os.environ.get("MAX_SINGLE_FILE_MB", "5")) * 1024 * 1024
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png"}
    ALLOWED_SIGNATURE_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}

    # Login Rate Limiting
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS = int(os.environ.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5"))
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300"))

    # Optional SMTP Configuration
    SMTP_HOST = os.environ.get("SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"
    SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "noreply@college-leave-portal.local")


class TestingConfig(Config):
    """Testing configuration override."""

    TESTING = True
    WTF_CSRF_ENABLED = True


def get_config():
    """Return active configuration class based on FLASK_ENV."""
    env = os.environ.get("FLASK_ENV", "development").lower()
    if env == "testing":
        return TestingConfig
    return Config

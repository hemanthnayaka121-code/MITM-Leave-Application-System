"""Application configuration loaded from environment variables with safe defaults."""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base configuration for the Flask Student Portal."""

    # Core Flask & Session Security
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-change-this-secret-key-in-production-9f8a2c")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=int(os.environ.get("SESSION_HOURS", "8")))
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Institution Defaults
    COLLEGE_NAME = os.environ.get("COLLEGE_NAME", "Maharaja Institute of Technology Mysuru")
    PORTAL_NAME = os.environ.get("PORTAL_NAME", "Smart Student Leave Portal")

    # MySQL Database Configuration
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

    # File Upload Configuration (stored privately, never exposed as static files)
    UPLOAD_ROOT = BASE_DIR / "backend" / "uploads"
    DOCUMENT_UPLOAD_DIR = UPLOAD_ROOT / "documents"
    CERTIFICATE_UPLOAD_DIR = UPLOAD_ROOT / "certificates"
    PROFILE_UPLOAD_DIR = UPLOAD_ROOT / "profiles"
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH_MB", "15")) * 1024 * 1024
    MAX_SINGLE_FILE_SIZE = int(os.environ.get("MAX_SINGLE_FILE_MB", "5")) * 1024 * 1024
    ALLOWED_DOCUMENT_EXTENSIONS = {"pdf", "jpg", "jpeg", "png"}
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png"}

    # Optional SMTP Email Configuration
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

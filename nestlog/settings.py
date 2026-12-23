"""Settings, read from NESTLOG_* environment variables (see docs/deployment.md)."""

import os
import tomllib
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(f"NESTLOG_{name}", default)


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in (env(name, default) or "").split(",") if item.strip()]


DEBUG = env("DEBUG", "false").lower() == "true"

# The release bumps the version in pyproject.toml; the image carries that file.
with open(BASE_DIR / "pyproject.toml", "rb") as _pyproject:
    NESTLOG_VERSION = tomllib.load(_pyproject)["project"]["version"]

SECRET_KEY = env("SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set NESTLOG_SECRET_KEY.")
    SECRET_KEY = "insecure-development-key"

# localhost is always allowed so the container healthcheck can reach the app.
ALLOWED_HOSTS = [*env_list("ALLOWED_HOSTS"), "localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DATA_DIR = Path(env("DATA_DIR", str(BASE_DIR / "data")))

# Whom to tell when something is broken, shown in the footer: a name, mail or phone.
CONTACT = env("CONTACT", "")

# Mail intake (docs/mail.md). Without a host, nestlog reads no mail.
IMAP_HOST = env("IMAP_HOST", "")
IMAP_PORT = int(env("IMAP_PORT", "") or 0)  # 0: 993 for ssl, 143 for starttls
IMAP_TLS = (env("IMAP_TLS", "") or "ssl").lower()  # ssl | starttls
IMAP_USER = env("IMAP_USER", "")
IMAP_PASSWORD = env("IMAP_PASSWORD", "")
IMAP_FOLDER = env("IMAP_FOLDER", "") or "INBOX"
IMAP_TLS_VERIFY = (env("IMAP_TLS_VERIFY", "") or "true").lower() != "false"
IMAP_TLS_FINGERPRINT = env("IMAP_TLS_FINGERPRINT", "")
# Our own inquiry addresses: mails from them are ours (sent), the rest received.
INQUIRY_ADDRESSES = env_list("INQUIRY_ADDRESSES")
# Documents in a mail older than this start no automatic analysis (cost).
MAIL_ANALYSIS_MAX_AGE_DAYS = int(env("MAIL_ANALYSIS_MAX_AGE_DAYS", "") or 14)

# LLM analysis. Without an API key, nestlog works but makes no analyses.
LLM_PROVIDER = env("LLM_PROVIDER", "anthropic")
LLM_API_KEY = env("LLM_API_KEY", "")
LLM_MODEL = env("LLM_MODEL", "") or "claude-opus-5-5"
# PDF pages one analysis reads in all (cost); page ranges set by hand come on top.
ANALYSIS_MAX_PAGES = int(env("ANALYSIS_MAX_PAGES", "") or 40)
# Uploads live in the data volume and are only served through views that need login.
MEDIA_ROOT = DATA_DIR

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "nestlog.core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "nestlog.urls"
WSGI_APPLICATION = "nestlog.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "nestlog.core.context.inbox",
                "nestlog.core.context.footer",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "db.sqlite3",
        # Web and scheduler write to the same file: WAL lets readers and one writer
        # work at once, and IMMEDIATE transactions wait for the lock instead of failing.
        "OPTIONS": {
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/Vienna"
USE_I18N = True
USE_TZ = True
FORMAT_MODULE_PATH = ["nestlog.formats"]

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

# Phones stay logged in: a session lasts 180 days and renews on every request.
SESSION_COOKIE_AGE = 180 * 24 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True

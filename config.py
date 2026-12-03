import os
import secrets
from datetime import timedelta

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


_INSECURE_PLACEHOLDER_SECRETS = {
    "",
    "agrimitra-sih-2026-secret-key-production",
    "krishilink-sih-2026-secret-key-development",
    "replace-with-a-strong-random-secret-key",
    "change-me",
    "secret",
    "dev-secret-key",
}

_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
_EPHEMERAL_TEST_SECRET = secrets.token_urlsafe(48)


def _bool_env(name, default=False):
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _parse_origins(raw):
    if not raw:
        return []
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


class BaseConfig:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    ENV = "development"
    DEBUG = False
    TESTING = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024

    DB_BACKEND = os.environ.get("DB_BACKEND", "sqlite").strip().lower()
    SQLITE_DB_PATH = os.environ.get(
        "SQLITE_DB_PATH",
        os.path.join(BASE_DIR, "database", "agrimitra.db"),
    )

    MYSQL_HOST = os.environ.get("MYSQL_HOST", "localhost")
    MYSQL_PORT = int(os.environ.get("MYSQL_PORT", 3306))
    MYSQL_USER = os.environ.get("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
    MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "agrimitra_db")

    CORS_ALLOWED_ORIGINS = _parse_origins(
        os.environ.get(
            "CORS_ALLOWED_ORIGINS",
            "http://127.0.0.1:5000,http://localhost:5000,http://127.0.0.1:5055,http://localhost:5055",
        )
    )

    @classmethod
    def validate(cls):
        return True


class DevelopmentConfig(BaseConfig):
    ENV = "development"
    DEBUG = _bool_env("FLASK_DEBUG", False)
    _env_secret = (os.environ.get("SECRET_KEY") or "").strip()
    SECRET_KEY = (
        _env_secret
        if (_env_secret and _env_secret not in _INSECURE_PLACEHOLDER_SECRETS)
        else _EPHEMERAL_DEV_SECRET
    )
    SESSION_COOKIE_SECURE = _bool_env("SESSION_COOKIE_SECURE", False)


class TestingConfig(BaseConfig):
    ENV = "testing"
    TESTING = True
    DEBUG = False
    _env_secret = (os.environ.get("TEST_SECRET_KEY") or "").strip()
    SECRET_KEY = _env_secret or _EPHEMERAL_TEST_SECRET
    SESSION_COOKIE_SECURE = False
    DB_BACKEND = "sqlite"


class ProductionConfig(BaseConfig):
    ENV = "production"
    TESTING = False
    DEBUG = False
    SECRET_KEY = (os.environ.get("SECRET_KEY") or "").strip()
    SESSION_COOKIE_SECURE = _bool_env("SESSION_COOKIE_SECURE", True)
    DB_BACKEND = os.environ.get("DB_BACKEND", "mysql").strip().lower()
    CORS_ALLOWED_ORIGINS = _parse_origins(os.environ.get("CORS_ALLOWED_ORIGINS", ""))

    @classmethod
    def validate(cls):
        secret = (os.environ.get("SECRET_KEY") if "SECRET_KEY" in os.environ else cls.SECRET_KEY or "").strip()
        if not secret or secret in _INSECURE_PLACEHOLDER_SECRETS or len(secret) < 32:
            raise RuntimeError(
                "Production configuration error: strong SECRET_KEY (>= 32 chars) must be set via environment."
            )
        cls.SECRET_KEY = secret
        cls.DB_BACKEND = (os.environ.get("DB_BACKEND", cls.DB_BACKEND or "mysql") or "mysql").strip().lower()
        if cls.DB_BACKEND == "mysql" and not (os.environ.get("MYSQL_USER") and os.environ.get("MYSQL_DATABASE")):
            raise RuntimeError(
                "Production configuration error: MYSQL_USER and MYSQL_DATABASE must be set for MySQL."
            )
        return True


_CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(env_name=None):
    target = (
        env_name
        or os.environ.get("FLASK_ENV")
        or os.environ.get("APP_ENV")
        or "development"
    ).strip().lower()
    cfg_cls = _CONFIG_MAP.get(target, DevelopmentConfig)
    cfg_cls.validate()
    return cfg_cls


# Preserve compatibility for modules importing `from config import Config`
Config = get_config()

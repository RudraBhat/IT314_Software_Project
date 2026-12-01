"""Runtime settings read from environment variables.

Settings are resolved lazily so that importing the app (CI smoke test) does
not require a database or secrets. Anything that needs a missing value fails
with a clear message at the point of use.
"""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Local development: pick up repository-level .env.local or .env without overriding
# variables already provided by Docker or the host.
_REPO_DIR = Path(__file__).resolve().parents[2]
for _env_name in (".env.local", ".env"):
    _f = _REPO_DIR / _env_name
    if _f.is_file():
        load_dotenv(_f, override=False)


class ConfigError(RuntimeError):
    pass

def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw else default

def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("true", "1", "yes", "on")

CLASSIFIER_MODES = ("off", "shadow", "live")

def _classifier_mode() -> str:
    """CLASSIFIER_MODE, with any value other than shadow or live (a typo included) meaning off."""
    raw = os.getenv("CLASSIFIER_MODE", "off").strip().lower()
    return raw if raw in CLASSIFIER_MODES else "off"

@dataclass(frozen=True)
class Settings:
    database_url: str | None
    jwt_secret: str | None
    mfa_encryption_key: str | None
    ai_triage_url: str | None
    ai_triage_token: str | None
    access_token_minutes: int
    mfa_token_minutes: int
    login_max_attempts: int
    lockout_minutes: int
    dispatch_ack_timeout_minutes: int
    ai_low_confidence_threshold: float
    google_maps_api_key: str | None
    boundary_sync_enabled: bool
    boundary_sync_interval_hours: int
    boundary_sync_check_interval_seconds: int
    geojson_gujarat_districts_url: str
    cors_allowed_origins: list[str]
    ingest_token: str | None
    mock_gateway_secret: str | None
    app_env: str
    git_sha: str
    payment_gateway: str
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    email_from: str = "no-reply@drch.gujarat.gov.in"
    frontend_url: str = "http://localhost:3000"
    invitation_token_hours: int = 48
    password_reset_token_minutes: int = 15
    refresh_idle_hours_staff: int = 48
    refresh_max_hours_staff: int = 168
    refresh_idle_hours_citizen: int = 720
    refresh_max_hours_citizen: int = 2160
    max_active_sessions: int = 5
    refresh_reuse_grace_seconds: int = 10
    google_client_id: str | None = None
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None
    razorpay_webhook_secret: str | None = None
    sachet_feed_url: str = ""
    social_replay_file: str = ""
    social_replay_enabled: bool = False
    news_rss_enabled: bool = False
    bluesky_search_enabled: bool = False
    bluesky_search_url: str = ""
    disaster_classifier_url: str | None = None
    ai_needs_url: str | None = None
    ai_image_service_url: str | None = None
    classifier_mode: str = "off"
    classifier_sweep_token: str | None = None
    ingest_interval_seconds: int = 900
    ingestion_worker_enabled: bool = True

    def require(self, name: str) -> str:
        value = getattr(self, name)
        if not value:
            raise ConfigError(f"{name.upper()} is not configured")
        return value

@lru_cache
def get_settings() -> Settings:
    database_url = os.getenv("DATABASE_URL")
    app_env = os.getenv("APP_ENV", "development").lower()
    cors_default = "http://localhost:3000,http://127.0.0.1:3000" if app_env == "development" else ""
    return Settings(
        database_url=database_url,
        jwt_secret=os.getenv("JWT_SECRET") or None,
        mfa_encryption_key=os.getenv("MFA_ENCRYPTION_KEY"),
        ai_triage_url=os.getenv("AI_TRIAGE_URL") or None,
        ai_triage_token=os.getenv("AI_TRIAGE_TOKEN") or None,
        access_token_minutes=_int("ACCESS_TOKEN_MINUTES", 15),
        mfa_token_minutes=_int("MFA_TOKEN_MINUTES", 5),
        login_max_attempts=_int("LOGIN_MAX_ATTEMPTS", 5),
        lockout_minutes=_int("LOGIN_LOCKOUT_MINUTES", 15),
        dispatch_ack_timeout_minutes=_int("DISPATCH_ACK_TIMEOUT_MINUTES", 15),
        ai_low_confidence_threshold=float(os.getenv("AI_LOW_CONFIDENCE_THRESHOLD", "0.6")),
        google_maps_api_key=os.getenv("GOOGLE_MAPS_API_KEY") or None,
        boundary_sync_enabled=_bool("BOUNDARY_SYNC_ENABLED", True),
        boundary_sync_interval_hours=_int("BOUNDARY_SYNC_INTERVAL_HOURS", 720),  # Monthly (30 days = 720h)
        boundary_sync_check_interval_seconds=_int("BOUNDARY_SYNC_CHECK_INTERVAL_SECONDS", 86400),
        # Empty = boundary sync disabled; the packaged polygon + PostGIS data are used instead.
        geojson_gujarat_districts_url=os.getenv("GEOJSON_GUJARAT_DISTRICTS_URL", "").strip(),
        cors_allowed_origins=[
            o.strip() for o in os.getenv("CORS_ALLOWED_ORIGINS", cors_default).split(",") if o.strip()
        ],
        ingest_token=os.getenv("INGEST_TOKEN"),
        mock_gateway_secret=os.getenv("MOCK_GATEWAY_SECRET"),
        app_env=app_env,
        git_sha=os.getenv("GIT_SHA", "dev"),
        payment_gateway=os.getenv("PAYMENT_GATEWAY", "mock").lower(),
        smtp_host=os.getenv("SMTP_HOST") or None,
        smtp_port=_int("SMTP_PORT", 587),
        smtp_username=os.getenv("SMTP_USERNAME") or None,
        smtp_password=os.getenv("SMTP_PASSWORD") or None,
        email_from=os.getenv("EMAIL_FROM", "no-reply@drch.gujarat.gov.in"),
        frontend_url=os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/"),
        invitation_token_hours=_int("INVITATION_TOKEN_HOURS", 48),
        password_reset_token_minutes=_int("PASSWORD_RESET_TOKEN_MINUTES", 15),
        refresh_idle_hours_staff=_int("REFRESH_IDLE_HOURS_STAFF", 48),
        refresh_max_hours_staff=_int("REFRESH_MAX_HOURS_STAFF", 168),
        refresh_idle_hours_citizen=_int("REFRESH_IDLE_HOURS_CITIZEN", 720),
        refresh_max_hours_citizen=_int("REFRESH_MAX_HOURS_CITIZEN", 2160),
        max_active_sessions=_int("MAX_ACTIVE_SESSIONS", 5),
        refresh_reuse_grace_seconds=_int("REFRESH_REUSE_GRACE_SECONDS", 10),
        google_client_id=os.getenv("GOOGLE_CLIENT_ID") or None,
        razorpay_key_id=os.getenv("RAZORPAY_KEY_ID") or None,
        razorpay_key_secret=os.getenv("RAZORPAY_KEY_SECRET") or None,
        razorpay_webhook_secret=os.getenv("RAZORPAY_WEBHOOK_SECRET") or None,
        sachet_feed_url=os.getenv("SACHET_FEED_URL", "").strip(),
        social_replay_file=os.getenv("SOCIAL_REPLAY_FILE", "").strip(),
        # The team-authored replay fixture is simulated data, so it only runs when asked for.
        social_replay_enabled=_bool("SOCIAL_REPLAY_ENABLED", False),
        news_rss_enabled=_bool("NEWS_RSS_ENABLED", False),
        bluesky_search_enabled=_bool("BLUESKY_SEARCH_ENABLED", False),
        bluesky_search_url=os.getenv("BLUESKY_SEARCH_URL", "").strip(),
        disaster_classifier_url=os.getenv("DISASTER_CLASSIFIER_URL") or None,
        ai_needs_url=os.getenv("AI_NEEDS_URL") or None,
        ai_image_service_url=os.getenv("AI_IMAGE_SERVICE_URL") or None,
        classifier_mode=_classifier_mode(),
        classifier_sweep_token=os.getenv("CLASSIFIER_SWEEP_TOKEN") or None,
        ingest_interval_seconds=max(1, _int("INGEST_INTERVAL_SECONDS", 900)),
        # The local backend owns polling in development; staging/production use the
        # external scheduled trigger unless an operator explicitly enables this worker.
        ingestion_worker_enabled=_bool("INGESTION_WORKER_ENABLED", app_env == "development"),
    )


_PLACEHOLDER_MARKERS = ("change", "insecure", "supersecret", "demo_only", "placeholder", "example", "test-only")


def validate_for_environment(settings: Settings) -> list[str]:
    """Return configuration problems that must stop startup outside development."""
    if settings.app_env == "development":
        return []
    problems = []
    for name in ("database_url", "jwt_secret", "mfa_encryption_key", "ingest_token"):
        if not getattr(settings, name):
            problems.append(f"{name.upper()} is required when APP_ENV={settings.app_env}")
    secret = settings.jwt_secret or ""
    if secret and (len(secret) < 32 or any(m in secret.lower() for m in _PLACEHOLDER_MARKERS)):
        problems.append("JWT_SECRET is too short or looks like a placeholder")
    if not settings.cors_allowed_origins:
        problems.append("CORS_ALLOWED_ORIGINS is required (comma-separated list of frontend origins)")
    return problems

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Configure your Remote Cloud MySQL URL in .env "
            "(see .env.example)."
        )
    return url


def get_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "")
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or ["*"]


JWT_SECRET = os.getenv("JWT_SECRET", "quickdash-dev-secret-change-in-env")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))

SMS_API_KEY = os.getenv("SMS_API_KEY", "").strip()
DEV_OTP_MODE = os.getenv("DEV_OTP_MODE", "true").lower() in ("1", "true", "yes")
OTP_EXPIRY_SECONDS = int(os.getenv("OTP_EXPIRY_SECONDS", "300"))

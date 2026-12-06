import os
from pathlib import Path


def _load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env loader (no extra dependency). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

DB_PATH = os.environ.get("IRONWALLET_DB", "data/ironwallet.db")
USER_TITLE = os.environ.get("IRONWALLET_USER_TITLE", "Signore")
GOCARDLESS_SECRET_ID = os.environ.get("GOCARDLESS_SECRET_ID", "")
GOCARDLESS_SECRET_KEY = os.environ.get("GOCARDLESS_SECRET_KEY", "")
PUBLIC_URL = os.environ.get("IRONWALLET_PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")
BASE_CURRENCY = "EUR"

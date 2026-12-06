import os
from urllib.parse import quote_plus

ROOT = os.path.dirname(os.path.abspath(__file__))


def _load_env_file():
    path = os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()

DB_HOST = os.getenv("DB_HOST", "localhost").strip()
DB_PORT = int((os.getenv("DB_PORT", "3306") or "3306").strip())
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "drum_200l_recirc").strip()
SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
FLASK_DEBUG = os.getenv("FLASK_DEBUG", "1").strip().lower() in {"1", "true", "yes", "on"}
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0").strip().lower() in {"1", "true", "yes", "on"}


def database_url():
    user = quote_plus(DB_USER)
    password = quote_plus(DB_PASSWORD)
    return (
        f"mysql+pymysql://{user}:{password}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
        "?charset=utf8mb4"
    )

# ARE Superset Configuration
# ----------------------------
# This file is mounted read-only into the Superset container.
# Override values via environment variables in docker-compose.yml.

import os

# ---- Core ----------------------------------------------------------------
SECRET_KEY = os.environ.get("SUPERSET_SECRET_KEY", "are-superset-secret-change-in-prod")
SQLALCHEMY_DATABASE_URI = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg2://superset:superset@superset-db:5432/superset",
)

# ---- Guest-token embedding -----------------------------------------------
FEATURE_FLAGS = {
    "EMBEDDED_SUPERSET": True,
    "ENABLE_TEMPLATE_PROCESSING": True,
}
GUEST_TOKEN_JWT_SECRET = os.environ.get(
    "GUEST_TOKEN_JWT_SECRET", "are-guest-jwt-secret-change-in-prod"
)
GUEST_TOKEN_JWT_EXP_SECONDS = 300  # 5-minute guest token lifetime

# ---- CORS — allow the Tauri webview origin and localhost dev server -------
ENABLE_CORS = True
CORS_OPTIONS = {
    "supports_credentials": True,
    "allow_headers": ["*"],
    "resources": {"/*": {"origins": [
        "tauri://localhost",
        "http://localhost:1420",   # Vite dev server
        "http://localhost:3000",
        "http://127.0.0.1:1420",
    ]}},
}

# ---- Cache (Redis) -------------------------------------------------------
from cachelib.redis import RedisCache  # noqa: E402

CACHE_CONFIG = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_DEFAULT_TIMEOUT": 300,
    "CACHE_KEY_PREFIX": "superset_",
    "CACHE_REDIS_URL": os.environ.get("REDIS_URL", "redis://superset-redis:6379/0"),
}
DATA_CACHE_CONFIG = CACHE_CONFIG

# ---- Celery ---------------------------------------------------------------
CELERY_CONFIG = {
    "broker_url": os.environ.get("REDIS_URL", "redis://superset-redis:6379/0"),
    "result_backend": os.environ.get("REDIS_URL", "redis://superset-redis:6379/0"),
    "worker_prefetch_multiplier": 1,
    "task_acks_late": False,
    "beat_schedule": {},
}

# ---- SQL Lab async --------------------------------------------------------
SQLLAB_ASYNC_TIME_LIMIT_SEC = 300
SQLLAB_TIMEOUT = 300
SUPERSET_WEBSERVER_TIMEOUT = 300

# ---- Security: hide irrelevant UI elements in embedded context ------------
# Researchers embedded in ARE don't need top-level nav or standalone login
TALISMAN_ENABLED = False  # Tauri webview sets its own CSP
WTF_CSRF_ENABLED = True
WTF_CSRF_EXEMPT_LIST = ["superset.views.core.log"]

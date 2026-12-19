import os

POLL_INTERVAL_S = int(os.getenv("POLL_INTERVAL_S", "20"))
STALE_AFTER_S = int(os.getenv("STALE_AFTER_S", "180"))
STALE_ENVELOPE_S = int(os.getenv("STALE_ENVELOPE_S", "90"))
POLL_MAX_BACKOFF_S = int(os.getenv("POLL_MAX_BACKOFF_S", "120"))
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",")]

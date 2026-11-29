"""Создание локальных паролей один раз. Запускается до Docker Compose."""

from pathlib import Path
import os
import secrets

target = Path(__file__).resolve().parents[1] / ".env"
if not target.exists():
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        for key in (
            "APP_DB_PASSWORD",
            "OWNER_PASSWORD",
            "ADMIN_PASSWORD",
            "BUYER_PASSWORD",
            "SESSION_SECRET",
        ):
            f.write(f"{key}={secrets.token_urlsafe(28)}\n")
print(
    "Пароли для admin@tirazh.test и buyer@tirazh.test находятся в .env (ADMIN_PASSWORD и BUYER_PASSWORD)."
)

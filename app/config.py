# -*- coding: utf-8 -*-
"""
Настройки сайта.

Аккаунты студентов и преподавателей временно отключены (решение директора).
Вход в админ-панель остаётся — по одному паролю на странице /admin.

Пароль и секреты можно переопределить переменными окружения на хостинге:
    KTTO_ADMIN_PASSWORD  — пароль от /admin
    KTTO_ADMIN_SECRET    — секрет сессии админки
    KTTO_SECRET          — секрет основной сессии
"""

import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_dotenv():
    """Простой загрузчик .env (без внешних зависимостей)."""
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_dotenv()

# Пока False — маршруты личного кабинета, дневника и кабинета преподавателя не создаются.
ACCOUNTS_ENABLED = os.environ.get("KTTO_ACCOUNTS", "0") == "1"

# Временный пароль администратора (сменить после запуска на хостинге!).
ADMIN_PASSWORD = os.environ.get("KTTO_ADMIN_PASSWORD", "Ktto!Temp-2026#R7vQ")

ADMIN_SECRET = os.environ.get("KTTO_ADMIN_SECRET", "ktto-admin-session-2026")
SESSION_SECRET = os.environ.get("KTTO_SECRET", "ktto-session-secret")

# Необязательные уведомления о новых заявках на почту приёмной комиссии.
# Если SMTP не настроен — заявки всё равно сохраняются и видны в /admin.
SMTP_HOST = os.environ.get("KTTO_SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("KTTO_SMTP_PORT", "465"))
SMTP_USER = os.environ.get("KTTO_SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("KTTO_SMTP_PASSWORD", "")
SMTP_TO = os.environ.get("KTTO_SMTP_TO", "")
SMTP_FROM = os.environ.get("KTTO_SMTP_FROM", SMTP_USER)
SMTP_USE_SSL = os.environ.get("KTTO_SMTP_SSL", "1") == "1"

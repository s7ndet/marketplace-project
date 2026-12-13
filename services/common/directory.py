"""Справочник пользователей (таблица users общая для сервисов)."""
from common import db

def user_info(uid: int | None) -> dict | None:
    if uid is None:
        return None
    try:
        with db.connect() as c:
            return c.execute("SELECT id,name,email,phone,role,shop_name FROM users WHERE id=%s", (uid,)).fetchone()
    except Exception:  # noqa: BLE001
        return None

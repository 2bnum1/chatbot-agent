"""从模拟数据文件初始化用户（幂等）。"""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.database.models import User

MOCK_USERS_PATH = Path(__file__).resolve().parents[2] / "data" / "mock_database" / "users.json"


def load_mock_users() -> list[dict]:
    data = json.loads(MOCK_USERS_PATH.read_text(encoding="utf-8"))
    return data["users"]


def seed_mock_users(db: Session) -> int:
    count = 0
    for item in load_mock_users():
        if db.get(User, item["id"]) is None:
            db.add(
                User(
                    id=item["id"],
                    display_name=item["display_name"],
                    role=item["role"],
                    permissions=item["permissions"],
                    api_key=item["api_key"],
                    is_active=True,
                )
            )
            count += 1
    if count:
        db.commit()
    return count

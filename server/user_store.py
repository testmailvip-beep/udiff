"""
UI Diff Tool - 用户管理
基于 SQLite 的用户信息存储与 Session 管理
"""
from typing import Optional, List

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from config import SESSION_SECRET, SESSION_MAX_AGE
import database as db

_serializer = URLSafeTimedSerializer(SESSION_SECRET)


def get_or_create_user(feishu_info: dict) -> dict:
    """根据飞书信息获取或创建用户，返回用户字典"""
    return db.upsert_user(feishu_info)


def get_user(user_id: str) -> Optional[dict]:
    return db.get_user(user_id)


def list_users() -> List[dict]:
    return db.list_users()


# ========== Session 管理 ==========

def create_session_token(user_id: str) -> str:
    return _serializer.dumps({"uid": user_id})


def verify_session_token(token: str) -> Optional[str]:
    """验证 session token，返回 user_id 或 None"""
    try:
        data = _serializer.loads(token, max_age=SESSION_MAX_AGE)
        return data.get("uid")
    except (BadSignature, SignatureExpired):
        return None

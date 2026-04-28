"""
UI Diff Tool - Token 存储管理
基于 SQLite 的 Token/认证信息持久化存储，按 user_id 隔离
"""
from typing import List, Optional
from models import TokenProfile, TokenProfileCreate
import database as db


def list_tokens(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, group_id: Optional[str] = None) -> dict:
    result = db.list_tokens(user_id, page, page_size, keyword=keyword, group_id=group_id)
    result["items"] = [TokenProfile(**item) for item in result["items"]]
    return result


def get_token(id: str, user_id: Optional[str] = None) -> Optional[TokenProfile]:
    row = db.get_token(id, user_id)
    return TokenProfile(**row) if row else None


def create_token(profile: TokenProfileCreate, user_id: Optional[str] = None) -> TokenProfile:
    data = profile.model_dump()
    row = db.create_token(data, user_id)
    return TokenProfile(**row)


def update_token(id: str, profile: TokenProfileCreate, user_id: Optional[str] = None) -> Optional[TokenProfile]:
    data = profile.model_dump()
    row = db.update_token(id, data, user_id)
    return TokenProfile(**row) if row else None


def delete_token(id: str, user_id: Optional[str] = None) -> bool:
    return db.delete_token(id, user_id)


def restore_token(id: str, user_id: Optional[str] = None) -> bool:
    return db.restore_token(id, user_id)


def list_deleted_tokens(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    result = db.list_deleted_tokens(user_id, page, page_size)
    result["items"] = [TokenProfile(**item) for item in result["items"]]
    return result

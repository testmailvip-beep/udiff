"""
Admin configuration management.
Priority: environment variables > local JSON file.
"""
import json
import os

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
ADMIN_FILE = os.path.join(DATA_DIR, "admin.json")


def _load_local_admins() -> list:
    env_admins = os.environ.get("UDIFF_ADMINS", "")
    if env_admins:
        return [a.strip() for a in env_admins.split(",") if a.strip()]
    if os.path.exists(ADMIN_FILE):
        try:
            with open(ADMIN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("admins", [])
        except (json.JSONDecodeError, IOError):
            pass
    return []


def get_admin_list() -> list:
    return _load_local_admins()


def save_admin_list(admins: list):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(ADMIN_FILE, "w", encoding="utf-8") as f:
        json.dump({"admins": admins}, f, ensure_ascii=False, indent=2)


def is_admin(user_name: str = "", email: str = "", user_id: str = "", open_id: str = "") -> bool:
    admins = get_admin_list()
    if not admins:
        return False
    for identifier in [user_name, email, user_id, open_id]:
        if identifier and identifier in admins:
            return True
    return False


def get_feishu_config() -> dict:
    return {}

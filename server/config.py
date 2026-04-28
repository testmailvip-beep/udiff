"""
UI Diff Tool - 配置管理
优先级：环境变量 > JSON 配置文件
"""
import json
import os

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
CONFIG_FILE = os.path.join(DATA_DIR, "feishu_config.json")


def _ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_file_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {}


def get_feishu_config() -> dict:
    """获取飞书配置，优先级：环境变量 > 本地文件"""
    file_cfg = _load_file_config()

    app_id = (
        os.environ.get("FEISHU_APP_ID")
        or file_cfg.get("app_id", "")
    )
    app_secret = (
        os.environ.get("FEISHU_APP_SECRET")
        or file_cfg.get("app_secret", "")
    )
    allowed_tenant_key = (
        os.environ.get("FEISHU_ALLOWED_TENANT_KEY")
        or file_cfg.get("allowed_tenant_key", "")
    )

    return {
        "app_id": app_id,
        "app_secret": app_secret,
        "allowed_tenant_key": allowed_tenant_key,
    }


def save_feishu_config(app_id: str, app_secret: str, allowed_tenant_key: str = ""):
    """将飞书配置保存到文件"""
    _ensure_data_dir()
    existing = _load_file_config()
    cfg = {"app_id": app_id, "app_secret": app_secret}
    if allowed_tenant_key:
        cfg["allowed_tenant_key"] = allowed_tenant_key
    elif existing.get("allowed_tenant_key"):
        cfg["allowed_tenant_key"] = existing["allowed_tenant_key"]
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def is_auth_enabled() -> bool:
    """飞书认证是否已配置启用"""
    cfg = get_feishu_config()
    return bool(cfg["app_id"] and cfg["app_secret"])


_default_secret = os.environ.get("SESSION_SECRET", "")
if not _default_secret:
    import uuid as _uuid
    _default_secret = _uuid.uuid4().hex
    print("[WARNING] SESSION_SECRET 未设置，已生成随机密钥（重启后失效，请设置环境变量）")
SESSION_SECRET = _default_secret
SESSION_MAX_AGE = int(os.environ.get("SESSION_MAX_AGE", 86400 * 30))

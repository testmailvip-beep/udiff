"""
UI Diff Tool - 存储模块（支持 OSS 和本地文件系统）
用于存储对比截图，数据库只存 OSS URL
"""
import os
import time
import uuid
import base64
from typing import Optional

try:
    import oss2
except ImportError:
    oss2 = None


def _get_oss_config() -> dict:
    """获取 OSS 配置（仅从环境变量）"""
    return {
        "endpoint": os.environ.get("OSS_ENDPOINT", ""),
        "bucket": os.environ.get("OSS_BUCKET", ""),
        "access_key_id": os.environ.get("OSS_ACCESS_KEY_ID", ""),
        "access_key_secret": os.environ.get("OSS_ACCESS_KEY_SECRET", ""),
    }


_oss_bucket = None

STORAGE_DIR = os.environ.get(
    "LOCAL_STORAGE_DIR",
    os.path.join(os.path.dirname(__file__), "screenshots")
)


def _is_oss_configured() -> bool:
    cfg = _get_oss_config()
    return bool(cfg["endpoint"] and cfg["bucket"] and cfg["access_key_id"] and cfg["access_key_secret"])


def _local_upload(img_bytes: bytes, filename: str) -> str:
    filepath = os.path.join(STORAGE_DIR, filename)
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "wb") as f:
        f.write(img_bytes)
    return f"/local-screenshots/{filename}"


def _local_download(key: str) -> Optional[bytes]:
    clean_key = key.lstrip("/")
    if clean_key.startswith("local-screenshots/"):
        clean_key = clean_key[len("local-screenshots/"):]
    filepath = os.path.realpath(os.path.join(STORAGE_DIR, clean_key))
    if not filepath.startswith(os.path.realpath(STORAGE_DIR)):
        return None
    if os.path.exists(filepath):
        with open(filepath, "rb") as f:
            return f.read()
    return None


def _get_public_endpoint(endpoint: str) -> str:
    """将内网 endpoint 转换为公网 endpoint（去掉 -internal）"""
    return endpoint.replace("-internal", "")


def _get_bucket():
    """获取 OSS Bucket 对象（单例）"""
    global _oss_bucket
    if _oss_bucket is not None:
        return _oss_bucket

    if oss2 is None:
        raise RuntimeError("oss2 未安装，请运行: pip install oss2")

    cfg = _get_oss_config()
    auth = oss2.Auth(cfg["access_key_id"], cfg["access_key_secret"])
    _oss_bucket = oss2.Bucket(auth, cfg["endpoint"], cfg["bucket"])
    return _oss_bucket


def upload_screenshot(base64_data: str, prefix: str = "screenshots") -> str:
    """
    上传截图到 OSS，返回公开访问 URL
    base64_data: 图片的 base64 编码（不含 data:image/xxx;base64, 前缀）
    prefix: OSS 存储路径前缀
    """
    if not base64_data:
        return ""

    # 尝试识别图片类型
    import io
    try:
        img_data = base64.b64decode(base64_data[:100] + "==")
        if img_data.startswith(b'\xff\xd8'):
            ext = "jpg"
        elif img_data.startswith(b'\x89PNG'):
            ext = "png"
        elif img_data.startswith(b'GIF'):
            ext = "gif"
        else:
            ext = "png"
    except Exception:
        ext = "png"

    # 生成唯一文件名
    timestamp = int(time.time() * 1000)
    random_id = uuid.uuid4().hex[:8]
    filename = f"{prefix}/{timestamp}_{random_id}.{ext}"

    # 解码并上传
    try:
        img_bytes = base64.b64decode(base64_data)

        if not _is_oss_configured():
            url = _local_upload(img_bytes, filename)
            print(f"[Local] 保存成功: {filename}")
            return url

        bucket = _get_bucket()
        bucket.put_object(filename, img_bytes)

        cfg = _get_oss_config()
        public_ep = _get_public_endpoint(cfg["endpoint"])
        url = f"https://{cfg['bucket']}.{public_ep}/{filename}"
        print(f"[OSS] 上传成功: {filename} -> {url}")
        return url
    except Exception as e:
        import traceback
        print(f"[OSS] 上传失败: {filename} - {e}")
        traceback.print_exc()
        return ""


def upload_screenshot_from_file(file_path: str, prefix: str = "screenshots") -> str:
    """上传本地文件到 OSS"""
    if not os.path.exists(file_path):
        return ""

    ext = os.path.splitext(file_path)[1].lower().lstrip('.')
    if ext not in ['jpg', 'jpeg', 'png', 'gif', 'webp']:
        ext = "png"

    timestamp = int(time.time() * 1000)
    random_id = uuid.uuid4().hex[:8]
    filename = f"{prefix}/{timestamp}_{random_id}.{ext}"

    if not _is_oss_configured():
        with open(file_path, "rb") as f:
            return _local_upload(f.read(), filename)

    try:
        bucket = _get_bucket()
        bucket.put_object_from_file(filename, file_path)

        cfg = _get_oss_config()
        public_ep = _get_public_endpoint(cfg["endpoint"])
        return f"https://{cfg['bucket']}.{public_ep}/{filename}"
    except Exception as e:
        print(f"[OSS] 上传失败: {e}")
        return ""


def get_public_url(oss_key: str) -> str:
    """将 OSS key 转换为公开访问 URL"""
    if not oss_key:
        return ""
    if oss_key.startswith("http") or oss_key.startswith("/local-screenshots/"):
        return oss_key
    if not _is_oss_configured():
        return oss_key

    cfg = _get_oss_config()
    public_ep = _get_public_endpoint(cfg["endpoint"])
    return f"https://{cfg['bucket']}.{public_ep}/{oss_key}"


def extract_oss_key(url: str) -> Optional[str]:
    """从 OSS URL 中提取 object key，如 screenshots/xxx.png
    支持带查询参数的签名 URL (e.g., ?Expires=xxx&Signature=xxx)
    """
    if not url:
        print(f"[OSS extract_oss_key] url 为空")
        return None
    if not url.startswith("http"):
        print(f"[OSS extract_oss_key] url 不是 http 开头，当作 key 直接返回: {url}")
        return url
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        # Only use path, ignore query params (handles signed URLs)
        key = parsed.path.lstrip("/")
        print(f"[OSS extract_oss_key] url={url} -> key={key}")
        return key if key else None
    except Exception as e:
        print(f"[OSS extract_oss_key] 解析失败: url={url}, error={e}")
        return None


def download_object(oss_key: str) -> Optional[bytes]:
    """从 OSS 或本地下载对象"""
    if not oss_key:
        print(f"[Storage] key 为空，跳过")
        return None
    if not _is_oss_configured():
        return _local_download(oss_key)
    try:
        print(f"[OSS download] 开始下载: key={oss_key}")
        bucket = _get_bucket()
        result = bucket.get_object(oss_key)
        data = result.read()
        print(f"[OSS download] 下载成功: key={oss_key}, size={len(data)} bytes")
        return data
    except Exception as e:
        import traceback
        print(f"[OSS download] 下载失败: key={oss_key}, error={e}")
        traceback.print_exc()
        return None


def check_oss_health() -> dict:
    """检查存储连接状态"""
    if not _is_oss_configured():
        os.makedirs(STORAGE_DIR, exist_ok=True)
        return {
            "mode": "local",
            "storage_dir": STORAGE_DIR,
            "status": "正常",
        }
    info = {"mode": "oss", "oss2_installed": oss2 is not None}
    cfg = _get_oss_config()
    info["endpoint"] = cfg["endpoint"]
    info["bucket"] = cfg["bucket"]
    info["public_endpoint"] = _get_public_endpoint(cfg["endpoint"])
    info["has_access_key"] = bool(cfg.get("access_key_id"))

    if oss2 is None:
        info["status"] = "ERROR: oss2 未安装"
        return info

    try:
        bucket = _get_bucket()
        exists = bucket.object_exists("__health_check_nonexistent__")
        info["connection"] = "OK"
        info["status"] = "正常"
    except Exception as e:
        info["connection"] = "FAILED"
        info["status"] = f"连接失败: {e}"
    return info

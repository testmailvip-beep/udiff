"""Tests for oss_store.py - OSS key extraction and URL generation."""
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oss_store import extract_oss_key, get_public_url


# ---------- extract_oss_key ----------

def test_extract_oss_key_normal_url():
    url = "https://udiff-pic.oss-cn-shanghai.aliyuncs.com/screenshots/123_abc.png"
    key = extract_oss_key(url)
    assert key == "screenshots/123_abc.png"


def test_extract_oss_key_signed_url():
    url = (
        "https://udiff-pic.oss-cn-shanghai.aliyuncs.com/screenshots/123_abc.png"
        "?Expires=1700000000&OSSAccessKeyId=LTAI&Signature=abc123%3D"
    )
    key = extract_oss_key(url)
    assert key == "screenshots/123_abc.png"


def test_extract_oss_key_empty():
    assert extract_oss_key("") is None
    assert extract_oss_key(None) is None


def test_extract_oss_key_non_http_treated_as_key():
    raw_key = "screenshots/some_image.png"
    assert extract_oss_key(raw_key) == raw_key


# ---------- get_public_url ----------

def test_get_public_url_with_oss_key(monkeypatch):
    """When given an OSS key, build a public URL from config."""
    monkeypatch.setenv("OSS_ENDPOINT", "oss-cn-shanghai-internal.aliyuncs.com")
    monkeypatch.setenv("OSS_BUCKET", "udiff-pic")
    monkeypatch.setenv("OSS_ACCESS_KEY_ID", "")
    monkeypatch.setenv("OSS_ACCESS_KEY_SECRET", "")

    # Reset cached config by patching _get_oss_config directly
    import oss_store as _mod
    monkeypatch.setattr(_mod, "_get_oss_config", lambda: {
        "endpoint": "oss-cn-shanghai-internal.aliyuncs.com",
        "bucket": "udiff-pic",
        "access_key_id": "",
        "access_key_secret": "",
    })

    url = get_public_url("screenshots/123.png")
    assert url == "https://udiff-pic.oss-cn-shanghai.aliyuncs.com/screenshots/123.png"


def test_get_public_url_full_url_returns_as_is():
    """When already a full URL, return unchanged."""
    full = "https://udiff-pic.oss-cn-shanghai.aliyuncs.com/screenshots/123.png"
    assert get_public_url(full) == full


def test_get_public_url_empty():
    assert get_public_url("") == ""

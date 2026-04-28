"""Tests for models.py - Pydantic data model validation."""
import pytest
from pydantic import ValidationError

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import (
    CompareRequest,
    PageConfig,
    ViewportConfig,
    ScheduledTask,
    InspectionTask,
    TokenProfile,
    IgnoreRegion,
)


# ---------- CompareRequest ----------

def test_compare_request_valid_threshold():
    req = CompareRequest(
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
        threshold=0.5,
    )
    assert req.threshold == 0.5


def test_compare_request_threshold_zero_and_one():
    req0 = CompareRequest(
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
        threshold=0.0,
    )
    assert req0.threshold == 0.0

    req1 = CompareRequest(
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
        threshold=1.0,
    )
    assert req1.threshold == 1.0


def test_compare_request_invalid_threshold_too_high():
    with pytest.raises(ValidationError):
        CompareRequest(
            page_a=PageConfig(url="https://a.com"),
            page_b=PageConfig(url="https://b.com"),
            threshold=1.5,
        )


def test_compare_request_invalid_threshold_negative():
    with pytest.raises(ValidationError):
        CompareRequest(
            page_a=PageConfig(url="https://a.com"),
            page_b=PageConfig(url="https://b.com"),
            threshold=-0.1,
        )


# ---------- PageConfig ----------

def test_page_config_with_token_id():
    pc = PageConfig(url="https://example.com", token_id="tok-123")
    assert pc.token_id == "tok-123"
    assert pc.url == "https://example.com"


def test_page_config_without_token_id():
    pc = PageConfig(url="https://example.com")
    assert pc.token_id is None


# ---------- ViewportConfig ----------

def test_viewport_config_defaults():
    vc = ViewportConfig()
    assert vc.width == 1920
    assert vc.height == 1080
    assert vc.device_scale_factor == 1.0


def test_viewport_config_custom():
    vc = ViewportConfig(width=1280, height=720, device_scale_factor=2.0)
    assert vc.width == 1280
    assert vc.height == 720
    assert vc.device_scale_factor == 2.0


# ---------- ScheduledTask ----------

def test_scheduled_task_creation():
    task = ScheduledTask(
        name="Daily check",
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
    )
    assert task.name == "Daily check"
    assert task.enabled is True
    assert task.interval_minutes == 60
    assert task.threshold == 0.1
    assert task.id  # auto-generated, non-empty


def test_scheduled_task_id_coercion():
    task = ScheduledTask(
        id=12345,
        name="Test",
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
    )
    assert task.id == "12345"
    assert isinstance(task.id, str)


# ---------- InspectionTask ----------

def test_inspection_task_creation():
    task = InspectionTask(
        name="Homepage patrol",
        page=PageConfig(url="https://example.com"),
    )
    assert task.name == "Homepage patrol"
    assert task.enabled is True
    assert task.last_screenshot is None
    assert task.id  # auto-generated


def test_inspection_task_defaults():
    task = InspectionTask(
        name="Test",
        page=PageConfig(url="https://example.com"),
    )
    assert task.full_page is True
    assert task.scroll_before_capture is False
    assert task.wait_after_load == 5000
    assert task.is_deleted is False


# ---------- TokenProfile ----------

def test_token_profile_id_coercion_int_to_str():
    tp = TokenProfile(id=42, name="My Token")
    assert tp.id == "42"
    assert isinstance(tp.id, str)


def test_token_profile_id_auto_generated():
    tp = TokenProfile(name="Auto ID")
    assert isinstance(tp.id, str)
    assert len(tp.id) == 8


# ---------- IgnoreRegion ----------

def test_ignore_region_creation():
    region = IgnoreRegion(x=10, y=20, width=100, height=50)
    assert region.x == 10
    assert region.y == 20
    assert region.width == 100
    assert region.height == 50
    assert region.label is None


def test_ignore_region_with_label():
    region = IgnoreRegion(x=0, y=0, width=50, height=50, label="timestamp")
    assert region.label == "timestamp"


def test_compare_request_with_ignore_regions():
    req = CompareRequest(
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
        ignore_regions=[
            IgnoreRegion(x=10, y=20, width=100, height=50),
            IgnoreRegion(x=200, y=300, width=50, height=25, label="ad"),
        ],
    )
    assert len(req.ignore_regions) == 2
    assert req.ignore_regions[0].x == 10
    assert req.ignore_regions[1].label == "ad"


def test_compare_request_default_ignore_regions():
    req = CompareRequest(
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
    )
    assert req.ignore_regions == []


def test_scheduled_task_with_ignore_regions():
    task = ScheduledTask(
        name="Test",
        page_a=PageConfig(url="https://a.com"),
        page_b=PageConfig(url="https://b.com"),
        ignore_regions=[IgnoreRegion(x=0, y=0, width=100, height=100)],
    )
    assert len(task.ignore_regions) == 1


def test_inspection_task_with_ignore_regions():
    task = InspectionTask(
        name="Test",
        page=PageConfig(url="https://example.com"),
        ignore_regions=[IgnoreRegion(x=5, y=5, width=10, height=10)],
    )
    assert len(task.ignore_regions) == 1
    assert task.ignore_regions[0].x == 5

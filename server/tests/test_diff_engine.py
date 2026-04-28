"""Tests for diff_engine.py - image comparison and base64 roundtrip."""
import io
import sys
import os
import types
import pytest

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Stub out heavy / unavailable transitive imports before loading diff_engine
for _mod_name in ("playwright", "playwright.async_api", "token_store"):
    if _mod_name not in sys.modules:
        _stub = types.ModuleType(_mod_name)
        # playwright.async_api needs specific names
        if _mod_name == "playwright.async_api":
            _stub.async_playwright = None
            _stub.Page = None
            _stub.BrowserContext = None
        sys.modules[_mod_name] = _stub

from diff_engine import compare_images, image_to_base64, base64_to_image


def make_image(color, size=(100, 100)):
    """Create a solid-color PNG image as bytes."""
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------- compare_images ----------

def test_compare_identical_images():
    img = make_image((120, 120, 120))
    diff_bytes, similarity, diff_px, total_px = compare_images(img, img)
    assert similarity >= 99.0, f"Identical images should be ~100% similar, got {similarity}"
    assert diff_px == 0


def test_compare_completely_different_images():
    img_a = make_image((0, 0, 0))       # black
    img_b = make_image((255, 255, 255))  # white
    diff_bytes, similarity, diff_px, total_px = compare_images(img_a, img_b)
    assert similarity < 50.0, f"Black vs white should be low similarity, got {similarity}"
    assert diff_px > 0
    assert total_px == 100 * 100


def test_compare_small_pixel_changes():
    """A small region of difference should be detected."""
    # Create image A: solid blue
    img_a_pil = Image.new("RGB", (100, 100), (0, 0, 255))
    # Create image B: same but with a 10x10 red patch in center
    img_b_pil = Image.new("RGB", (100, 100), (0, 0, 255))
    for x in range(45, 55):
        for y in range(45, 55):
            img_b_pil.putpixel((x, y), (255, 0, 0))

    buf_a = io.BytesIO()
    img_a_pil.save(buf_a, format="PNG")
    buf_b = io.BytesIO()
    img_b_pil.save(buf_b, format="PNG")

    diff_bytes, similarity, diff_px, total_px = compare_images(
        buf_a.getvalue(), buf_b.getvalue()
    )
    # Should detect some difference but still be mostly similar
    assert similarity < 100.0, "Should detect the red patch"
    assert similarity > 50.0, "Most of the image is still identical"


def test_compare_returns_valid_png():
    """The diff image output should be a valid PNG."""
    img_a = make_image((200, 0, 0))
    img_b = make_image((0, 200, 0))
    diff_bytes, *_ = compare_images(img_a, img_b)
    # PNG magic bytes
    assert diff_bytes[:4] == b"\x89PNG"


# ---------- base64 roundtrip ----------

def test_image_to_base64_roundtrip():
    original = make_image((42, 128, 200))
    b64 = image_to_base64(original)
    restored = base64_to_image(b64)
    assert restored == original


def test_base64_to_image_returns_bytes():
    original = make_image((10, 20, 30))
    b64 = image_to_base64(original)
    result = base64_to_image(b64)
    assert isinstance(result, bytes)
    assert len(result) > 0


# ---------- ignore_regions ----------

def test_compare_with_ignore_regions_masks_diff():
    """Differences inside an ignore region should not count as diff pixels."""
    # Image A: solid blue
    img_a_pil = Image.new("RGB", (100, 100), (0, 0, 255))
    # Image B: blue with a red 20x20 patch at (10, 10)
    img_b_pil = Image.new("RGB", (100, 100), (0, 0, 255))
    for x in range(10, 30):
        for y in range(10, 30):
            img_b_pil.putpixel((x, y), (255, 0, 0))

    buf_a = io.BytesIO(); img_a_pil.save(buf_a, format="PNG")
    buf_b = io.BytesIO(); img_b_pil.save(buf_b, format="PNG")

    # Without ignore_regions: should detect diff
    _, sim_no_ignore, diff_px_no, _ = compare_images(buf_a.getvalue(), buf_b.getvalue())
    assert diff_px_no > 0, "Should detect the red patch without ignore"

    # With ignore_regions covering the red patch: diff should be eliminated
    ignore = [{'x': 10, 'y': 10, 'width': 20, 'height': 20}]
    _, sim_with_ignore, diff_px_with, _ = compare_images(
        buf_a.getvalue(), buf_b.getvalue(), ignore_regions=ignore
    )
    assert diff_px_with < diff_px_no, "Ignore region should reduce diff pixels"
    assert sim_with_ignore > sim_no_ignore, "Similarity should increase with ignore region"


def test_compare_with_empty_ignore_regions():
    """Empty ignore_regions should behave the same as None."""
    img = make_image((100, 100, 100))
    _, sim_none, dp_none, _ = compare_images(img, img, ignore_regions=None)
    _, sim_empty, dp_empty, _ = compare_images(img, img, ignore_regions=[])
    assert sim_none == sim_empty
    assert dp_none == dp_empty


def test_compare_ignore_region_out_of_bounds():
    """An ignore region that extends beyond the image should be clamped, not crash."""
    img_a = make_image((0, 0, 0))
    img_b = make_image((255, 255, 255))
    # Region way outside image bounds
    ignore = [{'x': -50, 'y': -50, 'width': 300, 'height': 300}]
    _, sim, diff_px, total_px = compare_images(img_a, img_b, ignore_regions=ignore)
    # The entire image should be ignored, so no diff
    assert diff_px == 0, "All pixels should be masked by the oversized ignore region"


# ---------- SSIM weight edge cases ----------

def test_compare_identical_images_weight():
    """For identical images, pixel_ratio=0 and ssim_score>0.95, so w=0.6."""
    img = make_image((128, 128, 128))
    _, similarity, diff_px, total_px = compare_images(img, img)
    assert diff_px == 0
    assert similarity >= 99.0


def test_compare_very_different_images_weight():
    """For very different images, pixel_ratio should be high, w clamped to 0.2."""
    img_a = make_image((0, 0, 0), size=(200, 200))
    img_b = make_image((255, 255, 255), size=(200, 200))
    _, similarity, diff_px, total_px = compare_images(img_a, img_b)
    assert diff_px > 0
    assert total_px == 200 * 200
    # With high pixel_ratio and low SSIM, similarity should be very low
    assert similarity < 30.0

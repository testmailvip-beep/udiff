"""
Image comparison module for UI screenshot regression testing.

Provides SSIM + pixel-level hybrid comparison with configurable thresholds.
Extracted from diff_engine.py for independent testability and maintainability.
"""

import io
import base64
from dataclasses import dataclass
from typing import Tuple, List, Optional

import cv2
import numpy as np
from PIL import Image


@dataclass
class DiffConfig:
    """Configuration for image comparison thresholds and behavior."""
    pixel_sensitivity: float = 0.02
    ssim_threshold: float = 0.85
    ssim_severe_threshold: float = 0.5
    max_ssim_pixels: int = 4_000_000
    max_pixel_diff_pixels: int = 8_000_000
    aa_color_threshold: float = 30.0


_DEFAULT_CONFIG = DiffConfig()

# Re-export constants for backward compatibility
PIXEL_SENSITIVITY = _DEFAULT_CONFIG.pixel_sensitivity
SSIM_THRESHOLD = _DEFAULT_CONFIG.ssim_threshold
SSIM_SEVERE_THRESHOLD = _DEFAULT_CONFIG.ssim_severe_threshold
MAX_SSIM_PIXELS = _DEFAULT_CONFIG.max_ssim_pixels


def _normalize_images(img_a: Image.Image, img_b: Image.Image) -> Tuple[Image.Image, Image.Image]:
    """Resize two images to the same size, padding with white."""
    max_w = max(img_a.width, img_b.width)
    max_h = max(img_a.height, img_b.height)

    def pad_image(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
        if img.width == target_w and img.height == target_h:
            return img
        new_img = Image.new("RGBA", (target_w, target_h), (255, 255, 255, 255))
        new_img.paste(img, (0, 0))
        return new_img

    return pad_image(img_a, max_w, max_h), pad_image(img_b, max_w, max_h)


def _filter_antialiasing(gray_a: np.ndarray, gray_b: np.ndarray,
                         diff_mask: np.ndarray, euclidean_diff: np.ndarray,
                         edge_threshold: int = 30,
                         aa_color_threshold: float = 30.0) -> np.ndarray:
    """Remove antialiasing noise while preserving real UI changes.

    Only filters pixels that are BOTH on edges AND have small color differences.
    Large color differences on edges (e.g. text change, border color change) are preserved.

    Fixes from previous implementation:
    - Uses separate dx/dy Sobel gradients instead of mixed partial derivative (dx=1,dy=1)
    - Uses float32 instead of float64 to reduce memory usage
    - Only removes small-magnitude edge differences, not all edge differences
    """
    def edge_magnitude(gray: np.ndarray) -> np.ndarray:
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        return np.sqrt(gx * gx + gy * gy)

    edge_mask = (edge_magnitude(gray_a) > edge_threshold) | \
                (edge_magnitude(gray_b) > edge_threshold)
    # Only filter differences that are small AND on edges
    small_diff = euclidean_diff < aa_color_threshold
    antialiased = diff_mask & edge_mask & small_diff
    return diff_mask & ~antialiased


def _compute_ssim_map(gray_a: np.ndarray, gray_b: np.ndarray) -> Tuple[float, np.ndarray]:
    """Compute SSIM score and per-pixel SSIM map using Gaussian-weighted statistics.

    Implementation follows Wang et al. (2004) with standard parameters:
    - C1 = (0.01 * 255)^2, C2 = (0.03 * 255)^2
    - Gaussian window sigma = 1.5
    """
    min_dim = min(gray_a.shape[0], gray_a.shape[1])
    win_size = min(11, min_dim if min_dim % 2 == 1 else min_dim - 1)
    if win_size < 3:
        return 1.0, np.ones_like(gray_a, dtype=np.float32)

    C1 = (0.01 * 255) ** 2
    C2 = (0.03 * 255) ** 2

    a = gray_a.astype(np.float32)
    b = gray_b.astype(np.float32)

    ksize = (win_size, win_size)
    sigma = 1.5

    mu_a = cv2.GaussianBlur(a, ksize, sigma)
    mu_b = cv2.GaussianBlur(b, ksize, sigma)

    mu_a_sq = mu_a * mu_a
    mu_b_sq = mu_b * mu_b
    mu_ab = mu_a * mu_b

    sigma_a_sq = cv2.GaussianBlur(a * a, ksize, sigma) - mu_a_sq
    sigma_b_sq = cv2.GaussianBlur(b * b, ksize, sigma) - mu_b_sq
    sigma_ab = cv2.GaussianBlur(a * b, ksize, sigma) - mu_ab

    sigma_a_sq = np.maximum(sigma_a_sq, 0.0)
    sigma_b_sq = np.maximum(sigma_b_sq, 0.0)

    numerator = (2.0 * mu_ab + C1) * (2.0 * sigma_ab + C2)
    denominator = (mu_a_sq + mu_b_sq + C1) * (sigma_a_sq + sigma_b_sq + C2)

    ssim_map = numerator / denominator
    return float(np.mean(ssim_map)), ssim_map


def _compute_adaptive_weight(ssim_score: float, pixel_ratio: float) -> float:
    """Compute smooth adaptive weight for SSIM vs pixel similarity blending.

    Returns w where: similarity = w * ssim_pct + (1-w) * pixel_similarity
    Higher w means trusting SSIM more.

    Uses sigmoid for continuity (no threshold jitter):
    - High SSIM (>0.9) -> trust SSIM more (w ~ 0.6)
    - Low SSIM (<0.5) -> trust pixel diff more (w ~ 0.3)
    - High pixel_ratio -> trust pixel diff more (w decreases)
    """
    # Sigmoid-based SSIM weight: higher SSIM -> trust SSIM more
    w_ssim = 0.3 + 0.3 / (1.0 + np.exp(-15.0 * (ssim_score - 0.75)))
    # Pixel ratio damping: more pixel differences -> trust pixel diff more
    w_damping = max(0.0, 1.0 - pixel_ratio * 8.0)
    w = 0.2 + (w_ssim - 0.2) * w_damping
    return float(np.clip(w, 0.2, 0.6))


def _apply_ignore_regions(img_a: np.ndarray, img_b: np.ndarray,
                          ignore_regions: Optional[list]) -> Tuple[np.ndarray, np.ndarray]:
    """Neutralize ignore regions BEFORE diff computation.

    Copies img_b pixels into img_a for ignore regions, so these areas
    produce zero difference. This prevents:
    - Morphological dilation from leaking ignore-region differences outward
    - SSIM global score being polluted by ignored areas
    """
    if not ignore_regions:
        return img_a, img_b
    img_a = img_a.copy()
    h, w = img_a.shape[:2]
    for region in ignore_regions:
        x, y = region.get('x', 0), region.get('y', 0)
        rw, rh = region.get('width', 0), region.get('height', 0)
        x1, y1 = max(0, x), max(0, y)
        x2, y2 = min(w, x + rw), min(h, y + rh)
        if x2 > x1 and y2 > y1:
            img_a[y1:y2, x1:x2] = img_b[y1:y2, x1:x2]
    return img_a, img_b


def _compute_diff(img_a_bytes: bytes, img_b_bytes: bytes,
                  pixel_sensitivity: float = PIXEL_SENSITIVITY,
                  ignore_regions: Optional[list] = None,
                  config: Optional[DiffConfig] = None) -> Tuple[bytes, float, int, int]:
    """Unified SSIM + pixel-level hybrid comparison algorithm.

    Pipeline:
    1. Decode & normalize images
    2. Apply ignore regions (early, before any diff computation)
    3. Pixel-level difference detection (RGB Euclidean distance)
    4. Antialiasing noise filtering (gradient magnitude + color threshold)
    5. SSIM structural similarity analysis
    6. Fusion: (pixel_diff AND ssim_diff) OR ssim_severe OR high_color_diff
    7. Morphological denoising + connected component filtering
    8. Adaptive weighted scoring (smooth sigmoid)

    Returns: (diff_image_bytes, similarity, diff_pixels, total_pixels)
    """
    cfg = config or _DEFAULT_CONFIG

    # ===== Decode images =====
    nparr_a = np.frombuffer(img_a_bytes, np.uint8)
    nparr_b = np.frombuffer(img_b_bytes, np.uint8)

    img_a = cv2.imdecode(nparr_a, cv2.IMREAD_UNCHANGED)
    img_b = cv2.imdecode(nparr_b, cv2.IMREAD_UNCHANGED)

    if img_a is None or img_b is None:
        pil_a = Image.open(io.BytesIO(img_a_bytes)).convert("RGB")
        pil_b = Image.open(io.BytesIO(img_b_bytes)).convert("RGB")
        pil_a, pil_b = _normalize_images(pil_a, pil_b)
        img_a = cv2.cvtColor(np.array(pil_a), cv2.COLOR_RGB2BGR)
        img_b = cv2.cvtColor(np.array(pil_b), cv2.COLOR_RGB2BGR)
    else:
        if len(img_a.shape) == 3 and img_a.shape[2] == 4:
            img_a = cv2.cvtColor(img_a, cv2.COLOR_BGRA2BGR)
        if len(img_b.shape) == 3 and img_b.shape[2] == 4:
            img_b = cv2.cvtColor(img_b, cv2.COLOR_BGRA2BGR)

        h = max(img_a.shape[0], img_b.shape[0])
        w = max(img_a.shape[1], img_b.shape[1])

        if img_a.shape[:2] != (h, w):
            edge_color = img_a[-1, :].mean(axis=0).astype(img_a.dtype)
            padded = np.full((h, w, 3), edge_color, dtype=img_a.dtype)
            padded[:img_a.shape[0], :img_a.shape[1]] = img_a
            img_a = padded

        if img_b.shape[:2] != (h, w):
            edge_color = img_b[-1, :].mean(axis=0).astype(img_b.dtype)
            padded = np.full((h, w, 3), edge_color, dtype=img_b.dtype)
            padded[:img_b.shape[0], :img_b.shape[1]] = img_b
            img_b = padded

    # ===== Apply ignore regions EARLY (before any diff computation) =====
    img_a, img_b = _apply_ignore_regions(img_a, img_b, ignore_regions)

    # ===== Grayscale =====
    gray_a = cv2.cvtColor(img_a, cv2.COLOR_BGR2GRAY)
    gray_b = cv2.cvtColor(img_b, cv2.COLOR_BGR2GRAY)

    area = gray_a.shape[0] * gray_a.shape[1]

    # ===== Memory protection: downsample for computation if too large =====
    compute_a, compute_b = img_a, img_b
    compute_gray_a, compute_gray_b = gray_a, gray_b
    diff_scale = 1.0
    if area > cfg.max_pixel_diff_pixels:
        diff_scale = (cfg.max_pixel_diff_pixels / area) ** 0.5
        ch = max(11, int(img_a.shape[0] * diff_scale))
        cw = max(11, int(img_a.shape[1] * diff_scale))
        compute_a = cv2.resize(img_a, (cw, ch), interpolation=cv2.INTER_AREA)
        compute_b = cv2.resize(img_b, (cw, ch), interpolation=cv2.INTER_AREA)
        compute_gray_a = cv2.resize(gray_a, (cw, ch), interpolation=cv2.INTER_AREA)
        compute_gray_b = cv2.resize(gray_b, (cw, ch), interpolation=cv2.INTER_AREA)
        print(f"[Diff] Large image ({area}px), downsampled to {cw}x{ch} for diff computation")

    # ===== Pixel-level difference (RGB Euclidean distance) =====
    diff_raw = cv2.absdiff(compute_a.astype(np.float32), compute_b.astype(np.float32))
    euclidean_diff = np.sqrt(np.sum(diff_raw ** 2, axis=2))
    del diff_raw  # free memory early
    sensitivity_value = pixel_sensitivity * 255 * np.sqrt(3)
    pixel_diff_mask = euclidean_diff > sensitivity_value

    # ===== Antialiasing filter (fixed: proper gradient + small-diff-only) =====
    pixel_diff_mask = _filter_antialiasing(
        compute_gray_a, compute_gray_b, pixel_diff_mask, euclidean_diff,
        aa_color_threshold=cfg.aa_color_threshold)

    # ===== SSIM =====
    compute_area = compute_gray_a.shape[0] * compute_gray_a.shape[1]
    if compute_area > cfg.max_ssim_pixels:
        scale = (cfg.max_ssim_pixels / compute_area) ** 0.5
        small_h = max(11, int(compute_gray_a.shape[0] * scale))
        small_w = max(11, int(compute_gray_a.shape[1] * scale))
        small_a = cv2.resize(compute_gray_a, (small_w, small_h), interpolation=cv2.INTER_AREA)
        small_b = cv2.resize(compute_gray_b, (small_w, small_h), interpolation=cv2.INTER_AREA)
        ssim_score, ssim_map_small = _compute_ssim_map(small_a, small_b)
        ssim_map = cv2.resize(ssim_map_small, (compute_gray_a.shape[1], compute_gray_a.shape[0]),
                              interpolation=cv2.INTER_LINEAR)
    else:
        ssim_score, ssim_map = _compute_ssim_map(compute_gray_a, compute_gray_b)

    ssim_diff_mask = ssim_map < cfg.ssim_threshold
    ssim_severe_mask = ssim_map < cfg.ssim_severe_threshold

    # ===== Fusion =====
    # High color difference bypass: preserve differences with large color change
    # even if grayscale SSIM doesn't flag them (fixes equal-luminance hue changes)
    high_color_diff = euclidean_diff > (sensitivity_value * 3)
    combined_mask = (pixel_diff_mask & ssim_diff_mask) | ssim_severe_mask | (pixel_diff_mask & high_color_diff)
    del euclidean_diff  # free memory

    # ===== Upscale masks if images were downsampled =====
    if diff_scale < 1.0:
        orig_size = (img_a.shape[1], img_a.shape[0])
        mask_resized = cv2.resize(
            combined_mask.astype(np.uint8) * 255, orig_size,
            interpolation=cv2.INTER_NEAREST)
        combined_mask = mask_resized > 0
        severe_resized = cv2.resize(
            ssim_severe_mask.astype(np.uint8) * 255, orig_size,
            interpolation=cv2.INTER_NEAREST)
        ssim_severe_mask = severe_resized > 0

    # ===== Adaptive morphological denoising =====
    mask_u8 = combined_mask.astype(np.uint8) * 255
    morph_scale = max(1, min(img_a.shape[0], img_a.shape[1]) // 500)
    erode_size = max(3, morph_scale + 1)
    dilate_size = max(3, morph_scale * 2 + 1)
    kernel_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (erode_size, erode_size))
    kernel_dilate = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_size, dilate_size))
    mask_u8 = cv2.erode(mask_u8, kernel_erode, iterations=1)
    mask_u8 = cv2.dilate(mask_u8, kernel_dilate, iterations=1)

    # ===== Connected component area filtering (relaxed for small UI elements) =====
    total_pixels = mask_u8.size
    min_area = max(5, total_pixels // 500000)
    contours_filter, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for cnt in contours_filter:
        if cv2.contourArea(cnt) < min_area:
            cv2.drawContours(mask_u8, [cnt], -1, 0, -1)

    final_mask = mask_u8 > 0

    # ===== Statistics =====
    diff_pixels = int(np.sum(final_mask))
    pixel_similarity = (1.0 - diff_pixels / total_pixels) * 100.0 if total_pixels > 0 else 100.0
    ssim_pct = max(0.0, ssim_score) * 100.0

    pixel_ratio = diff_pixels / total_pixels if total_pixels > 0 else 0
    w = _compute_adaptive_weight(ssim_score, pixel_ratio)
    similarity = round(w * ssim_pct + (1.0 - w) * pixel_similarity, 2)

    print(f"[Diff] ssim={ssim_pct:.2f}% (weight={w}), pixel={pixel_similarity:.2f}%, blended={similarity}%, diff_pixels={diff_pixels}/{total_pixels}, pixel_ratio={pixel_ratio:.4f}, w={w}")

    # ===== Diff visualization =====
    gray_vis = cv2.cvtColor(img_a, cv2.COLOR_BGR2GRAY)
    diff_img = cv2.cvtColor(gray_vis, cv2.COLOR_GRAY2BGR)

    mild_mask = final_mask & ~ssim_severe_mask
    severe_vis = final_mask & ssim_severe_mask

    diff_img[mild_mask] = [0, 140, 255]     # Orange: moderate difference
    diff_img[severe_vis] = [0, 50, 255]     # Red: severe difference

    contours, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for cnt in contours:
        if cv2.contourArea(cnt) > 100:
            x, y, cw, ch = cv2.boundingRect(cnt)
            pad = 3
            cv2.rectangle(diff_img,
                          (max(0, x - pad), max(0, y - pad)),
                          (min(diff_img.shape[1] - 1, x + cw + pad),
                           min(diff_img.shape[0] - 1, y + ch + pad)),
                          (0, 0, 255), 1)

    _, buf = cv2.imencode('.png', diff_img)
    diff_bytes = buf.tobytes()

    return diff_bytes, similarity, diff_pixels, total_pixels


def compare_images(
    img_a_bytes: bytes,
    img_b_bytes: bytes,
    pixel_sensitivity: float = PIXEL_SENSITIVITY,
    ignore_regions: Optional[list] = None,
    config: Optional[DiffConfig] = None,
) -> Tuple[bytes, float, int, int]:
    """Compare two images and generate a diff visualization.

    Unified pipeline: always uses SSIM + pixel-level hybrid comparison
    regardless of image format. Falls back to PIL for decoding if needed,
    but runs the same algorithm.

    Returns: (diff_image_bytes, similarity, diff_pixels, total_pixels)
    """
    try:
        return _compute_diff(img_a_bytes, img_b_bytes, pixel_sensitivity,
                             ignore_regions=ignore_regions, config=config)
    except Exception as e:
        print(f"[Diff] Primary comparison failed, attempting PIL recovery: {e}")
        # Recovery: force PIL decoding, re-encode as PNG, retry with same algorithm
        pil_a = Image.open(io.BytesIO(img_a_bytes)).convert("RGB")
        pil_b = Image.open(io.BytesIO(img_b_bytes)).convert("RGB")
        pil_a, pil_b = _normalize_images(pil_a, pil_b)
        buf_a, buf_b = io.BytesIO(), io.BytesIO()
        pil_a.save(buf_a, format="PNG")
        pil_b.save(buf_b, format="PNG")
        return _compute_diff(buf_a.getvalue(), buf_b.getvalue(), pixel_sensitivity,
                             ignore_regions=ignore_regions, config=config)

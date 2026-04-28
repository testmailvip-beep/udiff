"""
UI Diff Tool - 定时任务调度器
基于 asyncio 的后台定时对比任务管理，数据存储在 SQLite
"""
import asyncio
import random
import time
import traceback
from typing import List, Optional

from models import (
    ScheduledTask, ScheduledTaskCreate, ScheduledRunRecord,
    InspectionTask, InspectionTaskCreate, InspectionRunRecord,
    CompareRequest, PageConfig, ViewportConfig,
)
import os
import diff_engine
import database as db
import user_store
import oss_store
from playwright.async_api import async_playwright

MAX_RUNS_PER_TASK = 20


async def _upload_action_shots(action_shots: list) -> list:
    """Upload action screenshot base64 data to OSS, replace with URLs"""
    if not action_shots:
        return action_shots
    result = []
    for shot in action_shots:
        new_shot = {**shot}
        b64 = shot.get("screenshot", "")
        if b64:
            try:
                url = await asyncio.to_thread(oss_store.upload_screenshot, b64, "action_screenshots")
                if url:
                    new_shot["screenshot_url"] = url
                    new_shot["screenshot"] = ""
            except Exception as e:
                print(f"[Scheduler] Action shot upload failed: {e}")
        result.append(new_shot)
    return result


def _build_task_url(task_type: str, task_id) -> str:
    """构建任务页面链接，task_type 为 scheduled 或 inspection"""
    site_url = os.environ.get("SITE_URL", "").rstrip("/")
    if not site_url:
        return ""
    return f"{site_url}/?tab={task_type}&task={task_id}"

_scheduler_task: Optional[asyncio.Task] = None


def _get_user_open_id(user_id: Optional[str]) -> Optional[str]:
    """根据 user_id 获取用户的飞书 open_id"""
    if not user_id:
        return None
    user = user_store.get_user(user_id)
    if user:
        return user.get("open_id")
    return None


# ========== 定时对比任务 CRUD ==========

def list_tasks(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, similarity_min: Optional[float] = None, similarity_max: Optional[float] = None, enabled: Optional[bool] = None, group_id: Optional[str] = None) -> dict:
    result = db.list_scheduled_tasks(user_id, page, page_size, keyword=keyword, similarity_min=similarity_min, similarity_max=similarity_max, enabled=enabled, group_id=group_id)
    result["items"] = [ScheduledTask(**item) for item in result["items"]]
    return result


def list_deleted_tasks(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    """获取已删除的定时任务列表"""
    result = db.list_deleted_scheduled_tasks(user_id, page, page_size)
    result["items"] = [ScheduledTask(**item) for item in result["items"]]
    return result


def restore_task(id: str, user_id: Optional[str] = None) -> bool:
    """恢复已删除的定时任务"""
    return db.restore_scheduled_task(id, user_id)


def get_task(id: str, user_id: Optional[str] = None) -> Optional[ScheduledTask]:
    row = db.get_scheduled_task(id, user_id)
    return ScheduledTask(**row) if row else None


def create_task(req: ScheduledTaskCreate, user_id: Optional[str] = None) -> ScheduledTask:
    data = req.model_dump()
    data["page_a"] = req.page_a.model_dump()
    data["page_b"] = req.page_b.model_dump()
    data["viewport"] = (req.viewport or ViewportConfig()).model_dump()
    row = db.create_scheduled_task(data, user_id)
    return ScheduledTask(**row)


def update_task(id: str, req: ScheduledTaskCreate, user_id: Optional[str] = None) -> Optional[ScheduledTask]:
    data = req.model_dump()
    data["page_a"] = req.page_a.model_dump()
    data["page_b"] = req.page_b.model_dump()
    data["viewport"] = (req.viewport or ViewportConfig()).model_dump()
    row = db.update_scheduled_task(id, data, user_id)
    return ScheduledTask(**row) if row else None


def delete_task(id: str, user_id: Optional[str] = None) -> bool:
    return db.delete_scheduled_task(id, user_id)


def toggle_task(id: str, enabled: bool, user_id: Optional[str] = None) -> Optional[ScheduledTask]:
    row = db.toggle_scheduled_task(id, enabled, user_id)
    return ScheduledTask(**row) if row else None


# ========== 执行记录 ==========

def get_runs(id: str, user_id: Optional[str] = None) -> list:
    return db.get_scheduled_runs(id, user_id)


# ========== 通知辅助 ==========

async def _send_task_notifications(task, record, task_type: str):
    """Shared notification logic for scheduled tasks and inspections"""
    from feishu_notify import notify_task_failed, notify_below_threshold
    try:
        owner_open_id = _get_user_open_id(task.user_id)
        webhook = task.feishu_webhook
        task_url = _build_task_url("scheduled" if task_type == "定时对比" else "inspection", task.id)
        user_open_ids = list(task.notify_user_open_ids or [])
        chat_ids = list(task.notify_chat_ids or [])

        error = getattr(record, 'error', None)
        similarity = getattr(record, 'similarity', None)

        if error and task.notify_on_failure:
            await notify_task_failed(
                task.name, task_type, error,
                task_url=task_url,
                user_open_ids=user_open_ids, chat_ids=chat_ids,
                webhook_url=webhook, owner_open_id=owner_open_id,
            )
        elif task.notify_on_threshold and similarity is not None:
            similarity_min = (1.0 - task.threshold) * 100
            if similarity < similarity_min:
                await notify_below_threshold(
                    task.name, task_type,
                    similarity, similarity_min, record.diff_pixel_count,
                    task_url=task_url,
                    user_open_ids=user_open_ids, chat_ids=chat_ids,
                    webhook_url=webhook, owner_open_id=owner_open_id,
                )
    except Exception as notify_err:
        print(f"[Scheduler] 任务 '{task.name}' ({task_type}) 通知发送失败（不影响记录）: {notify_err}")


# ========== 执行单个任务 ==========

async def execute_task(task: ScheduledTask, user_id: Optional[str] = None) -> ScheduledRunRecord:
    """Execute a scheduled comparison. Called by both scheduler and API endpoints."""

    biz_task_id = db.get_task_id_by_id("scheduled_tasks", task.id) or task.id

    try:
        request = CompareRequest(
            page_a=task.page_a,
            page_b=task.page_b,
            viewport=task.viewport,
            full_page=task.full_page,
            scroll_before_capture=task.scroll_before_capture,
            threshold=task.threshold,
            task_name=task.name,
            ignore_regions=task.ignore_regions or [],
            ignore_images=task.ignore_images,
            ignore_image_selectors=task.ignore_image_selectors or [],
        )
        # Acquire browser slot, then run with timeout on the browser call only
        async with _get_semaphore():
            result = await asyncio.wait_for(
                diff_engine.run_comparison(request, user_id=user_id),
                timeout=_TASK_TIMEOUT,
            )

        # Post-capture processing — no browser needed, don't hold semaphore
        action_shots = (result.metadata or {}).get("action_screenshots", [])
        action_shots = await _upload_action_shots(action_shots)

        record = ScheduledRunRecord(
            task_id=biz_task_id,
            task_name=task.name,
            similarity=result.similarity,
            diff_pixel_count=result.diff_pixel_count,
            total_pixel_count=result.total_pixel_count,
            page_a_url=result.page_a_url,
            page_b_url=result.page_b_url,
            screenshot_a="" if result.screenshot_a_url else result.screenshot_a,
            screenshot_b="" if result.screenshot_b_url else result.screenshot_b,
            diff_image="" if result.diff_image_url else result.diff_image,
            screenshot_a_url=result.screenshot_a_url or "",
            screenshot_b_url=result.screenshot_b_url or "",
            diff_image_url=result.diff_image_url or "",
            action_screenshots=action_shots,
        )

    except asyncio.TimeoutError:
        record = ScheduledRunRecord(
            task_id=biz_task_id,
            task_name=task.name,
            similarity=0.0,
            page_a_url=task.page_a.url,
            page_b_url=task.page_b.url,
            error=f"浏览器执行超时 ({_TASK_TIMEOUT}s)",
        )
        print(f"[Scheduler] 任务 '{task.name}' 浏览器执行超时 ({_TASK_TIMEOUT}s)")
    except Exception as e:
        record = ScheduledRunRecord(
            task_id=biz_task_id,
            task_name=task.name,
            similarity=0.0,
            page_a_url=task.page_a.url,
            page_b_url=task.page_b.url,
            error=str(e),
        )
        print(f"[Scheduler] 任务 '{task.name}' 执行失败: {e}")
        traceback.print_exc()

    try:
        db.save_scheduled_run(record.model_dump(), user_id)
        db.update_scheduled_task_last_run(task.id, record.similarity, user_id)
    except Exception as e:
        print(f"[Scheduler] 任务 '{task.name}' 记录保存失败: {e}")
        traceback.print_exc()

    await _send_task_notifications(task, record, "定时对比")

    return record


# ========== 巡检任务 CRUD ==========

def list_inspections(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, similarity_min: Optional[float] = None, similarity_max: Optional[float] = None, enabled: Optional[bool] = None, group_id: Optional[str] = None) -> dict:
    result = db.list_inspection_tasks(user_id, page, page_size, keyword=keyword, similarity_min=similarity_min, similarity_max=similarity_max, enabled=enabled, group_id=group_id)
    result["items"] = [InspectionTask(**item) for item in result["items"]]
    return result


def list_deleted_inspections(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    """获取已删除的巡检任务列表"""
    result = db.list_deleted_inspection_tasks(user_id, page, page_size)
    result["items"] = [InspectionTask(**item) for item in result["items"]]
    return result


def restore_inspection(id: str, user_id: Optional[str] = None) -> bool:
    """恢复已删除的巡检任务"""
    return db.restore_inspection_task(id, user_id)


def get_inspection(id: str, user_id: Optional[str] = None) -> Optional[InspectionTask]:
    row = db.get_inspection_task(id, user_id)
    return InspectionTask(**row) if row else None


def create_inspection(req: InspectionTaskCreate, user_id: Optional[str] = None) -> InspectionTask:
    data = req.model_dump()
    data["page"] = req.page.model_dump()
    data["viewport"] = (req.viewport or ViewportConfig()).model_dump()
    row = db.create_inspection_task(data, user_id)
    return InspectionTask(**row)


def update_inspection(id: str, req: InspectionTaskCreate, user_id: Optional[str] = None) -> Optional[InspectionTask]:
    data = req.model_dump()
    data["page"] = req.page.model_dump()
    data["viewport"] = (req.viewport or ViewportConfig()).model_dump()
    row = db.update_inspection_task(id, data, user_id)
    return InspectionTask(**row) if row else None


def delete_inspection(id: str, user_id: Optional[str] = None) -> bool:
    return db.delete_inspection_task(id, user_id)


def toggle_inspection(id: str, enabled: bool, user_id: Optional[str] = None) -> Optional[InspectionTask]:
    row = db.toggle_inspection_task(id, enabled, user_id)
    return InspectionTask(**row) if row else None


def get_inspection_runs(id: str, user_id: Optional[str] = None) -> list:
    return db.get_inspection_runs(id, user_id)


def reset_inspection_baseline(id: str, user_id: Optional[str] = None) -> bool:
    """Reset inspection baseline so next run creates a new baseline."""
    return db.reset_inspection_baseline(id, user_id)


# ========== 巡检任务执行 ==========

async def execute_inspection(task: InspectionTask, user_id: Optional[str] = None) -> InspectionRunRecord:
    """Execute an inspection. Called by both scheduler and API endpoints.
    When similarity is below threshold, retries up to 2 times reusing the same browser."""

    _MAX_RETRIES = 2
    biz_task_id = db.get_task_id_by_id("inspection_tasks", task.id) or task.id

    try:
        viewport = task.viewport or ViewportConfig()
        page_config = task.page
        wait_ms = task.wait_after_load
        task_ignore_images = task.ignore_images
        task_ignore_image_selectors = task.ignore_image_selectors or None

        # ===== First capture (full browser lifecycle) =====
        async with _get_semaphore():
            if task.scroll_before_capture:
                segments, insp_action_shots, per_seg_regions, fixed_top, fixed_bottom = await asyncio.wait_for(
                    diff_engine.capture_scroll_segments(
                        page_config, viewport, label=f"巡检-{task.name}",
                        wait_after_load=wait_ms, user_id=user_id,
                        ignore_images=task_ignore_images, ignore_image_selectors=task_ignore_image_selectors
                    ),
                    timeout=_TASK_TIMEOUT,
                )
            else:
                current_shot, insp_action_shots, insp_img_regions = await asyncio.wait_for(
                    diff_engine.capture_screenshot(
                        page_config, viewport, full_page=task.full_page, wait_after_load=wait_ms,
                        user_id=user_id, allow_scroll_find=False,
                        ignore_images=task_ignore_images, ignore_image_selectors=task_ignore_image_selectors
                    ),
                    timeout=_TASK_TIMEOUT,
                )

        if task.scroll_before_capture:
            insp_img_regions = diff_engine.flatten_segment_regions(
                segments, per_seg_regions, scale=viewport.device_scale_factor,
                fixed_top_px=fixed_top)
            current_shot = diff_engine._stitch_segments(segments, viewport.width, scale=viewport.device_scale_factor,
                                                        fixed_top_px=fixed_top, fixed_bottom_px=fixed_bottom)

        previous_url = task.last_screenshot

        if previous_url:
            # Download baseline once — reused across all retries
            if previous_url.startswith("http"):
                oss_key = oss_store.extract_oss_key(previous_url)
                prev_bytes = (await asyncio.to_thread(oss_store.download_object, oss_key)) if oss_key else None
                if not prev_bytes:
                    raise Exception(f"Failed to download baseline from OSS: {previous_url}")
            else:
                prev_bytes = diff_engine.base64_to_image(previous_url)

            # Compute ignore regions once — reused across all retries
            insp_scale = viewport.device_scale_factor
            ignore_regions_data = []
            if task.ignore_regions:
                for r in task.ignore_regions:
                    rd = r.model_dump()
                    ignore_regions_data.append({
                        "x": int(rd["x"] * insp_scale),
                        "y": int(rd["y"] * insp_scale),
                        "width": int(rd["width"] * insp_scale),
                        "height": int(rd["height"] * insp_scale),
                        "label": rd.get("label", "user"),
                    })
            ignore_regions_data = ignore_regions_data + insp_img_regions
            ignore_regions_data = ignore_regions_data if ignore_regions_data else None

            diff_bytes, similarity, diff_pixels, total_pixels = diff_engine.compare_images(
                prev_bytes, current_shot, ignore_regions=ignore_regions_data
            )

            # ===== Retry on threshold failure =====
            similarity_min = (1.0 - task.threshold) * 100
            if similarity < similarity_min:
                _uses_persistent = (page_config.token_id
                                    and page_config.token_id != "undefined"
                                    and diff_engine._has_profile(page_config.token_id))
                _can_reuse_browser = not task.scroll_before_capture and not _uses_persistent
                print(f"[Inspection] 巡检 '{task.name}' 相似度 {similarity:.1f}% < {similarity_min:.0f}%，启动重试"
                      f"{'（浏览器复用）' if _can_reuse_browser else '（完整生命周期）'}")
                try:
                    retry_p_ctx = None
                    retry_browser_obj = None
                    if _can_reuse_browser:
                        retry_p_ctx = await async_playwright().start()
                        retry_browser_obj = await diff_engine.launch_browser_for_retry(retry_p_ctx)
                    try:
                        retry_compared = False
                        for attempt in range(1, _MAX_RETRIES + 1):
                            print(f"[Inspection] 巡检 '{task.name}' 重试 {attempt}/{_MAX_RETRIES}")
                            try:
                                async with _get_semaphore():
                                    if task.scroll_before_capture:
                                        r_segs, r_actions, r_seg_regions, r_ftop, r_fbot = await asyncio.wait_for(
                                            diff_engine.capture_scroll_segments(
                                                page_config, viewport, label=f"巡检-{task.name}-重试{attempt}",
                                                wait_after_load=wait_ms, user_id=user_id,
                                                ignore_images=task_ignore_images,
                                                ignore_image_selectors=task_ignore_image_selectors,
                                            ),
                                            timeout=_TASK_TIMEOUT,
                                        )
                                    elif _can_reuse_browser:
                                        retry_shot, retry_actions, retry_regions = await asyncio.wait_for(
                                            diff_engine.capture_screenshot_reuse_browser(
                                                retry_p_ctx, retry_browser_obj,
                                                page_config, viewport,
                                                full_page=task.full_page, wait_after_load=wait_ms,
                                                user_id=user_id,
                                                ignore_images=task_ignore_images,
                                                ignore_image_selectors=task_ignore_image_selectors,
                                            ),
                                            timeout=_TASK_TIMEOUT,
                                        )
                                    else:
                                        retry_shot, retry_actions, retry_regions = await asyncio.wait_for(
                                            diff_engine.capture_screenshot(
                                                page_config, viewport, full_page=task.full_page,
                                                wait_after_load=wait_ms, user_id=user_id,
                                                allow_scroll_find=False,
                                                ignore_images=task_ignore_images,
                                                ignore_image_selectors=task_ignore_image_selectors,
                                            ),
                                            timeout=_TASK_TIMEOUT,
                                        )
                                if task.scroll_before_capture:
                                    retry_regions = diff_engine.flatten_segment_regions(
                                        r_segs, r_seg_regions, scale=viewport.device_scale_factor,
                                        fixed_top_px=r_ftop)
                                    retry_shot = diff_engine._stitch_segments(
                                        r_segs, viewport.width, scale=viewport.device_scale_factor,
                                        fixed_top_px=r_ftop, fixed_bottom_px=r_fbot)
                                    retry_actions = r_actions
                                base_ignore = [r for r in (ignore_regions_data or []) if r.get("label") == "user"]
                                retry_ignore = (base_ignore + retry_regions) if retry_regions else (base_ignore or None)
                                retry_diff, retry_sim, retry_dpx, retry_tpx = diff_engine.compare_images(
                                    prev_bytes, retry_shot, ignore_regions=retry_ignore
                                )
                                retry_compared = True
                                current_shot = retry_shot
                                insp_action_shots = retry_actions
                                diff_bytes, similarity, diff_pixels, total_pixels = retry_diff, retry_sim, retry_dpx, retry_tpx
                                if similarity >= similarity_min:
                                    print(f"[Inspection] 巡检 '{task.name}' 重试 #{attempt} 通过: {similarity:.1f}%")
                                    break
                                else:
                                    print(f"[Inspection] 巡检 '{task.name}' 重试 #{attempt} 仍低于阈值: {similarity:.1f}%")
                            except Exception as retry_err:
                                print(f"[Inspection] 巡检 '{task.name}' 重试 #{attempt} 异常: {retry_err}")
                        else:
                            if retry_compared:
                                print(f"[Inspection] 巡检 '{task.name}' {_MAX_RETRIES} 次重试均失败，确认为真实差异")
                            else:
                                print(f"[Inspection] 巡检 '{task.name}' {_MAX_RETRIES} 次重试均异常，使用首次结果")
                    finally:
                        if retry_browser_obj:
                            await retry_browser_obj.close()
                        if retry_p_ctx:
                            await retry_p_ctx.stop()
                except Exception as retry_infra_err:
                    print(f"[Inspection] 巡检 '{task.name}' 重试基础设施异常: {retry_infra_err}，使用首次结果")

            # Upload final results to OSS (from whichever attempt succeeded or last retry)
            current_b64 = diff_engine.image_to_base64(current_shot)
            previous_b64 = diff_engine.image_to_base64(prev_bytes)
            diff_b64 = diff_engine.image_to_base64(diff_bytes)

            current_url, previous_oss_url, diff_url = await asyncio.gather(
                asyncio.to_thread(oss_store.upload_screenshot, current_b64, "inspection_runs"),
                asyncio.to_thread(oss_store.upload_screenshot, previous_b64, "inspection_runs"),
                asyncio.to_thread(oss_store.upload_screenshot, diff_b64, "inspection_runs"),
            )
            insp_action_shots = await _upload_action_shots(insp_action_shots)

            record = InspectionRunRecord(
                task_id=biz_task_id,
                task_name=task.name,
                page_url=page_config.url,
                similarity=similarity,
                diff_pixel_count=diff_pixels,
                total_pixel_count=total_pixels,
                screenshot_current="" if current_url else current_b64,
                screenshot_previous="" if previous_oss_url else previous_b64,
                diff_image="" if diff_url else diff_b64,
                screenshot_current_url=current_url or "",
                screenshot_previous_url=previous_oss_url or "",
                diff_image_url=diff_url or "",
                action_screenshots=insp_action_shots,
                is_baseline=False,
            )
        else:
            # First run — no baseline, no retries needed
            current_b64 = diff_engine.image_to_base64(current_shot)
            current_url = await asyncio.to_thread(oss_store.upload_screenshot, current_b64, "inspection_runs")
            insp_action_shots = await _upload_action_shots(insp_action_shots)

            record = InspectionRunRecord(
                task_id=biz_task_id,
                task_name=task.name,
                page_url=page_config.url,
                similarity=None,
                screenshot_current="" if current_url else current_b64,
                screenshot_current_url=current_url or "",
                action_screenshots=insp_action_shots,
                is_baseline=True,
            )

    except asyncio.TimeoutError:
        record = InspectionRunRecord(
            task_id=biz_task_id,
            task_name=task.name,
            page_url=task.page.url,
            error=f"浏览器执行超时 ({_TASK_TIMEOUT}s)",
        )
        print(f"[Inspection] 巡检任务 '{task.name}' 浏览器执行超时 ({_TASK_TIMEOUT}s)")
    except Exception as e:
        record = InspectionRunRecord(
            task_id=biz_task_id,
            task_name=task.name,
            page_url=task.page.url,
            error=str(e),
        )
        print(f"[Inspection] 巡检任务 '{task.name}' 执行失败: {e}")
        traceback.print_exc()

    try:
        db.save_inspection_run(record.model_dump(), user_id)
        screenshot_for_baseline = record.screenshot_current_url or record.screenshot_current or None
        db.update_inspection_last_run(
            task.id,
            record.similarity,
            screenshot_for_baseline if not record.error else None,
        )
    except Exception as e:
        print(f"[Inspection] 巡检任务 '{task.name}' 记录保存失败: {e}")
        traceback.print_exc()

    await _send_task_notifications(task, record, "定时巡检")

    return record


# ========== 后台调度循环 ==========

# Max concurrent Playwright browsers — each browser uses ~200-500MB RAM.
# Reads from Apollo config "udiff_max_concurrent", falls back to env var, default 3.
_browser_semaphore: Optional[asyncio.Semaphore] = None

# Track currently running task IDs to prevent duplicate execution across scheduler ticks.
# When a task takes longer than 30s (the tick interval), last_run_at hasn't been updated
# yet, so the next tick would schedule it again without this guard.
_running_ids: set = set()


def _get_max_concurrent() -> int:
    """Read max concurrent from env var, default 3. Clamped to min 1."""
    try:
        n = int(os.environ.get("UDIFF_MAX_CONCURRENT", "3"))
    except (ValueError, TypeError):
        print(f"[Scheduler] 警告: UDIFF_MAX_CONCURRENT 环境变量值非法，使用默认值 3")
        return 3
    if n < 1:
        print(f"[Scheduler] 警告: UDIFF_MAX_CONCURRENT={n} 非法（最小为1），已修正为 1")
    return max(1, n)


def _get_semaphore() -> asyncio.Semaphore:
    """Lazy-init semaphore (must be created inside a running event loop)."""
    global _browser_semaphore
    if _browser_semaphore is None:
        max_concurrent = _get_max_concurrent()
        _browser_semaphore = asyncio.Semaphore(max_concurrent)
        print(f"[Scheduler] 并发限制: 最多 {max_concurrent} 个任务同时执行")
    return _browser_semaphore


# Per-task execution timeout (seconds). Prevents hung browsers from holding semaphore slots.
_TASK_TIMEOUT = 300

# Maximum concurrent queued tasks. Prevents unbounded create_task calls when many tasks are due.
_MAX_QUEUED = 200

# Track background asyncio tasks for graceful shutdown
_background_tasks: set = set()


async def _run_task_safe(task, uid, scope_label, task_key):
    """Execute a scheduled comparison with error isolation."""
    try:
        print(f"[Scheduler] 执行定时对比: {task.name} (scope={scope_label})")
        await execute_task(task, uid)
    except asyncio.CancelledError:
        print(f"[Scheduler] 定时对比 '{task.name}' 被取消")
    except Exception as e:
        print(f"[Scheduler] 定时对比 '{task.name}' 外层异常: {e}")
        traceback.print_exc()
    finally:
        _running_ids.discard(task_key)


async def _run_inspection_safe(insp, uid, scope_label, task_key):
    """Execute an inspection with error isolation."""
    try:
        print(f"[Scheduler] 执行巡检: {insp.name} (scope={scope_label})")
        await execute_inspection(insp, uid)
    except asyncio.CancelledError:
        print(f"[Scheduler] 巡检 '{insp.name}' 被取消")
    except Exception as e:
        print(f"[Scheduler] 巡检 '{insp.name}' 外层异常: {e}")
        traceback.print_exc()
    finally:
        _running_ids.discard(task_key)


async def _scheduler_loop():
    """每 30 秒检查一次是否有任务需要执行。任务以 fire-and-forget 方式启动，不阻塞调度循环。"""
    print("[Scheduler] 后台调度器已启动")
    while True:
        try:
            now = time.time()
            scopes = db.get_all_user_ids_with_tasks()
            launched = 0

            for uid in scopes:
                scope_label = uid or "global"

                tasks = list_tasks(uid, page=1, page_size=9999)["items"]
                for task in tasks:
                    if not task.enabled:
                        continue
                    if task.user_id and uid and task.user_id != uid:
                        print(f"[Scheduler] DEBUG 跳过定时对比 '{task.name}': owner={task.user_id} != scope={uid}")
                        continue
                    interval_sec = task.interval_minutes * 60
                    last_run = task.last_run_at or 0
                    if now - last_run >= interval_sec:
                        task_key = f"scheduled:{task.id}"
                        if task_key not in _running_ids and len(_running_ids) < _MAX_QUEUED:
                            _running_ids.add(task_key)
                            t = asyncio.create_task(_run_task_safe(task, uid, scope_label, task_key))
                            _background_tasks.add(t)
                            t.add_done_callback(_background_tasks.discard)
                            launched += 1

                inspections = list_inspections(uid, page=1, page_size=9999)["items"]
                for insp in inspections:
                    if not insp.enabled:
                        continue
                    if insp.user_id and uid and insp.user_id != uid:
                        print(f"[Scheduler] DEBUG 跳过巡检 '{insp.name}': owner={insp.user_id} != scope={uid}")
                        continue
                    interval_sec = insp.interval_minutes * 60
                    last_run = insp.last_run_at or 0
                    if now - last_run >= interval_sec:
                        task_key = f"inspection:{insp.id}"
                        if task_key not in _running_ids and len(_running_ids) < _MAX_QUEUED:
                            _running_ids.add(task_key)
                            t = asyncio.create_task(_run_inspection_safe(insp, uid, scope_label, task_key))
                            _background_tasks.add(t)
                            t.add_done_callback(_background_tasks.discard)
                            launched += 1

            if launched:
                print(f"[Scheduler] 本轮启动 {launched} 个任务，运行中: {len(_running_ids)}")

        except Exception as e:
            print(f"[Scheduler] 调度循环异常: {e}")
            traceback.print_exc()

        # ~1/120 chance per tick (30s interval) ≈ once per hour: global purge of expired soft-deleted records
        if random.random() < 1 / 120:
            try:
                db.purge_all_expired_deleted()
            except Exception as e:
                print(f"[Scheduler] 全局清理异常: {e}")

        await asyncio.sleep(30)


def start_scheduler():
    global _scheduler_task
    if _scheduler_task is None or _scheduler_task.done():
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = asyncio.get_event_loop()
        _scheduler_task = loop.create_task(_scheduler_loop())
        print("[Scheduler] 调度器任务已创建")


def stop_scheduler():
    global _scheduler_task, _browser_semaphore
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
        _scheduler_task = None
    # Cancel all in-flight background tasks
    for t in list(_background_tasks):
        t.cancel()
    _background_tasks.clear()
    _running_ids.clear()
    _browser_semaphore = None  # Reset so restart reads fresh config
    print("[Scheduler] 调度器已停止")

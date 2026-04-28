"""
UI Diff Tool - MySQL 数据库模块
统一管理所有业务数据的持久化存储，按 user_id 隔离
连接配置优先级：Apollo > 环境变量 > 默认值
"""
import json
import logging
import os
import random
import threading
import time
import uuid
from typing import List, Optional
from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

import oss_store

MAX_HISTORY = 50
MAX_RUNS_PER_TASK = 20
MAX_DELETED_AGE_DAYS = 30

# Centralized soft-delete filter condition for SQL queries
NOT_DELETED = "(is_deleted IS NULL OR is_deleted != 1)"


def _escape_like(keyword: str) -> str:
    """Escape LIKE special characters so they match literally."""
    return keyword.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')

_local = threading.local()


def _get_mysql_config() -> dict:
    """获取 MySQL 连接配置：环境变量 > 默认值"""
    # 打印环境变量（脱敏）
    print(f"[DB] MYSQL_USER 环境变量: {os.environ.get('MYSQL_USER', '(未设置)')}")
    print(f"[DB] MYSQL_HOST 环境变量: {os.environ.get('MYSQL_HOST', '(未设置)')}")

    return {
        "host": os.environ.get("MYSQL_HOST", "127.0.0.1"),
        "port": int(os.environ.get("MYSQL_PORT", "3306")),
        "user": os.environ.get("MYSQL_USER", "root"),
        "password": os.environ.get("MYSQL_PASSWORD", ""),
        "database": os.environ.get("MYSQL_DATABASE", "udiff"),
    }


def _get_conn() -> pymysql.Connection:
    """获取当前线程的数据库连接（自动重连）"""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.ping(reconnect=True)
            return conn
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            _local.conn = None

    cfg = _get_mysql_config()
    conn = pymysql.connect(
        host=cfg["host"],
        port=cfg["port"],
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
    )
    _local.conn = conn
    return conn


@contextmanager
def get_db():
    conn = _get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            # Connection is broken, discard it
            try:
                conn.close()
            except Exception:
                pass
            _local.conn = None
        raise


def init_db():
    """创建所有表（幂等操作）"""
    with get_db() as conn:
        cur = conn.cursor()
        for stmt in _SCHEMA_STATEMENTS:
            stmt = stmt.strip()
            if stmt:
                cur.execute(stmt)
        # 增量迁移：为已有表添加新列（幂等）
        for alter in _MIGRATIONS:
            try:
                cur.execute(alter)
            except Exception:
                pass  # 列已存在则忽略
    cfg = _get_mysql_config()
    print(f"[DB] MySQL 数据库初始化完成 ({cfg['host']}:{cfg['port']}/{cfg['database']})")


_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id            INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '用户ID',
        open_id       VARCHAR(128) NOT NULL DEFAULT '' COMMENT '飞书open_id',
        union_id      VARCHAR(128) NOT NULL DEFAULT '' COMMENT '飞书union_id',
        user_id       VARCHAR(128) NOT NULL DEFAULT '' COMMENT '飞书user_id',
        name          VARCHAR(255) NOT NULL DEFAULT '' COMMENT '用户姓名',
        en_name       VARCHAR(255) NOT NULL DEFAULT '' COMMENT '用户英文名',
        avatar_url    VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '用户头像URL',
        email         VARCHAR(255) NOT NULL DEFAULT '' COMMENT '用户邮箱',
        tenant_key    VARCHAR(128) NOT NULL DEFAULT '' COMMENT '租户key',
        created_at    DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        last_login_at DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '最后登录时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_open_id (open_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户表'
    """,

    """
    CREATE TABLE IF NOT EXISTS tokens (
        id            INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'Token ID',
        token_id      VARCHAR(64) NOT NULL DEFAULT '' COMMENT 'Token业务ID',
        user_id       VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        name          VARCHAR(255) NOT NULL DEFAULT '' COMMENT 'Token名称',
        description   VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '描述',
        headers       LONGTEXT NOT NULL COMMENT '自定义Headers(JSON)',
        cookies       LONGTEXT NOT NULL COMMENT 'Cookies(JSON)',
        local_storage LONGTEXT NOT NULL COMMENT 'LocalStorage(JSON)',
        domain        VARCHAR(512) NOT NULL DEFAULT '' COMMENT '适用域名',
        is_deleted    TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记',
        created_at    DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        updated_at    DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '更新时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_token_id (token_id),
        KEY idx_tokens_user (user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Token配置表'
    """,

    """
    CREATE TABLE IF NOT EXISTS compare_history (
        id                   INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记录ID',
        history_id           VARCHAR(64) NOT NULL DEFAULT '' COMMENT '历史记录业务ID',
        user_id              VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        task_id              VARCHAR(64) NOT NULL DEFAULT '' COMMENT '任务ID',
        task_name            VARCHAR(255) NOT NULL DEFAULT '' COMMENT '任务名称',
        page_a_url           TEXT NOT NULL COMMENT '页面A URL',
        page_b_url           TEXT NOT NULL COMMENT '页面B URL',
        page_a_config        LONGTEXT COMMENT '页面A完整配置(JSON)',
        page_b_config        LONGTEXT COMMENT '页面B完整配置(JSON)',
        viewport_config      LONGTEXT COMMENT '视口配置(JSON)',
        full_page            TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否截取完整页面',
        scroll_before_capture TINYINT(1) NOT NULL DEFAULT 0 COMMENT '截面前是否滚动',
        threshold            DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异',
        wait_after_load      INT UNSIGNED NOT NULL DEFAULT 5000 COMMENT '页面加载后等待毫秒数',
        similarity           DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '相似度百分比',
        diff_pixel_count     INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '差异像素数',
        screenshot_a_url    VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '页面A截图OSS URL',
        screenshot_b_url    VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '页面B截图OSS URL',
        diff_image_url      VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '差异图OSS URL',
        is_deleted           TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记',
        created_at           DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_history_id (history_id),
        KEY idx_history_user (user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='对比历史表'
    """,

    """
    CREATE TABLE IF NOT EXISTS scheduled_tasks (
        id                    INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '任务ID',
        task_id               VARCHAR(64) NOT NULL DEFAULT '' COMMENT '任务业务ID',
        user_id               VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        name                  VARCHAR(255) NOT NULL DEFAULT '' COMMENT '任务名称',
        page_a                LONGTEXT NOT NULL COMMENT '页面A配置(JSON)',
        page_b                LONGTEXT NOT NULL COMMENT '页面B配置(JSON)',
        viewport              LONGTEXT NOT NULL COMMENT '视口配置(JSON)',
        full_page             TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否截取完整页面',
        scroll_before_capture TINYINT(1) NOT NULL DEFAULT 0 COMMENT '截面前是否滚动',
        threshold             DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异',
        interval_minutes      INT UNSIGNED NOT NULL DEFAULT 60 COMMENT '执行间隔(分钟)',
        enabled               TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
        notify_on_failure     TINYINT(1) NOT NULL DEFAULT 0 COMMENT '失败时通知',
        notify_on_threshold   TINYINT(1) NOT NULL DEFAULT 0 COMMENT '差异超过容忍度时通知',
        feishu_webhook        VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '飞书Webhook URL',
        is_deleted            TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记',
        last_run_at           DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '上次执行时间戳',
        last_similarity       DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '上次执行相似度',
        created_at            DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        updated_at            DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '更新时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_task_id (task_id),
        KEY idx_sched_user (user_id),
        KEY idx_sched_deleted (is_deleted)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时对比任务表'
    """,

    """
    CREATE TABLE IF NOT EXISTS scheduled_runs (
        id                INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记录ID',
        run_id            VARCHAR(64) NOT NULL DEFAULT '' COMMENT '执行记录业务ID',
        task_id           VARCHAR(64) NOT NULL DEFAULT '' COMMENT '任务业务ID',
        user_id           VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        task_name         VARCHAR(255) NOT NULL DEFAULT '' COMMENT '任务名称',
        similarity        DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '相似度百分比',
        diff_pixel_count  INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '差异像素数',
        total_pixel_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '总像素数',
        page_a_url        TEXT NOT NULL DEFAULT '' COMMENT '页面A URL',
        page_b_url        TEXT NOT NULL DEFAULT '' COMMENT '页面B URL',
        screenshot_a      LONGTEXT NOT NULL DEFAULT '' COMMENT '页面A截图(base64)',
        screenshot_b      LONGTEXT NOT NULL DEFAULT '' COMMENT '页面B截图(base64)',
        diff_image        LONGTEXT NOT NULL DEFAULT '' COMMENT '差异图(base64)',
        action_screenshots LONGTEXT COMMENT '操作步骤截图(JSON)',
        error             TEXT NOT NULL DEFAULT '' COMMENT '错误信息',
        created_at        DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_run_id (run_id),
        KEY idx_sched_runs_task (task_id),
        KEY idx_sched_runs_user (user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时对比执行记录表'
    """,

    """
    CREATE TABLE IF NOT EXISTS inspection_tasks (
        id                    INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '任务ID',
        task_id               VARCHAR(64) NOT NULL DEFAULT '' COMMENT '任务业务ID',
        user_id               VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        name                  VARCHAR(255) NOT NULL DEFAULT '' COMMENT '任务名称',
        page                  LONGTEXT NOT NULL COMMENT '页面配置(JSON)',
        viewport              LONGTEXT NOT NULL COMMENT '视口配置(JSON)',
        full_page             TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否截取完整页面',
        scroll_before_capture TINYINT(1) NOT NULL DEFAULT 0 COMMENT '截面前是否滚动',
        threshold             DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异',
        wait_after_load       INT UNSIGNED NOT NULL DEFAULT 5000 COMMENT '页面加载后等待毫秒数',
        interval_minutes      INT UNSIGNED NOT NULL DEFAULT 60 COMMENT '执行间隔(分钟)',
        enabled               TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
        notify_on_failure     TINYINT(1) NOT NULL DEFAULT 0 COMMENT '失败时通知',
        notify_on_threshold   TINYINT(1) NOT NULL DEFAULT 0 COMMENT '差异超过容忍度时通知',
        feishu_webhook        VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '飞书Webhook URL',
        is_deleted            TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记',
        last_run_at           DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '上次执行时间戳',
        last_similarity       DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '上次执行相似度',
        last_screenshot       LONGTEXT NOT NULL DEFAULT '' COMMENT '上次截图(base64)',
        created_at            DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        updated_at            DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '更新时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_task_id (task_id),
        KEY idx_insp_user (user_id),
        KEY idx_insp_deleted (is_deleted)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时巡检任务表'
    """,

    """
    CREATE TABLE IF NOT EXISTS inspection_runs (
        id                  INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记录ID',
        run_id              VARCHAR(64) NOT NULL DEFAULT '' COMMENT '执行记录业务ID',
        task_id             VARCHAR(64) NOT NULL DEFAULT '' COMMENT '任务业务ID',
        user_id             VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        task_name           VARCHAR(255) NOT NULL DEFAULT '' COMMENT '任务名称',
        page_url            TEXT NOT NULL DEFAULT '' COMMENT '页面URL',
        similarity          DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '相似度百分比',
        diff_pixel_count    INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '差异像素数',
        total_pixel_count   INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '总像素数',
        screenshot_current  LONGTEXT NOT NULL DEFAULT '' COMMENT '本次截图(base64)',
        screenshot_previous LONGTEXT NOT NULL DEFAULT '' COMMENT '上次截图(base64)',
        diff_image          LONGTEXT NOT NULL DEFAULT '' COMMENT '差异图(base64)',
        action_screenshots  LONGTEXT COMMENT '操作步骤截图(JSON)',
        is_baseline         TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否为基线',
        error               TEXT NOT NULL DEFAULT '' COMMENT '错误信息',
        created_at          DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_run_id (run_id),
        KEY idx_insp_runs_task (task_id),
        KEY idx_insp_runs_user (user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时巡检执行记录表'
    """,

    """
    CREATE TABLE IF NOT EXISTS task_groups (
        id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
        group_id    VARCHAR(64) NOT NULL DEFAULT '' COMMENT '分组业务ID',
        user_id     VARCHAR(128) NOT NULL DEFAULT '' COMMENT '所属用户ID',
        name        VARCHAR(255) NOT NULL DEFAULT '' COMMENT '分组名称',
        type        VARCHAR(32) NOT NULL DEFAULT '' COMMENT 'scheduled/inspection/token/history',
        sort_order  INT NOT NULL DEFAULT 0 COMMENT '排序权重',
        is_deleted  TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记',
        created_at  DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
        PRIMARY KEY (id),
        UNIQUE KEY uk_group_id (group_id),
        KEY idx_group_user_type (user_id, type)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务分组表'
    """,
]

# 增量迁移语句（幂等，列已存在时忽略异常）
_MIGRATIONS = [
    "ALTER TABLE inspection_runs ADD COLUMN action_screenshots LONGTEXT COMMENT '操作步骤截图(JSON)' AFTER diff_image",
    "ALTER TABLE scheduled_runs ADD COLUMN action_screenshots LONGTEXT COMMENT '操作步骤截图(JSON)' AFTER diff_image",
    "ALTER TABLE scheduled_tasks ADD COLUMN notify_on_failure TINYINT(1) NOT NULL DEFAULT 0 COMMENT '执行失败时通知'",
    "ALTER TABLE scheduled_tasks ADD COLUMN notify_on_threshold TINYINT(1) NOT NULL DEFAULT 0 COMMENT '相似度低于阈值时通知'",
    "ALTER TABLE scheduled_tasks ADD COLUMN feishu_webhook VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '飞书Webhook URL'",
    "ALTER TABLE scheduled_tasks ADD COLUMN is_deleted TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记'",
    "ALTER TABLE inspection_tasks ADD COLUMN notify_on_failure TINYINT(1) NOT NULL DEFAULT 0 COMMENT '执行失败时通知'",
    "ALTER TABLE inspection_tasks ADD COLUMN notify_on_threshold TINYINT(1) NOT NULL DEFAULT 0 COMMENT '相似度低于阈值时通知'",
    "ALTER TABLE inspection_tasks ADD COLUMN feishu_webhook VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '飞书Webhook URL'",
    "ALTER TABLE inspection_tasks ADD COLUMN is_deleted TINYINT(1) NOT NULL DEFAULT 0 COMMENT '软删除标记'",
    "ALTER TABLE scheduled_tasks ADD COLUMN ignore_regions LONGTEXT COMMENT '忽略区域列表(JSON)'",
    "ALTER TABLE inspection_tasks ADD COLUMN ignore_regions LONGTEXT COMMENT '忽略区域列表(JSON)'",
    "ALTER TABLE compare_history MODIFY COLUMN threshold DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异'",
    "ALTER TABLE scheduled_tasks MODIFY COLUMN threshold DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异'",
    "ALTER TABLE inspection_tasks MODIFY COLUMN threshold DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异'",
    "ALTER TABLE scheduled_tasks ADD COLUMN ignore_images TINYINT(1) NOT NULL DEFAULT 0 COMMENT '忽略图片内容'",
    "ALTER TABLE scheduled_tasks ADD COLUMN ignore_image_selectors LONGTEXT COMMENT '图片忽略CSS选择器列表(JSON)'",
    "ALTER TABLE inspection_tasks ADD COLUMN ignore_images TINYINT(1) NOT NULL DEFAULT 0 COMMENT '忽略图片内容'",
    "ALTER TABLE inspection_tasks ADD COLUMN ignore_image_selectors LONGTEXT COMMENT '图片忽略CSS选择器列表(JSON)'",
    # OSS URL columns for runs tables (avoid storing base64 in LONGTEXT)
    "ALTER TABLE scheduled_runs ADD COLUMN screenshot_a_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '页面A截图OSS URL'",
    "ALTER TABLE scheduled_runs ADD COLUMN screenshot_b_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '页面B截图OSS URL'",
    "ALTER TABLE scheduled_runs ADD COLUMN diff_image_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '差异图OSS URL'",
    "ALTER TABLE inspection_runs ADD COLUMN screenshot_current_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '本次截图OSS URL'",
    "ALTER TABLE inspection_runs ADD COLUMN screenshot_previous_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '上次截图OSS URL'",
    "ALTER TABLE inspection_runs ADD COLUMN diff_image_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '差异图OSS URL'",
    # Allow last_similarity to be NULL for baseline/error runs
    "ALTER TABLE scheduled_tasks MODIFY COLUMN last_similarity DECIMAL(5,2) DEFAULT NULL COMMENT '上次执行相似度'",
    "ALTER TABLE inspection_tasks MODIFY COLUMN last_similarity DECIMAL(5,2) DEFAULT NULL COMMENT '上次执行相似度'",
    # group_id columns for grouping feature
    "ALTER TABLE scheduled_tasks ADD COLUMN group_id VARCHAR(64) NOT NULL DEFAULT '' COMMENT '分组ID'",
    "ALTER TABLE inspection_tasks ADD COLUMN group_id VARCHAR(64) NOT NULL DEFAULT '' COMMENT '分组ID'",
    "ALTER TABLE tokens ADD COLUMN group_id VARCHAR(64) NOT NULL DEFAULT '' COMMENT '分组ID'",
    "ALTER TABLE compare_history ADD COLUMN group_id VARCHAR(64) NOT NULL DEFAULT '' COMMENT '分组ID'",
    # notify recipients
    "ALTER TABLE scheduled_tasks ADD COLUMN notify_user_open_ids LONGTEXT",
    "ALTER TABLE scheduled_tasks ADD COLUMN notify_chat_ids LONGTEXT",
    "ALTER TABLE inspection_tasks ADD COLUMN notify_user_open_ids LONGTEXT",
    "ALTER TABLE inspection_tasks ADD COLUMN notify_chat_ids LONGTEXT",
    # shared authorization
    "ALTER TABLE scheduled_tasks ADD COLUMN shared_user_ids LONGTEXT COMMENT '被授权用户ID列表(JSON)'",
    "ALTER TABLE inspection_tasks ADD COLUMN shared_user_ids LONGTEXT COMMENT '被授权用户ID列表(JSON)'",
    "ALTER TABLE tokens ADD COLUMN shared_user_ids LONGTEXT COMMENT '被授权用户ID列表(JSON)'",
]


# ==================== Helpers ====================

def _new_id() -> str:
    return str(uuid.uuid4())[:8]


def _user_filter(user_id: Optional[str]) -> tuple:
    """Return (sql_condition, params) that matches rows owned by OR shared with user_id."""
    if user_id:
        cond = "(user_id=%s OR JSON_CONTAINS(COALESCE(shared_user_ids,'[]'), %s))"
        return cond, (user_id, json.dumps(str(user_id)))
    else:
        return "(user_id IS NULL OR user_id='')", ()


def _row_to_dict(row: dict) -> dict:
    """转换 MySQL 返回的行为 Python dict，将 Decimal 转为 float"""
    if not row:
        return row
    from decimal import Decimal
    result = {}
    for k, v in row.items():
        if isinstance(v, Decimal):
            result[k] = float(v)
        else:
            result[k] = v
    return result


# ==================== Users ====================

def upsert_user(feishu_info: dict) -> dict:
    open_id = feishu_info["open_id"]
    now = time.time()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE open_id=%s", (open_id,))
        row = cur.fetchone()
        if row:
            cur.execute("""
                UPDATE users SET name=%s, en_name=%s, avatar_url=%s, email=%s,
                    tenant_key=%s, last_login_at=%s WHERE open_id=%s
            """, (
                feishu_info.get("name") or row["name"],
                feishu_info.get("en_name") or row["en_name"],
                feishu_info.get("avatar_url") or row["avatar_url"],
                feishu_info.get("email") or row["email"],
                feishu_info.get("tenant_key") or row["tenant_key"],
                now, open_id,
            ))
        else:
            cur.execute("""
                INSERT INTO users (open_id, union_id, user_id, name, en_name,
                    avatar_url, email, tenant_key, created_at, last_login_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                open_id,
                feishu_info.get("union_id", ""),
                feishu_info.get("user_id", ""),
                feishu_info.get("name", ""),
                feishu_info.get("en_name", ""),
                feishu_info.get("avatar_url", ""),
                feishu_info.get("email", ""),
                feishu_info.get("tenant_key", ""),
                now, now,
            ))
        cur.execute("SELECT * FROM users WHERE open_id=%s", (open_id,))
        row = _row_to_dict(cur.fetchone())
        if row and "id" in row and row["id"] is not None:
            row["id"] = str(row["id"])
        return row


def get_user(user_id: str) -> Optional[dict]:
    """根据 user_id 获取用户，优先用 id 查询，否则用 open_id 查询"""
    with get_db() as conn:
        cur = conn.cursor()
        # 优先用 id（自增主键）查询，否则用 open_id 查询
        cur.execute("SELECT * FROM users WHERE id=%s OR open_id=%s", (user_id, user_id))
        row = cur.fetchone()
        if row:
            row = _row_to_dict(row)
            if "id" in row and row["id"] is not None:
                row["id"] = str(row["id"])
        return row if row else None


def list_users() -> List[dict]:
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users")
        result = []
        for r in cur.fetchall():
            r = _row_to_dict(r)
            if "id" in r and r["id"] is not None:
                r["id"] = str(r["id"])
            result.append(r)
        return result


# ==================== Tokens ====================

def _parse_token_json(row: dict) -> dict:
    row = _row_to_dict(row)
    row["headers"] = json.loads(row["headers"]) if row.get("headers") else []
    row["cookies"] = json.loads(row["cookies"]) if row.get("cookies") else []
    row["local_storage"] = json.loads(row["local_storage"]) if row.get("local_storage") else {}
    row["shared_user_ids"] = json.loads(row["shared_user_ids"]) if row.get("shared_user_ids") else []
    # 确保 id 是字符串类型
    if "id" in row and row["id"] is not None:
        row["id"] = str(row["id"])
    # 确保 token_id 也返回
    if "token_id" in row and row["token_id"] is not None:
        row["token_id"] = str(row["token_id"])
    # 添加 is_deleted 字段
    row["is_deleted"] = bool(row.get("is_deleted", 0))
    return row


def list_tokens(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, group_id: Optional[str] = None) -> dict:
    """获取 Token 列表（不包含已删除的），返回当前用户创建或被授权的 token，支持分页和模糊搜索"""
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        extra_cond = ""
        extra_params = ()
        if keyword:
            extra_cond += " AND (name LIKE %s OR description LIKE %s)"
            esc = _escape_like(keyword)
            extra_params += (f"%{esc}%", f"%{esc}%")
        if group_id is not None:
            extra_cond += " AND group_id = %s"
            extra_params += (group_id,)
        cur.execute(f"SELECT COUNT(*) AS cnt FROM tokens WHERE {uf_cond} AND {NOT_DELETED}{extra_cond}", uf_params + extra_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        cur.execute(f"SELECT * FROM tokens WHERE {uf_cond} AND {NOT_DELETED}{extra_cond} ORDER BY updated_at DESC LIMIT %s OFFSET %s", uf_params + extra_params + (page_size, offset))
        items = [_parse_token_json(r) for r in cur.fetchall()]
        return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_token(id: str, user_id: Optional[str] = None, include_deleted: bool = False) -> Optional[dict]:
    """获取 Token，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None

    with get_db() as conn:
        cur = conn.cursor()
        deleted_cond = "" if include_deleted else f"AND {NOT_DELETED}"
        uf_cond, uf_params = _user_filter(user_id)
        sql = f"SELECT * FROM tokens WHERE id=%s AND {uf_cond} {deleted_cond}"
        cur.execute(sql, (id_int,) + uf_params)
        row = cur.fetchone()
        return _parse_token_json(row) if row else None


def create_token(data: dict, user_id: Optional[str] = None) -> dict:
    now = time.time()
    token_id = data.get("id") or _new_id()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO tokens (token_id, user_id, name, description, headers, cookies, local_storage, domain, shared_user_ids, created_at, updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            token_id, user_id or "", data["name"], data.get("description") or "",
            json.dumps(data.get("headers", []), ensure_ascii=False),
            json.dumps(data.get("cookies", []), ensure_ascii=False),
            json.dumps(data.get("local_storage", {}), ensure_ascii=False),
            data.get("domain") or "",
            json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False),
            now, now,
        ))
    # 创建后直接查询返回，不要调用 get_token（因为 get_token 现在用 id 查询）
    with get_db() as conn:
        cur = conn.cursor()
        # 用 token_id 查询新创建的记录
        cur.execute("SELECT * FROM tokens WHERE token_id=%s", (token_id,))
        row = cur.fetchone()
        return _parse_token_json(row) if row else {}


def update_token(id: str, data: dict, user_id: Optional[str] = None) -> Optional[dict]:
    """更新 Token，仅 owner 可修改"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None

    with get_db() as conn:
        cur = conn.cursor()
        # Only owner can update tokens
        if user_id:
            cur.execute("SELECT id FROM tokens WHERE id=%s AND user_id=%s", (id_int, user_id))
        else:
            cur.execute("SELECT id FROM tokens WHERE id=%s AND (user_id IS NULL OR user_id='')", (id_int,))
        if not cur.fetchone():
            return None
        cur.execute("""
            UPDATE tokens SET name=%s, description=%s, headers=%s, cookies=%s,
                local_storage=%s, domain=%s, shared_user_ids=%s, updated_at=%s WHERE id=%s
        """, (
            data["name"], data.get("description", ""),
            json.dumps(data.get("headers", []), ensure_ascii=False),
            json.dumps(data.get("cookies", []), ensure_ascii=False),
            json.dumps(data.get("local_storage", {}), ensure_ascii=False),
            data.get("domain") or "",
            json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False),
            time.time(), id_int,
        ))
    return get_token(id, user_id)


def delete_token(id: str, user_id: Optional[str] = None) -> bool:
    """软删除 Token，仅 owner 可操作"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False

    now = time.time()
    with get_db() as conn:
        cur = conn.cursor()
        if user_id:
            cur.execute("UPDATE tokens SET is_deleted=1, updated_at=%s WHERE id=%s AND user_id=%s",
                       (now, id_int, user_id))
        else:
            cur.execute("UPDATE tokens SET is_deleted=1, updated_at=%s WHERE id=%s AND (user_id IS NULL OR user_id='')",
                       (now, id_int))
        return cur.rowcount > 0


def update_token_credentials(id: str, cookies: list, local_storage: dict = None):
    """仅更新 Token 的 cookies（和可选的 localStorage）用于页面加载后刷新登录态，用自增 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return
    with get_db() as conn:
        cur = conn.cursor()
        if local_storage is not None:
            cur.execute(
                "UPDATE tokens SET cookies=%s, local_storage=%s, updated_at=%s WHERE id=%s",
                (json.dumps(cookies, ensure_ascii=False),
                 json.dumps(local_storage, ensure_ascii=False),
                 time.time(), id_int),
            )
        else:
            cur.execute(
                "UPDATE tokens SET cookies=%s, updated_at=%s WHERE id=%s",
                (json.dumps(cookies, ensure_ascii=False),
                 time.time(), id_int),
            )


def restore_token(id: str, user_id: Optional[str] = None) -> bool:
    """恢复已删除的 Token，仅 owner 可操作"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False

    now = time.time()
    with get_db() as conn:
        cur = conn.cursor()
        if user_id:
            cur.execute("UPDATE tokens SET is_deleted=0, updated_at=%s WHERE id=%s AND user_id=%s",
                       (now, id_int, user_id))
        else:
            cur.execute("UPDATE tokens SET is_deleted=0, updated_at=%s WHERE id=%s AND (user_id IS NULL OR user_id='')",
                       (now, id_int))
        return cur.rowcount > 0


def list_deleted_tokens(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    """获取已删除的 Token 列表，支持分页"""
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT COUNT(*) AS cnt FROM tokens WHERE {uf_cond} AND is_deleted=1", uf_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        cur.execute(f"SELECT * FROM tokens WHERE {uf_cond} AND is_deleted=1 ORDER BY updated_at DESC LIMIT %s OFFSET %s", uf_params + (page_size, offset))
        items = [_parse_token_json(r) for r in cur.fetchall()]
        return {"items": items, "total": total, "page": page, "page_size": page_size}


# ==================== Compare History ====================

def _parse_history_json(row: dict) -> dict:
    """解析历史记录的 JSON 字段"""
    row = _row_to_dict(row)
    row["page_a_config"] = json.loads(row["page_a_config"]) if row.get("page_a_config") else {}
    row["page_b_config"] = json.loads(row["page_b_config"]) if row.get("page_b_config") else {}
    row["viewport_config"] = json.loads(row["viewport_config"]) if row.get("viewport_config") else {}
    row["full_page"] = bool(row.get("full_page", 1))
    row["scroll_before_capture"] = bool(row.get("scroll_before_capture", 0))
    # 确保 id 和 history_id 都是字符串类型
    if "id" in row and row["id"] is not None:
        row["id"] = str(row["id"])
    if "history_id" in row and row["history_id"] is not None:
        row["history_id"] = str(row["history_id"])
    # 确保截图 URL 字段存在
    row["screenshot_a_url"] = row.get("screenshot_a_url") or row.get("screenshot_a") or ""
    row["screenshot_b_url"] = row.get("screenshot_b_url") or row.get("screenshot_b") or ""
    row["diff_image_url"] = row.get("diff_image_url") or row.get("diff_image") or ""
    return row


def add_history(item: dict, request_data: Optional[dict] = None, user_id: Optional[str] = None):
    """保存历史记录
    item: 包含 task_id, task_name, similarity, diff_pixel_count 等结果信息
    request_data: 完整的请求参数
    """
    history_id = _new_id()
    now = time.time()

    # 从 request_data 提取配置
    page_a_cfg = {}
    page_b_cfg = {}
    viewport_cfg = {}
    full_page = True
    scroll_before = False
    threshold = 0
    wait_after = 5000

    if request_data:
        page_a = request_data.get("page_a", {})
        page_b = request_data.get("page_b", {})
        viewport_cfg = request_data.get("viewport", {})
        full_page = request_data.get("full_page", True)
        scroll_before = request_data.get("scroll_before_capture", False)
        threshold = request_data.get("threshold", 0)
        wait_after = request_data.get("wait_after_load", 5000)

        page_a_cfg = {
            "url": page_a.get("url", ""),
            "headers": page_a.get("headers", []),
            "cookies": page_a.get("cookies", []),
            "token_id": page_a.get("token_id"),
            "actions": page_a.get("actions", []),
            "wait_for": page_a.get("wait_for"),
        }
        page_b_cfg = {
            "url": page_b.get("url", ""),
            "headers": page_b.get("headers", []),
            "cookies": page_b.get("cookies", []),
            "token_id": page_b.get("token_id"),
            "actions": page_b.get("actions", []),
            "wait_for": page_b.get("wait_for"),
        }

    # 从 item 和 request_data 提取截图 URL
    screenshot_a_url = ""
    screenshot_b_url = ""
    diff_image_url = ""

    if request_data:
        screenshot_a_url = request_data.get("screenshot_a_url") or ""
        screenshot_b_url = request_data.get("screenshot_b_url") or ""
        diff_image_url = request_data.get("diff_image_url") or ""

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO compare_history (
                history_id, user_id, task_id, task_name,
                page_a_url, page_b_url,
                page_a_config, page_b_config, viewport_config,
                full_page, scroll_before_capture, threshold, wait_after_load,
                similarity, diff_pixel_count,
                screenshot_a_url, screenshot_b_url, diff_image_url,
                created_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            history_id, user_id or '', item.get("task_id") or "", item.get("task_name") or "",
            page_a_cfg.get("url", ""), page_b_cfg.get("url", ""),
            json.dumps(page_a_cfg, ensure_ascii=False),
            json.dumps(page_b_cfg, ensure_ascii=False),
            json.dumps(viewport_cfg, ensure_ascii=False),
            int(full_page), int(scroll_before), threshold, wait_after,
            item.get("similarity") or 0, item.get("diff_pixel_count", 0),
            screenshot_a_url, screenshot_b_url, diff_image_url,
            item.get("created_at", now),
        ))
        if user_id:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM compare_history WHERE user_id=%s AND {NOT_DELETED}", (user_id,))
        else:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM compare_history WHERE (user_id IS NULL OR user_id='') AND {NOT_DELETED}")
        count = cur.fetchone()["cnt"]
        if count > MAX_HISTORY:
            excess = count - MAX_HISTORY
            if user_id:
                cur.execute(f"""
                    DELETE FROM compare_history WHERE history_id IN (
                        SELECT history_id FROM (
                            SELECT history_id FROM compare_history WHERE user_id=%s AND {NOT_DELETED} ORDER BY created_at ASC LIMIT %s
                        ) AS tmp
                    )
                """, (user_id, excess))
            else:
                cur.execute(f"""
                    DELETE FROM compare_history WHERE history_id IN (
                        SELECT history_id FROM (
                            SELECT history_id FROM compare_history WHERE (user_id IS NULL OR user_id='') AND {NOT_DELETED} ORDER BY created_at ASC LIMIT %s
                        ) AS tmp
                    )
                """, (excess,))

        # 10% chance to purge soft-deleted records older than MAX_DELETED_AGE_DAYS
        if random.random() < 0.1:
            _purge_expired_deleted(cur)


def _purge_expired_deleted(cur):
    """Hard-delete soft-deleted records older than MAX_DELETED_AGE_DAYS across all tables.

    Purges globally (all users) to avoid accumulation from inactive users.
    Table/column names are hardcoded — not from user input.
    """
    try:
        cutoff = time.time() - MAX_DELETED_AGE_DAYS * 86400
        tables = [
            ("compare_history", "deleted_at"),
            ("tokens", "updated_at"),
            ("scheduled_tasks", "updated_at"),
            ("inspection_tasks", "updated_at"),
        ]
        for table, ts_col in tables:
            cur.execute(f"DELETE FROM {table} WHERE is_deleted=1 AND {ts_col} > 0 AND {ts_col} < %s", (cutoff,))
    except Exception as e:
        logging.warning(f"Purge expired soft-deleted records failed: {e}")


def purge_all_expired_deleted():
    """Global purge callable from the scheduler — not scoped to any user."""
    with get_db() as conn:
        cur = conn.cursor()
        _purge_expired_deleted(cur)


def get_history(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, similarity_min: Optional[float] = None, similarity_max: Optional[float] = None, group_id: Optional[str] = None) -> dict:
    """获取历史记录列表（不含完整配置，用于列表展示，不包含已删除的），支持分页和模糊搜索"""
    with get_db() as conn:
        cur = conn.cursor()
        extra_cond = ""
        extra_params = ()
        if keyword:
            extra_cond += " AND (task_name LIKE %s OR page_a_url LIKE %s OR page_b_url LIKE %s)"
            esc = _escape_like(keyword)
            extra_params += (f"%{esc}%", f"%{esc}%", f"%{esc}%")
        if similarity_min is not None:
            extra_cond += " AND similarity >= %s"
            extra_params += (similarity_min,)
        if similarity_max is not None:
            extra_cond += " AND similarity <= %s"
            extra_params += (similarity_max,)
        if group_id is not None:
            extra_cond += " AND group_id = %s"
            extra_params += (group_id,)
        if user_id:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM compare_history WHERE user_id=%s AND {NOT_DELETED}{extra_cond}", (user_id,) + extra_params)
        else:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM compare_history WHERE (user_id IS NULL OR user_id='') AND {NOT_DELETED}{extra_cond}", extra_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        if user_id:
            cur.execute(
                f"SELECT id, history_id, task_id, task_name, page_a_url, page_b_url, similarity, diff_pixel_count, group_id, created_at FROM compare_history WHERE user_id=%s AND {NOT_DELETED}{extra_cond} ORDER BY created_at DESC LIMIT %s OFFSET %s",
                (user_id,) + extra_params + (page_size, offset)
            )
        else:
            cur.execute(
                f"SELECT id, history_id, task_id, task_name, page_a_url, page_b_url, similarity, diff_pixel_count, group_id, created_at FROM compare_history WHERE (user_id IS NULL OR user_id='') AND {NOT_DELETED}{extra_cond} ORDER BY created_at DESC LIMIT %s OFFSET %s",
                extra_params + (page_size, offset)
            )
        result = []
        for r in cur.fetchall():
            r = _row_to_dict(r)
            if "id" in r and r["id"] is not None:
                r["id"] = str(r["id"])
            result.append(r)
        return {"items": result, "total": total, "page": page, "page_size": page_size}


def list_deleted_history(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    """获取已删除的历史记录列表，支持分页"""
    with get_db() as conn:
        cur = conn.cursor()
        if user_id:
            cur.execute("SELECT COUNT(*) AS cnt FROM compare_history WHERE user_id=%s AND is_deleted=1", (user_id,))
        else:
            cur.execute("SELECT COUNT(*) AS cnt FROM compare_history WHERE (user_id IS NULL OR user_id='') AND is_deleted=1")
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        if user_id:
            cur.execute(
                "SELECT * FROM compare_history WHERE user_id=%s AND is_deleted=1 ORDER BY created_at DESC LIMIT %s OFFSET %s",
                (user_id, page_size, offset)
            )
        else:
            cur.execute(
                "SELECT * FROM compare_history WHERE (user_id IS NULL OR user_id='') AND is_deleted=1 ORDER BY created_at DESC LIMIT %s OFFSET %s",
                (page_size, offset)
            )
        result = []
        for r in cur.fetchall():
            r = _parse_history_json(r)
            r["is_deleted"] = True
            result.append(r)
        return {"items": result, "total": total, "page": page, "page_size": page_size}


def restore_history(id: str, user_id: Optional[str] = None) -> bool:
    """恢复已删除的历史记录"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False
    with get_db() as conn:
        cur = conn.cursor()
        if user_id:
            cur.execute("UPDATE compare_history SET is_deleted=0 WHERE id=%s AND user_id=%s", (id_int, user_id))
        else:
            cur.execute("UPDATE compare_history SET is_deleted=0 WHERE id=%s AND (user_id IS NULL OR user_id='')", (id_int,))
        return cur.rowcount > 0


def get_history_detail(id: str, user_id: Optional[str] = None, include_deleted: bool = False) -> Optional[dict]:
    """获取历史记录详情（含完整配置），用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None
    with get_db() as conn:
        cur = conn.cursor()
        deleted_cond = "" if include_deleted else f"AND {NOT_DELETED}"
        if user_id:
            cur.execute(f"SELECT * FROM compare_history WHERE id=%s AND user_id=%s {deleted_cond}", (id_int, user_id))
        else:
            cur.execute(f"SELECT * FROM compare_history WHERE id=%s AND (user_id IS NULL OR user_id='') {deleted_cond}", (id_int,))
        row = cur.fetchone()
        return _parse_history_json(row) if row else None


def delete_history_record(id: str, user_id: Optional[str] = None) -> bool:
    """删除单条历史记录（软删除），用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False
    with get_db() as conn:
        cur = conn.cursor()
        now = time.time()
        if user_id:
            cur.execute(f"UPDATE compare_history SET is_deleted=1, deleted_at=%s WHERE id=%s AND user_id=%s AND {NOT_DELETED}", (now, id_int, user_id))
        else:
            cur.execute(f"UPDATE compare_history SET is_deleted=1, deleted_at=%s WHERE id=%s AND (user_id IS NULL OR user_id='') AND {NOT_DELETED}", (now, id_int,))
        return cur.rowcount > 0


def clear_history(user_id: Optional[str] = None):
    """清空历史记录（软删除）"""
    with get_db() as conn:
        cur = conn.cursor()
        now = time.time()
        if user_id:
            cur.execute(f"UPDATE compare_history SET is_deleted=1, deleted_at=%s WHERE user_id=%s AND {NOT_DELETED}", (now, user_id,))
        else:
            cur.execute(f"UPDATE compare_history SET is_deleted=1, deleted_at=%s WHERE (user_id IS NULL OR user_id='') AND {NOT_DELETED}", (now,))


# ==================== Scheduled Tasks ====================

def _parse_sched_json(row: dict) -> dict:
    row = _row_to_dict(row)
    row["page_a"] = json.loads(row["page_a"]) if row.get("page_a") else {}
    row["page_b"] = json.loads(row["page_b"]) if row.get("page_b") else {}
    row["viewport"] = json.loads(row["viewport"]) if row.get("viewport") else {}
    row["full_page"] = bool(row.get("full_page", 1))
    row["scroll_before_capture"] = bool(row.get("scroll_before_capture", 0))
    row["enabled"] = bool(row.get("enabled", 1))
    row["notify_on_failure"] = bool(row.get("notify_on_failure", 0))
    row["notify_on_threshold"] = bool(row.get("notify_on_threshold", 0))
    if "id" in row and row["id"] is not None:
        row["id"] = str(row["id"])
    row["is_deleted"] = bool(row.get("is_deleted", 0))
    row["user_id"] = row.get("user_id") or ""
    # Parse ignore_regions from JSON string
    ir_raw = row.get("ignore_regions")
    if ir_raw and isinstance(ir_raw, str):
        try:
            row["ignore_regions"] = json.loads(ir_raw)
        except (json.JSONDecodeError, TypeError):
            row["ignore_regions"] = []
    elif not ir_raw:
        row["ignore_regions"] = []
    # Parse ignore_images fields
    row["ignore_images"] = bool(row.get("ignore_images", 0))
    iis_raw = row.get("ignore_image_selectors")
    if iis_raw and isinstance(iis_raw, str):
        try:
            row["ignore_image_selectors"] = json.loads(iis_raw)
        except (json.JSONDecodeError, TypeError):
            row["ignore_image_selectors"] = []
    elif not iis_raw:
        row["ignore_image_selectors"] = []
    # Parse notify recipient lists
    for key in ("notify_user_open_ids", "notify_chat_ids", "shared_user_ids"):
        raw = row.get(key)
        if raw and isinstance(raw, str):
            try:
                row[key] = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                row[key] = []
        elif not raw:
            row[key] = []
    if not row.get("last_run_at"):
        row["last_run_at"] = None
        row["last_similarity"] = None
    return row


def list_scheduled_tasks(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, similarity_min: Optional[float] = None, similarity_max: Optional[float] = None, enabled: Optional[bool] = None, group_id: Optional[str] = None) -> dict:
    """获取定时任务列表（不包含已删除的），支持分页和模糊搜索"""
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        extra_cond = ""
        extra_params = ()
        if keyword:
            extra_cond += " AND name LIKE %s"
            extra_params += (f"%{_escape_like(keyword)}%",)
        if similarity_min is not None:
            extra_cond += " AND last_similarity IS NOT NULL AND last_similarity >= %s"
            extra_params += (similarity_min,)
        if similarity_max is not None:
            extra_cond += " AND last_similarity IS NOT NULL AND last_similarity <= %s"
            extra_params += (similarity_max,)
        if enabled is not None:
            extra_cond += " AND enabled = %s"
            extra_params += (1 if enabled else 0,)
        if group_id is not None:
            extra_cond += " AND group_id = %s"
            extra_params += (group_id,)
        cur.execute(f"SELECT COUNT(*) AS cnt FROM scheduled_tasks WHERE {uf_cond} AND {NOT_DELETED}{extra_cond}", uf_params + extra_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        cur.execute(f"SELECT * FROM scheduled_tasks WHERE {uf_cond} AND {NOT_DELETED}{extra_cond} ORDER BY created_at DESC LIMIT %s OFFSET %s", uf_params + extra_params + (page_size, offset))
        items = [_parse_sched_json(r) for r in cur.fetchall()]
        return {"items": items, "total": total, "page": page, "page_size": page_size}


def list_deleted_scheduled_tasks(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    """获取已删除的定时任务列表，支持分页"""
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT COUNT(*) AS cnt FROM scheduled_tasks WHERE {uf_cond} AND is_deleted=1", uf_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        cur.execute(f"SELECT * FROM scheduled_tasks WHERE {uf_cond} AND is_deleted=1 ORDER BY updated_at DESC LIMIT %s OFFSET %s", uf_params + (page_size, offset))
        result = []
        for r in cur.fetchall():
            r = _row_to_dict(r)
            r["is_deleted"] = bool(r.get("is_deleted", 0))
            result.append(_parse_sched_json(r))
        return {"items": result, "total": total, "page": page, "page_size": page_size}


def restore_scheduled_task(id: str, user_id: Optional[str] = None) -> bool:
    """恢复已删除的定时任务"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE scheduled_tasks SET is_deleted=0, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (time.time(), id_int) + uf_params)
        return cur.rowcount > 0


def get_scheduled_task(id: str, user_id: Optional[str] = None) -> Optional[dict]:
    """获取定时任务，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT * FROM scheduled_tasks WHERE id=%s AND {uf_cond} AND {NOT_DELETED}", (id_int,) + uf_params)
        row = cur.fetchone()
        return _parse_sched_json(row) if row else None


def create_scheduled_task(data: dict, user_id: Optional[str] = None) -> dict:
    now = time.time()
    task_id = data.get("id") or _new_id()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO scheduled_tasks (task_id, user_id, name, page_a, page_b, viewport,
                full_page, scroll_before_capture, threshold, interval_minutes, enabled,
                notify_on_failure, notify_on_threshold, feishu_webhook,
                notify_user_open_ids, notify_chat_ids, shared_user_ids,
                ignore_regions, ignore_images, ignore_image_selectors,
                created_at, updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            task_id, user_id or "", data["name"],
            json.dumps(data["page_a"], ensure_ascii=False),
            json.dumps(data["page_b"], ensure_ascii=False),
            json.dumps(data.get("viewport", {}), ensure_ascii=False),
            int(data.get("full_page", True)),
            int(data.get("scroll_before_capture", False)),
            data.get("threshold", 0.1),
            data.get("interval_minutes", 60),
            int(data.get("enabled", True)),
            int(data.get("notify_on_failure", False)),
            int(data.get("notify_on_threshold", False)),
            data.get("feishu_webhook") or "",
            json.dumps(data.get("notify_user_open_ids") or [], ensure_ascii=False),
            json.dumps(data.get("notify_chat_ids") or [], ensure_ascii=False),
            json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False),
            json.dumps(data.get("ignore_regions") or [], ensure_ascii=False),
            int(data.get("ignore_images", False)),
            json.dumps(data.get("ignore_image_selectors") or [], ensure_ascii=False),
            now, now,
        ))
        cur.execute("SELECT * FROM scheduled_tasks WHERE task_id=%s", (task_id,))
        row = cur.fetchone()
    return _parse_sched_json(row) if row else {}


def update_scheduled_task(id: str, data: dict, user_id: Optional[str] = None) -> Optional[dict]:
    """更新定时任务，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None

    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT id, user_id, shared_user_ids FROM scheduled_tasks WHERE id=%s AND {uf_cond}", (id_int,) + uf_params)
        existing = cur.fetchone()
        if not existing:
            return None
        # Only owner can modify shared_user_ids; shared users keep existing value
        is_owner = (not user_id) or (existing["user_id"] == user_id)
        if is_owner:
            shared_val = json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False)
        else:
            shared_val = existing.get("shared_user_ids") or "[]"
        cur.execute("""
            UPDATE scheduled_tasks SET name=%s, page_a=%s, page_b=%s, viewport=%s,
                full_page=%s, scroll_before_capture=%s, threshold=%s, interval_minutes=%s,
                enabled=%s, notify_on_failure=%s, notify_on_threshold=%s, feishu_webhook=%s,
                notify_user_open_ids=%s, notify_chat_ids=%s, shared_user_ids=%s,
                ignore_regions=%s, ignore_images=%s, ignore_image_selectors=%s,
                updated_at=%s WHERE id=%s
        """, (
            data["name"],
            json.dumps(data["page_a"], ensure_ascii=False),
            json.dumps(data["page_b"], ensure_ascii=False),
            json.dumps(data.get("viewport", {}), ensure_ascii=False),
            int(data.get("full_page", True)),
            int(data.get("scroll_before_capture", False)),
            data.get("threshold", 0.1),
            data.get("interval_minutes", 60),
            int(data.get("enabled", True)),
            int(data.get("notify_on_failure", False)),
            int(data.get("notify_on_threshold", False)),
            data.get("feishu_webhook") or "",
            json.dumps(data.get("notify_user_open_ids") or [], ensure_ascii=False),
            json.dumps(data.get("notify_chat_ids") or [], ensure_ascii=False),
            shared_val,
            json.dumps(data.get("ignore_regions") or [], ensure_ascii=False),
            int(data.get("ignore_images", False)),
            json.dumps(data.get("ignore_image_selectors") or [], ensure_ascii=False),
            time.time(), id_int,
        ))
    return get_scheduled_task(id, user_id)


def delete_scheduled_task(id: str, user_id: Optional[str] = None) -> bool:
    """删除定时任务（软删除），同时禁用任务"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False

    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE scheduled_tasks SET is_deleted=1, enabled=0, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (time.time(), id_int) + uf_params)
        if cur.rowcount > 0:
            return True
        cur.execute(f"SELECT id FROM scheduled_tasks WHERE id=%s AND {uf_cond}", (id_int,) + uf_params)
        return cur.fetchone() is not None


def toggle_scheduled_task(id: str, enabled: bool, user_id: Optional[str] = None) -> Optional[dict]:
    """切换定时任务状态，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None

    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE scheduled_tasks SET enabled=%s, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (int(enabled), time.time(), id_int) + uf_params)
        if cur.rowcount == 0:
            return None
    return get_scheduled_task(id, user_id)


def update_scheduled_task_last_run(id: str, similarity: float, user_id: Optional[str] = None):
    """更新定时任务的上次执行时间和相似度，用自增 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE scheduled_tasks SET last_run_at=%s, last_similarity=%s WHERE id=%s",
                    (time.time(), similarity, id_int))


# ==================== Scheduled Runs ====================

def save_scheduled_run(record: dict, user_id: Optional[str] = None):
    run_id = _new_id()
    with get_db() as conn:
        cur = conn.cursor()
        action_shots = record.get("action_screenshots") or []
        action_shots_json = json.dumps(action_shots, ensure_ascii=False) if action_shots else None

        cur.execute("""
            INSERT INTO scheduled_runs (run_id, task_id, user_id, task_name, similarity,
                diff_pixel_count, total_pixel_count, page_a_url, page_b_url,
                screenshot_a, screenshot_b, diff_image,
                screenshot_a_url, screenshot_b_url, diff_image_url,
                action_screenshots, error, created_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            run_id, record["task_id"], user_id or "", record.get("task_name", ""),
            record.get("similarity", 0), record.get("diff_pixel_count", 0),
            record.get("total_pixel_count", 0), record.get("page_a_url", "") or "",
            record.get("page_b_url", "") or "",
            "" if record.get("screenshot_a_url") else (record.get("screenshot_a") or ""),
            "" if record.get("screenshot_b_url") else (record.get("screenshot_b") or ""),
            "" if record.get("diff_image_url") else (record.get("diff_image") or ""),
            record.get("screenshot_a_url") or "",
            record.get("screenshot_b_url") or "",
            record.get("diff_image_url") or "",
            action_shots_json,
            record.get("error") or "", record.get("created_at", time.time()),
        ))
        _trim_runs(cur, "scheduled_runs", "id", record["task_id"])


def get_scheduled_runs(id: str, user_id: Optional[str] = None) -> List[dict]:
    """获取定时任务的执行记录，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return []
    
    # 先通过 id 查询 task_id (支持共享用户)
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT task_id FROM scheduled_tasks WHERE id=%s AND {uf_cond}", (id_int,) + uf_params)
        row = cur.fetchone()
        if not row:
            return []
        task_id = row["task_id"]

        cur.execute(
            "SELECT id, run_id, task_id, task_name, similarity, diff_pixel_count, "
            "total_pixel_count, page_a_url, page_b_url, "
            "screenshot_a_url, screenshot_b_url, diff_image_url, "
            "error, created_at, "
            "CASE WHEN action_screenshots IS NOT NULL AND action_screenshots != '' THEN 1 ELSE 0 END AS has_action_shots "
            "FROM scheduled_runs WHERE task_id=%s ORDER BY created_at DESC LIMIT %s",
            (task_id, MAX_RUNS_PER_TASK)
        )

        result = []
        for r in cur.fetchall():
            r = _row_to_dict(r)
            r["has_action_shots"] = bool(r.get("has_action_shots", 0))
            if "id" in r and r["id"] is not None:
                r["id"] = str(r["id"])
            result.append(r)
        return result


# ==================== Inspection Tasks ====================

def _parse_insp_json(row: dict) -> dict:
    row = _row_to_dict(row)
    row["page"] = json.loads(row["page"]) if row.get("page") else {}
    row["viewport"] = json.loads(row["viewport"]) if row.get("viewport") else {}
    row["full_page"] = bool(row.get("full_page", 1))
    row["scroll_before_capture"] = bool(row.get("scroll_before_capture", 0))
    row["enabled"] = bool(row.get("enabled", 1))
    row["notify_on_failure"] = bool(row.get("notify_on_failure", 0))
    row["notify_on_threshold"] = bool(row.get("notify_on_threshold", 0))
    if "id" in row and row["id"] is not None:
        row["id"] = str(row["id"])
    if "task_id" in row and row["task_id"] is not None:
        row["task_id"] = str(row["task_id"])
    row["is_deleted"] = bool(row.get("is_deleted", 0))
    row["user_id"] = row.get("user_id") or ""
    # Parse ignore_regions from JSON string
    ir_raw = row.get("ignore_regions")
    if ir_raw and isinstance(ir_raw, str):
        try:
            row["ignore_regions"] = json.loads(ir_raw)
        except (json.JSONDecodeError, TypeError):
            row["ignore_regions"] = []
    elif not ir_raw:
        row["ignore_regions"] = []
    # Parse ignore_images fields
    row["ignore_images"] = bool(row.get("ignore_images", 0))
    iis_raw = row.get("ignore_image_selectors")
    if iis_raw and isinstance(iis_raw, str):
        try:
            row["ignore_image_selectors"] = json.loads(iis_raw)
        except (json.JSONDecodeError, TypeError):
            row["ignore_image_selectors"] = []
    elif not iis_raw:
        row["ignore_image_selectors"] = []
    # Parse notify recipient lists
    for key in ("notify_user_open_ids", "notify_chat_ids", "shared_user_ids"):
        raw = row.get(key)
        if raw and isinstance(raw, str):
            try:
                row[key] = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                row[key] = []
        elif not raw:
            row[key] = []
    if not row.get("last_run_at"):
        row["last_run_at"] = None
        row["last_similarity"] = None
    return row


_INSP_TASK_COLS = ("id, task_id, user_id, name, page, viewport, full_page, scroll_before_capture, "
                   "threshold, wait_after_load, interval_minutes, enabled, notify_on_failure, "
                   "notify_on_threshold, feishu_webhook, notify_user_open_ids, notify_chat_ids, "
                   "shared_user_ids, is_deleted, last_run_at, last_similarity, "
                   "last_screenshot, ignore_regions, ignore_images, ignore_image_selectors, "
                   "group_id, created_at, updated_at")

_INSP_TASK_LIST_COLS = ("id, task_id, user_id, name, page, viewport, full_page, scroll_before_capture, "
                        "threshold, wait_after_load, interval_minutes, enabled, notify_on_failure, "
                        "notify_on_threshold, feishu_webhook, notify_user_open_ids, notify_chat_ids, "
                        "shared_user_ids, "
                        "is_deleted, last_run_at, last_similarity, "
                        "last_screenshot, ignore_regions, ignore_images, ignore_image_selectors, "
                        "group_id, created_at, updated_at")


def list_inspection_tasks(user_id: Optional[str] = None, page: int = 1, page_size: int = 10, keyword: Optional[str] = None, similarity_min: Optional[float] = None, similarity_max: Optional[float] = None, enabled: Optional[bool] = None, group_id: Optional[str] = None) -> dict:
    """获取巡检任务列表（不包含已删除的），支持分页和模糊搜索"""
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        extra_cond = ""
        extra_params = ()
        if keyword:
            extra_cond += " AND name LIKE %s"
            extra_params += (f"%{_escape_like(keyword)}%",)
        if similarity_min is not None:
            extra_cond += " AND last_similarity IS NOT NULL AND last_similarity >= %s"
            extra_params += (similarity_min,)
        if similarity_max is not None:
            extra_cond += " AND last_similarity IS NOT NULL AND last_similarity <= %s"
            extra_params += (similarity_max,)
        if enabled is not None:
            extra_cond += " AND enabled = %s"
            extra_params += (1 if enabled else 0,)
        if group_id is not None:
            extra_cond += " AND group_id = %s"
            extra_params += (group_id,)
        cur.execute(f"SELECT COUNT(*) AS cnt FROM inspection_tasks WHERE {uf_cond} AND {NOT_DELETED}{extra_cond}", uf_params + extra_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        cur.execute(f"SELECT {_INSP_TASK_LIST_COLS} FROM inspection_tasks WHERE {uf_cond} AND {NOT_DELETED}{extra_cond} ORDER BY created_at DESC LIMIT %s OFFSET %s", uf_params + extra_params + (page_size, offset))
        items = [_parse_insp_json(r) for r in cur.fetchall()]
        return {"items": items, "total": total, "page": page, "page_size": page_size}


def list_deleted_inspection_tasks(user_id: Optional[str] = None, page: int = 1, page_size: int = 10) -> dict:
    """获取已删除的巡检任务列表，支持分页"""
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT COUNT(*) AS cnt FROM inspection_tasks WHERE {uf_cond} AND is_deleted=1", uf_params)
        total = cur.fetchone()["cnt"]
        offset = (page - 1) * page_size
        cur.execute(f"SELECT {_INSP_TASK_LIST_COLS} FROM inspection_tasks WHERE {uf_cond} AND is_deleted=1 ORDER BY updated_at DESC LIMIT %s OFFSET %s", uf_params + (page_size, offset))
        result = []
        for r in cur.fetchall():
            r = _row_to_dict(r)
            r["is_deleted"] = bool(r.get("is_deleted", 0))
            result.append(_parse_insp_json(r))
        return {"items": result, "total": total, "page": page, "page_size": page_size}


def restore_inspection_task(id: str, user_id: Optional[str] = None) -> bool:
    """恢复已删除的巡检任务"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE inspection_tasks SET is_deleted=0, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (time.time(), id_int) + uf_params)
        return cur.rowcount > 0


def get_inspection_task(id: str, user_id: Optional[str] = None) -> Optional[dict]:
    """获取巡检任务，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT * FROM inspection_tasks WHERE id=%s AND {uf_cond} AND {NOT_DELETED}", (id_int,) + uf_params)
        row = cur.fetchone()
        return _parse_insp_json(row) if row else None


def create_inspection_task(data: dict, user_id: Optional[str] = None) -> dict:
    now = time.time()
    task_id = data.get("id") or _new_id()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO inspection_tasks (task_id, user_id, name, page, viewport,
                full_page, scroll_before_capture, threshold, wait_after_load,
                interval_minutes, enabled, notify_on_failure, notify_on_threshold,
                feishu_webhook, notify_user_open_ids, notify_chat_ids, shared_user_ids,
                ignore_regions, ignore_images, ignore_image_selectors,
                created_at, updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            task_id, user_id or "", data["name"],
            json.dumps(data["page"], ensure_ascii=False),
            json.dumps(data.get("viewport", {}), ensure_ascii=False),
            int(data.get("full_page", True)),
            int(data.get("scroll_before_capture", False)),
            data.get("threshold", 0.1),
            data.get("wait_after_load", 5000),
            data.get("interval_minutes", 60),
            int(data.get("enabled", True)),
            int(data.get("notify_on_failure", False)),
            int(data.get("notify_on_threshold", False)),
            data.get("feishu_webhook") or "",
            json.dumps(data.get("notify_user_open_ids") or [], ensure_ascii=False),
            json.dumps(data.get("notify_chat_ids") or [], ensure_ascii=False),
            json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False),
            json.dumps(data.get("ignore_regions") or [], ensure_ascii=False),
            int(data.get("ignore_images", False)),
            json.dumps(data.get("ignore_image_selectors") or [], ensure_ascii=False),
            now, now,
        ))
        cur.execute("SELECT * FROM inspection_tasks WHERE task_id=%s", (task_id,))
        row = cur.fetchone()
    return _parse_insp_json(row) if row else {}


def update_inspection_task(id: str, data: dict, user_id: Optional[str] = None) -> Optional[dict]:
    """更新巡检任务，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None

    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT id, user_id, shared_user_ids FROM inspection_tasks WHERE id=%s AND {uf_cond}", (id_int,) + uf_params)
        existing = cur.fetchone()
        if not existing:
            return None
        # Only owner can modify shared_user_ids; shared users keep existing value
        is_owner = (not user_id) or (existing["user_id"] == user_id)
        if is_owner:
            shared_val = json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False)
        else:
            shared_val = existing.get("shared_user_ids") or "[]"
        cur.execute("""
            UPDATE inspection_tasks SET name=%s, page=%s, viewport=%s,
                full_page=%s, scroll_before_capture=%s, threshold=%s, wait_after_load=%s,
                interval_minutes=%s, enabled=%s, notify_on_failure=%s, notify_on_threshold=%s,
                feishu_webhook=%s, notify_user_open_ids=%s, notify_chat_ids=%s, shared_user_ids=%s,
                ignore_regions=%s, ignore_images=%s, ignore_image_selectors=%s,
                updated_at=%s WHERE id=%s
        """, (
            data["name"],
            json.dumps(data["page"], ensure_ascii=False),
            json.dumps(data.get("viewport", {}), ensure_ascii=False),
            int(data.get("full_page", True)),
            int(data.get("scroll_before_capture", False)),
            data.get("threshold", 0.1),
            data.get("wait_after_load", 5000),
            data.get("interval_minutes", 60),
            int(data.get("enabled", True)),
            int(data.get("notify_on_failure", False)),
            int(data.get("notify_on_threshold", False)),
            data.get("feishu_webhook") or "",
            json.dumps(data.get("notify_user_open_ids") or [], ensure_ascii=False),
            json.dumps(data.get("notify_chat_ids") or [], ensure_ascii=False),
            shared_val,
            json.dumps(data.get("ignore_regions") or [], ensure_ascii=False),
            int(data.get("ignore_images", False)),
            json.dumps(data.get("ignore_image_selectors") or [], ensure_ascii=False),
            time.time(), id_int,
        ))
    return get_inspection_task(id, user_id)


def delete_inspection_task(id: str, user_id: Optional[str] = None) -> bool:
    """删除巡检任务（软删除），同时禁用任务"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False

    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE inspection_tasks SET is_deleted=1, enabled=0, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (time.time(), id_int) + uf_params)
        if cur.rowcount > 0:
            return True
        cur.execute(f"SELECT id FROM inspection_tasks WHERE id=%s AND {uf_cond}", (id_int,) + uf_params)
        return cur.fetchone() is not None


def toggle_inspection_task(id: str, enabled: bool, user_id: Optional[str] = None) -> Optional[dict]:
    """切换巡检任务状态，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None

    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE inspection_tasks SET enabled=%s, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (int(enabled), time.time(), id_int) + uf_params)
        if cur.rowcount == 0:
            return None
    return get_inspection_task(id, user_id)


def reset_inspection_baseline(id: str, user_id: Optional[str] = None) -> bool:
    """Reset inspection baseline screenshot so next run creates a new baseline."""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return False
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"UPDATE inspection_tasks SET last_screenshot='', last_similarity=0, updated_at=%s WHERE id=%s AND {uf_cond}",
                    (time.time(), id_int) + uf_params)
        return cur.rowcount > 0


def update_inspection_last_run(id: str, similarity: Optional[float], screenshot_b64: Optional[str]):
    """更新巡检任务的上次执行时间、相似度和截图，用自增 id 查询。
    screenshot_b64 can be a base64 string (uploaded to OSS) or an existing OSS URL (stored directly).
    """
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return
    sim_value = similarity if similarity is not None else None

    screenshot_url = None
    if screenshot_b64:
        if screenshot_b64.startswith("http"):
            # Already an OSS URL, store directly
            screenshot_url = screenshot_b64
        else:
            try:
                screenshot_url = oss_store.upload_screenshot(screenshot_b64, prefix="inspection_baselines")
            except Exception as e:
                print(f"[DB] Inspection baseline upload to OSS failed: {e}, storing empty")

    with get_db() as conn:
        cur = conn.cursor()
        now = time.time()
        if screenshot_url and sim_value is not None:
            cur.execute("UPDATE inspection_tasks SET last_run_at=%s, last_similarity=%s, last_screenshot=%s WHERE id=%s",
                        (now, sim_value, screenshot_url, id_int))
        elif screenshot_url:
            cur.execute("UPDATE inspection_tasks SET last_run_at=%s, last_similarity=0, last_screenshot=%s WHERE id=%s",
                        (now, screenshot_url, id_int))
        elif sim_value is not None:
            cur.execute("UPDATE inspection_tasks SET last_run_at=%s, last_similarity=%s WHERE id=%s",
                        (now, sim_value, id_int))
        else:
            cur.execute("UPDATE inspection_tasks SET last_run_at=%s WHERE id=%s",
                        (now, id_int))


# ==================== Inspection Runs ====================

def save_inspection_run(record: dict, user_id: Optional[str] = None):
    run_id = _new_id()
    with get_db() as conn:
        cur = conn.cursor()
        # action_screenshots 序列化为 JSON
        action_shots = record.get("action_screenshots") or []
        action_shots_json = json.dumps(action_shots, ensure_ascii=False) if action_shots else None

        cur.execute("""
            INSERT INTO inspection_runs (run_id, task_id, user_id, task_name, page_url,
                similarity, diff_pixel_count, total_pixel_count,
                screenshot_current, screenshot_previous, diff_image,
                screenshot_current_url, screenshot_previous_url, diff_image_url,
                action_screenshots, is_baseline, error, created_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            run_id, record["task_id"], user_id or "", record.get("task_name", ""),
            record.get("page_url", "") or "",
            record.get("similarity") if record.get("similarity") is not None else 0, record.get("diff_pixel_count", 0),
            record.get("total_pixel_count", 0),
            "" if record.get("screenshot_current_url") else (record.get("screenshot_current") or ""),
            "" if record.get("screenshot_previous_url") else (record.get("screenshot_previous") or ""),
            "" if record.get("diff_image_url") else (record.get("diff_image") or ""),
            record.get("screenshot_current_url") or "",
            record.get("screenshot_previous_url") or "",
            record.get("diff_image_url") or "",
            action_shots_json,
            int(record.get("is_baseline", False)),
            record.get("error") or "", record.get("created_at", time.time()),
        ))
        _trim_runs(cur, "inspection_runs", "id", record["task_id"])


def get_inspection_runs(id: str, user_id: Optional[str] = None) -> List[dict]:
    """获取巡检任务的执行记录，用 id 查询"""
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return []
    
    # 先通过 id 查询 task_id (支持共享用户)
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(f"SELECT task_id FROM inspection_tasks WHERE id=%s AND {uf_cond}", (id_int,) + uf_params)
        row = cur.fetchone()
        if not row:
            return []
        task_id = row["task_id"]
        
        cur.execute(
            "SELECT id, run_id, task_id, task_name, page_url, similarity, diff_pixel_count, "
            "total_pixel_count, is_baseline, "
            "screenshot_current_url, screenshot_previous_url, diff_image_url, "
            "error, created_at, "
            "CASE WHEN action_screenshots IS NOT NULL AND action_screenshots != '' THEN 1 ELSE 0 END AS has_action_shots "
            "FROM inspection_runs WHERE task_id=%s ORDER BY created_at DESC LIMIT %s",
            (task_id, MAX_RUNS_PER_TASK)
        )
        result = []
        for r in cur.fetchall():
            r = _row_to_dict(r)
            r["is_baseline"] = bool(r.get("is_baseline", 0))
            r["has_action_shots"] = bool(r.get("has_action_shots", 0))
            if "id" in r and r["id"] is not None:
                r["id"] = str(r["id"])
            result.append(r)
        return result


def get_run_action_shots(table: str, run_id: str) -> Optional[list]:
    """获取执行记录的操作步骤截图"""
    _ALLOWED = {"scheduled_runs", "inspection_runs"}
    if table not in _ALLOWED:
        return None
    try:
        run_id_int = int(run_id)
    except (ValueError, TypeError):
        return None
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT action_screenshots FROM {table} WHERE id=%s", (run_id_int,))
        row = cur.fetchone()
        if not row:
            return None
        val = row.get("action_screenshots") or ""
        if not val:
            return []
        try:
            return json.loads(val)
        except (json.JSONDecodeError, TypeError):
            return []


def get_task_id_by_id(table: str, id: str) -> Optional[str]:
    """通过自增 id 获取业务 task_id"""
    _ALLOWED_TABLES = {"scheduled_tasks", "inspection_tasks"}
    if table not in _ALLOWED_TABLES:
        print(f"[get_task_id_by_id] 非法 table 参数: {table}")
        return None
    try:
        id_int = int(id)
    except (ValueError, TypeError):
        return None
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT task_id FROM {table} WHERE id=%s", (id_int,))
        row = cur.fetchone()
        return row["task_id"] if row else None


# ==================== Scheduler Helpers ====================

def get_all_user_ids_with_tasks() -> List[Optional[str]]:
    """获取所有有启用的定时任务的 user_id（含 None）"""
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT DISTINCT user_id FROM scheduled_tasks WHERE enabled=1 AND {NOT_DELETED}")
        rows1 = cur.fetchall()
        cur.execute(f"SELECT DISTINCT user_id FROM inspection_tasks WHERE enabled=1 AND {NOT_DELETED}")
        rows2 = cur.fetchall()
        ids = set()
        for r in list(rows1) + list(rows2):
            ids.add(r["user_id"])
        return list(ids)


def get_run_image(table: str, run_id: str, field: str) -> Optional[str]:
    """获取单条运行记录的某个图片字段，返回 'url:...' 或 base64 字符串"""
    _ALLOWED = {
        "scheduled_runs": {"screenshot_a", "screenshot_b", "diff_image"},
        "inspection_runs": {"screenshot_current", "screenshot_previous", "diff_image"},
    }
    _URL_MAP = {
        "scheduled_runs": {"screenshot_a": "screenshot_a_url", "screenshot_b": "screenshot_b_url", "diff_image": "diff_image_url"},
        "inspection_runs": {"screenshot_current": "screenshot_current_url", "screenshot_previous": "screenshot_previous_url", "diff_image": "diff_image_url"},
    }
    if table not in _ALLOWED or field not in _ALLOWED[table]:
        print(f"[get_run_image] 非法参数: table={table}, field={field}")
        return None
    try:
        run_id_int = int(run_id)
    except (ValueError, TypeError):
        print(f"[get_run_image] run_id 非法: {run_id}")
        return None
    url_field = _URL_MAP.get(table, {}).get(field)
    with get_db() as conn:
        cur = conn.cursor()
        if url_field:
            cur.execute(f"SELECT {url_field}, {field} FROM {table} WHERE id=%s", (run_id_int,))
        else:
            cur.execute(f"SELECT {field} FROM {table} WHERE id=%s", (run_id_int,))
        row = cur.fetchone()
        if not row:
            print(f"[get_run_image] 记录不存在: table={table}, id={run_id_int}")
            return None
        # Prefer URL over base64
        url_val = row.get(url_field, "") if url_field else ""
        if url_val:
            return f"url:{url_val}"
        val = row.get(field)
        if val and len(val) > 10:
            return val
        print(f"[get_run_image] 数据为空: table={table}, id={run_id_int}, field={field}")
    return None


# ==================== Helpers ====================

def list_groups(user_id: str, group_type: str) -> List[dict]:
    """List all groups for a user filtered by type."""
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            f"SELECT group_id, name, type, sort_order, created_at FROM task_groups "
            f"WHERE user_id=%s AND type=%s AND {NOT_DELETED} ORDER BY sort_order ASC, created_at ASC",
            (user_id, group_type),
        )
        return [dict(r) for r in cur.fetchall()]


def create_group(name: str, group_type: str, user_id: str) -> dict:
    """Create a new group. Returns the created group dict."""
    gid = str(uuid.uuid4())
    now = time.time()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO task_groups (group_id, user_id, name, type, created_at) VALUES (%s,%s,%s,%s,%s)",
            (gid, user_id, name, group_type, now),
        )
        conn.commit()
    return {"group_id": gid, "name": name, "type": group_type, "created_at": now}


def update_group(group_id: str, name: str, user_id: str) -> bool:
    """Rename a group. Returns True if updated."""
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            f"UPDATE task_groups SET name=%s WHERE group_id=%s AND user_id=%s AND {NOT_DELETED}",
            (name, group_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_group(group_id: str, user_id: str) -> bool:
    """Soft-delete a group and reset group_id on all items in it."""
    with get_db() as conn:
        cur = conn.cursor()
        # Get the group type before deleting
        cur.execute(
            f"SELECT type FROM task_groups WHERE group_id=%s AND user_id=%s AND {NOT_DELETED}",
            (group_id, user_id),
        )
        row = cur.fetchone()
        if not row:
            return False
        group_type = row["type"]
        # Soft-delete the group
        cur.execute(
            f"UPDATE task_groups SET is_deleted=1 WHERE group_id=%s AND user_id=%s",
            (group_id, user_id),
        )
        # Reset group_id on items belonging to this group
        entry = _BATCH_TABLE_MAP.get(group_type)
        if entry:
            entity_table = entry[0]
            cur.execute(
                f"UPDATE {entity_table} SET group_id='' WHERE group_id=%s AND user_id=%s", (group_id, user_id)
            )
        conn.commit()
        return True


_BATCH_TABLE_MAP = {
    "scheduled": ("scheduled_tasks", "id"),
    "inspection": ("inspection_tasks", "id"),
    "token": ("tokens", "id"),
    "history": ("compare_history", "id"),
}


def batch_delete(entity_type: str, ids: List[str], user_id: str) -> int:
    """Batch soft-delete entities. Returns count of affected rows."""
    entry = _BATCH_TABLE_MAP.get(entity_type)
    if not entry or not ids:
        return 0
    table, id_col = entry
    placeholders = ",".join(["%s"] * len(ids))
    now = time.time()
    with get_db() as conn:
        cur = conn.cursor()
        if entity_type == "history":
            # compare_history uses deleted_at for purge timing
            cur.execute(
                f"UPDATE {table} SET is_deleted=1, deleted_at=%s WHERE {id_col} IN ({placeholders}) AND user_id=%s AND {NOT_DELETED}",
                (now, *ids, user_id),
            )
        elif entity_type in ("scheduled", "inspection"):
            # scheduled/inspection tasks also disable on delete
            cur.execute(
                f"UPDATE {table} SET is_deleted=1, enabled=0, updated_at=%s WHERE {id_col} IN ({placeholders}) AND user_id=%s AND {NOT_DELETED}",
                (now, *ids, user_id),
            )
        else:
            # tokens use updated_at
            cur.execute(
                f"UPDATE {table} SET is_deleted=1, updated_at=%s WHERE {id_col} IN ({placeholders}) AND user_id=%s AND {NOT_DELETED}",
                (now, *ids, user_id),
            )
        conn.commit()
        return cur.rowcount


def batch_move_group(entity_type: str, ids: List[str], group_id: str, user_id: str) -> int:
    """Batch move entities to a group. Empty group_id means 'ungrouped'."""
    entry = _BATCH_TABLE_MAP.get(entity_type)
    if not entry or not ids:
        return 0
    table, id_col = entry
    placeholders = ",".join(["%s"] * len(ids))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            f"UPDATE {table} SET group_id=%s WHERE {id_col} IN ({placeholders}) AND user_id=%s AND {NOT_DELETED}",
            (group_id, *ids, user_id),
        )
        conn.commit()
        return cur.rowcount


def batch_update_token(entity_type: str, ids: List[str], token_id: str,
                       target: str, user_id: str) -> int:
    """Batch update token_id in scheduled/inspection tasks' page JSON.
    target: 'a' (page_a only), 'b' (page_b only), 'both' (for scheduled), or ignored for inspection.
    Returns count of distinct tasks updated.
    """
    if entity_type not in ("scheduled", "inspection") or not ids:
        return 0
    table, id_col = _BATCH_TABLE_MAP[entity_type]
    uf_cond, uf_params = _user_filter(user_id)
    updated = 0
    with get_db() as conn:
        cur = conn.cursor()
        for task_id in ids:
            try:
                task_id_int = int(task_id)
            except (ValueError, TypeError):
                continue
            cur.execute(
                f"SELECT * FROM {table} WHERE {id_col}=%s AND {uf_cond} AND {NOT_DELETED}",
                (task_id_int,) + uf_params,
            )
            row = cur.fetchone()
            if not row:
                continue

            if entity_type == "scheduled":
                changed = False
                page_a = json.loads(row["page_a"]) if row.get("page_a") else {}
                page_b = json.loads(row["page_b"]) if row.get("page_b") else {}
                if target in ("a", "both"):
                    page_a["token_id"] = token_id
                    changed = True
                if target in ("b", "both"):
                    page_b["token_id"] = token_id
                    changed = True
                if changed:
                    cur.execute(
                        f"UPDATE {table} SET page_a=%s, page_b=%s WHERE {id_col}=%s",
                        (json.dumps(page_a, ensure_ascii=False),
                         json.dumps(page_b, ensure_ascii=False),
                         task_id_int),
                    )
                    updated += cur.rowcount
            else:
                page = json.loads(row["page"]) if row.get("page") else {}
                page["token_id"] = token_id
                cur.execute(
                    f"UPDATE {table} SET page=%s WHERE {id_col}=%s",
                    (json.dumps(page, ensure_ascii=False), task_id_int),
                )
                updated += cur.rowcount
        conn.commit()
    return updated


def batch_update_notify(entity_type: str, data: dict, user_id: str) -> int:
    """Batch update notification settings for scheduled/inspection tasks."""
    if entity_type not in ("scheduled", "inspection") or not data.get("ids"):
        return 0
    ids = data["ids"]
    placeholders = ",".join(["%s"] * len(ids))
    table, id_col = _BATCH_TABLE_MAP[entity_type]
    notify_user_open_ids = json.dumps(data.get("notify_user_open_ids") or [], ensure_ascii=False)
    notify_chat_ids = json.dumps(data.get("notify_chat_ids") or [], ensure_ascii=False)
    with get_db() as conn:
        cur = conn.cursor()
        uf_cond, uf_params = _user_filter(user_id)
        cur.execute(
            f"UPDATE {table} SET notify_on_failure=%s, notify_on_threshold=%s, "
            f"notify_user_open_ids=%s, notify_chat_ids=%s, feishu_webhook=%s "
            f"WHERE {id_col} IN ({placeholders}) AND {uf_cond} AND {NOT_DELETED}",
            (data.get("notify_on_failure", False),
             data.get("notify_on_threshold", False),
             notify_user_open_ids, notify_chat_ids,
             data.get("feishu_webhook", ""),
             *ids) + uf_params,
        )
        updated = cur.rowcount
        conn.commit()
    return updated


def batch_update_share(entity_type: str, data: dict, user_id: str) -> int:
    """Batch update shared_user_ids for scheduled/inspection/token entities. Owner only."""
    if entity_type not in ("scheduled", "inspection", "token") or not data.get("ids"):
        return 0
    ids = data["ids"]
    placeholders = ",".join(["%s"] * len(ids))
    table, id_col = _BATCH_TABLE_MAP[entity_type]
    shared_user_ids = json.dumps(data.get("shared_user_ids") or [], ensure_ascii=False)
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            f"UPDATE {table} SET shared_user_ids=%s "
            f"WHERE {id_col} IN ({placeholders}) AND user_id=%s AND {NOT_DELETED}",
            (shared_user_ids, *ids, user_id),
        )
        updated = cur.rowcount
        conn.commit()
    return updated


def _trim_runs(cur, table: str, id_column: str, task_id: str):
    """保留每个 task 最近 MAX_RUNS_PER_TASK 条记录"""
    _ALLOWED = {
        ("scheduled_runs", "id"),
        ("inspection_runs", "id"),
    }
    if (table, id_column) not in _ALLOWED:
        print(f"[_trim_runs] 非法参数: table={table}, id_column={id_column}")
        return
    cur.execute(f"SELECT COUNT(*) AS cnt FROM {table} WHERE task_id=%s", (task_id,))
    count = cur.fetchone()["cnt"]
    if count > MAX_RUNS_PER_TASK:
        excess = count - MAX_RUNS_PER_TASK
        cur.execute(f"""
            DELETE FROM {table} WHERE {id_column} IN (
                SELECT {id_column} FROM (
                    SELECT {id_column} FROM {table} WHERE task_id=%s ORDER BY created_at ASC LIMIT %s
                ) AS tmp
            )
        """, (task_id, excess))

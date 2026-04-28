-- UI Diff Tool 数据库建表语句 (MySQL)
-- 数据库名: udiff
-- 字符集: utf8mb4

CREATE DATABASE IF NOT EXISTS udiff DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE udiff;

-- 用户表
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户表';

-- Token 配置表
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
    is_deleted    TINYINT NOT NULL DEFAULT 0 COMMENT '是否删除(0-未删除,1-已删除)',
    created_at    DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
    updated_at    DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '更新时间戳',
    PRIMARY KEY (id),
    UNIQUE KEY uk_token_id (token_id),
    KEY idx_tokens_user (user_id),
    KEY idx_tokens_deleted (is_deleted)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Token配置表';

-- 对比历史表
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
    is_deleted           TINYINT NOT NULL DEFAULT 0 COMMENT '是否删除(0-未删除,1-已删除)',
    deleted_at           DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '软删除时间戳',
    created_at           DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '创建时间戳',
    PRIMARY KEY (id),
    UNIQUE KEY uk_history_id (history_id),
    KEY idx_history_user (user_id),
    KEY idx_history_deleted (is_deleted)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='对比历史表';

-- 定时对比任务表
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时对比任务表';

-- 定时对比执行记录表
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时对比执行记录表';

-- 定时巡检任务表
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时巡检任务表';

-- 定时巡检执行记录表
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时巡检执行记录表';

-- ========================================
-- 注意：以上 CREATE TABLE 语句已包含所有字段
-- 如果数据库是新建的，直接运行上面的 CREATE TABLE 即可
-- 如果是已有数据库需要更新，运行以下 ALTER TABLE 语句
-- ========================================

-- compare_history 表：检查 diff_image_url 是否存在，不存在则添加
-- ALTER TABLE compare_history ADD COLUMN diff_image_url VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '差异图OSS URL' AFTER screenshot_b_url;
-- ALTER TABLE compare_history ADD COLUMN is_deleted TINYINT NOT NULL DEFAULT 0 COMMENT '是否删除(0-未删除,1-已删除)';

-- scheduled_tasks 表：检查字段是否存在，不存在则添加
-- ALTER TABLE scheduled_tasks ADD COLUMN is_deleted TINYINT NOT NULL DEFAULT 0 COMMENT '是否删除(0-未删除,1-已删除)';
-- ALTER TABLE scheduled_tasks ADD COLUMN notify_on_failure TINYINT(1) NOT NULL DEFAULT 0 COMMENT '执行失败时通知(0-否,1-是)';
-- ALTER TABLE scheduled_tasks ADD COLUMN notify_on_threshold TINYINT(1) NOT NULL DEFAULT 0 COMMENT '相似度低于阈值时通知(0-否,1-是)';
-- ALTER TABLE scheduled_tasks ADD COLUMN feishu_webhook VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '飞书Webhook URL';

-- inspection_tasks 表：检查字段是否存在，不存在则添加
-- ALTER TABLE inspection_tasks ADD COLUMN is_deleted TINYINT NOT NULL DEFAULT 0 COMMENT '是否删除(0-未删除,1-已删除)';
-- ALTER TABLE inspection_tasks ADD COLUMN notify_on_failure TINYINT(1) NOT NULL DEFAULT 0 COMMENT '执行失败时通知(0-否,1-是)';
-- ALTER TABLE inspection_tasks ADD COLUMN notify_on_threshold TINYINT(1) NOT NULL DEFAULT 0 COMMENT '相似度低于阈值时通知(0-否,1-是)';
-- ALTER TABLE inspection_tasks ADD COLUMN feishu_webhook VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '飞书Webhook URL';

-- threshold 字段从 DECIMAL(4,4) 扩展为 DECIMAL(5,4)，默认值改为 0.1（差异容忍度）
ALTER TABLE compare_history MODIFY COLUMN threshold DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异';
ALTER TABLE scheduled_tasks MODIFY COLUMN threshold DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异';
ALTER TABLE inspection_tasks MODIFY COLUMN threshold DECIMAL(5,4) NOT NULL DEFAULT 0.1000 COMMENT '差异容忍度(0~1)，0.1表示允许10%差异';

-- Composite index for soft-delete purge (is_deleted + timestamp)
-- Run manually if index doesn't exist:
-- CREATE INDEX idx_history_deleted_deletedat ON compare_history (is_deleted, deleted_at);
-- CREATE INDEX idx_tokens_deleted_updated ON tokens (is_deleted, updated_at);
-- CREATE INDEX idx_sched_deleted_updated ON scheduled_tasks (is_deleted, updated_at);
-- CREATE INDEX idx_insp_deleted_updated ON inspection_tasks (is_deleted, updated_at);

-- compare_history: add deleted_at column for accurate purge cutoff
-- Run manually on existing databases:
-- ALTER TABLE compare_history ADD COLUMN deleted_at DECIMAL(16,6) NOT NULL DEFAULT 0 COMMENT '软删除时间戳' AFTER is_deleted;

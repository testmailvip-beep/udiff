"""
UI Diff Tool - Data Models
定义所有请求/响应的数据模型
"""
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional, Dict, Literal
from enum import Enum
import time
import uuid


class SelectorType(str, Enum):
    """选择器类型"""
    CSS = "css"
    XPATH = "xpath"
    TEXT = "text"
    ID = "id"
    TEST_ID = "test_id"


class ActionType(str, Enum):
    """支持的页面操作类型"""
    CLICK = "click"
    INPUT = "input"
    HOVER = "hover"
    SCROLL = "scroll"
    WAIT = "wait"
    SELECT = "select"
    PRESS_KEY = "press_key"
    SCREENSHOT = "screenshot"


class HeaderItem(BaseModel):
    """HTTP Header 项"""
    key: str = Field(..., description="Header 名称, 如 Authorization")
    value: str = Field(..., description="Header 值")


class CookieItem(BaseModel):
    """Cookie 项"""
    name: str
    value: str
    domain: Optional[str] = None
    path: Optional[str] = "/"
    httpOnly: Optional[bool] = False
    secure: Optional[bool] = False
    sameSite: Optional[str] = "Lax"
    expires: Optional[float] = None


class ActionStep(BaseModel):
    """页面操作步骤"""
    type: ActionType = Field(..., description="操作类型")
    selector: Optional[str] = Field(None, description="元素选择器")
    selector_type: SelectorType = Field(SelectorType.CSS, description="选择器类型: css/xpath/text/id/test_id")
    value: Optional[str] = Field(None, description="输入值/按键名")
    delay: Optional[int] = Field(500, description="操作后等待时间(ms)")
    x: Optional[int] = Field(None, description="X 坐标 (用于滚动)")
    y: Optional[int] = Field(None, description="Y 坐标 (用于滚动)")
    wait_for_navigation: bool = Field(False, description="操作后等待页面跳转完成")
    description: Optional[str] = Field(None, description="步骤描述")


class ViewportConfig(BaseModel):
    """视口配置"""
    width: int = Field(1920, description="视口宽度")
    height: int = Field(1080, description="视口高度")
    device_scale_factor: float = Field(1.0, description="设备缩放因子")


class IgnoreRegion(BaseModel):
    """Region to ignore during comparison"""
    x: int = Field(..., description="Left position (px)")
    y: int = Field(..., description="Top position (px)")
    width: int = Field(..., description="Region width (px)")
    height: int = Field(..., description="Region height (px)")
    label: Optional[str] = Field(None, description="Label for this region (e.g., 'timestamp', 'ad banner')")


class PageConfig(BaseModel):
    """单个页面的配置"""
    url: str = Field(..., description="页面 URL")
    headers: Optional[List[HeaderItem]] = Field(default_factory=list, description="自定义 HTTP Headers")
    cookies: Optional[List[CookieItem]] = Field(default_factory=list, description="Cookies")
    token_id: Optional[str] = Field(None, description="使用已保存的 Token ID")
    actions: Optional[List[ActionStep]] = Field(default_factory=list, description="页面操作步骤")
    wait_for: Optional[str] = Field(None, description="等待特定选择器出现")
    wait_timeout: Optional[int] = Field(10000, description="等待超时时间(ms)")


class CompareRequest(BaseModel):
    """对比请求"""
    page_a: PageConfig = Field(..., description="页面 A 配置")
    page_b: PageConfig = Field(..., description="页面 B 配置")
    viewport: Optional[ViewportConfig] = Field(default_factory=ViewportConfig, description="视口配置")
    full_page: bool = Field(True, description="是否截取完整页面")
    scroll_before_capture: bool = Field(False, description="截图前自动下滑到底部以加载懒加载内容")
    threshold: float = Field(0.1, ge=0, le=1, description="差异容忍度 (0-1)，例如 0.1 表示允许 10% 差异")
    wait_after_load: int = Field(3000, description="页面加载后额外等待时间(毫秒), SPA 建议 5000~15000")
    task_name: Optional[str] = Field(None, description="任务名称")
    ignore_regions: Optional[List[IgnoreRegion]] = Field(default_factory=list, description="Regions to ignore during comparison")
    ignore_images: bool = Field(False, description="Ignore all image/video/canvas elements during comparison")
    ignore_image_selectors: Optional[List[str]] = Field(default_factory=list, description="CSS selectors for image elements to ignore")
class SegmentCompare(BaseModel):
    """单个视口区域的逐段对比结果"""
    index: int = Field(..., description="段序号 (从 0 开始)")
    scroll_y: int = Field(0, description="该段在页面中的 Y 偏移量")
    screenshot_a: str = Field(..., description="页面 A 该段截图 (base64)")
    screenshot_b: str = Field(..., description="页面 B 该段截图 (base64)")
    diff_image: str = Field(..., description="该段差异图 (base64)")
    similarity: float = Field(..., description="该段相似度百分比")
    diff_pixel_count: int = Field(0)
    total_pixel_count: int = Field(0)


class CompareResult(BaseModel):
    """对比结果"""
    task_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    task_name: Optional[str] = None
    screenshot_a: str = Field(..., description="页面 A 截图 (base64)")
    screenshot_b: str = Field(..., description="页面 B 截图 (base64)")
    diff_image: str = Field(..., description="差异图 (base64)")
    screenshot_a_url: Optional[str] = Field(None, description="页面 A 截图 OSS URL")
    screenshot_b_url: Optional[str] = Field(None, description="页面 B 截图 OSS URL")
    diff_image_url: Optional[str] = Field(None, description="差异图 OSS URL")
    similarity: float = Field(..., description="相似度百分比")
    diff_pixel_count: int = Field(0, description="差异像素数")
    total_pixel_count: int = Field(0, description="总像素数")
    page_a_url: str = ""
    page_b_url: str = ""
    segments: Optional[List[SegmentCompare]] = Field(default_factory=list, description="分段对比结果")
    logs: List[str] = Field(default_factory=list, description="操作日志")
    created_at: float = Field(default_factory=time.time)
    metadata: Optional[Dict] = Field(default_factory=dict)


class TokenProfile(BaseModel):
    """Token 配置档案"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="配置名称")

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v):
        return str(v) if v is not None else v
    description: Optional[str] = Field("", description="描述")
    headers: Optional[List[HeaderItem]] = Field(default_factory=list, description="自定义 Headers")
    cookies: Optional[List[CookieItem]] = Field(default_factory=list, description="Cookies")
    local_storage: Optional[Dict[str, str]] = Field(default_factory=dict, description="LocalStorage 数据")
    domain: Optional[str] = Field(None, description="适用域名")
    shared_user_ids: Optional[List[str]] = Field(default_factory=list, description="被授权用户ID列表")
    user_id: Optional[str] = Field(None, description="创建者用户ID")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    group_id: str = Field("", description="所属分组ID")


class TokenProfileCreate(BaseModel):
    """创建 Token 配置请求"""
    name: str
    description: Optional[str] = ""
    headers: Optional[List[HeaderItem]] = Field(default_factory=list)
    cookies: Optional[List[CookieItem]] = Field(default_factory=list)
    local_storage: Optional[Dict[str, str]] = Field(default_factory=dict)
    domain: Optional[str] = None
    shared_user_ids: Optional[List[str]] = Field(default_factory=list)


# ========== 自动登录模型 ==========

class PreLoginAction(BaseModel):
    """登录前需要执行的操作"""
    type: str = Field("click", description="操作类型: click / check / input")
    selector: str = Field(..., description="元素选择器")
    selector_type: SelectorType = Field(SelectorType.CSS, description="选择器类型: css/xpath/text/id/test_id")
    value: Optional[str] = Field(None, description="输入值 (type=input 时使用)")
    description: Optional[str] = Field("", description="操作描述, 如: 勾选同意协议")


class AutoLoginRequest(BaseModel):
    """自动登录请求：用 Playwright 模拟登录，抓取登录态"""
    name: str = Field(..., description="Token 配置名称")
    login_url: str = Field(..., description="登录页面 URL")
    username: str = Field(..., description="用户名/邮箱")
    password: str = Field(..., description="密码")
    username_selector: str = Field(
        "", description="用户名输入框选择器 (留空则自动检测)")
    username_selector_type: SelectorType = Field(SelectorType.CSS, description="用户名选择器类型")
    password_selector: str = Field(
        "", description="密码输入框选择器 (留空则自动检测)")
    password_selector_type: SelectorType = Field(SelectorType.CSS, description="密码选择器类型")
    submit_selector: str = Field(
        "", description="提交按钮选择器 (留空则自动检测)")
    submit_selector_type: SelectorType = Field(SelectorType.CSS, description="提交按钮选择器类型")
    pre_login_actions: List[PreLoginAction] = Field(
        default_factory=list, description="登录前操作: 勾选复选框、点击同意按钮等")
    wait_after_login: int = Field(5000, description="登录后等待时间(ms)")
    success_indicator: Optional[str] = Field(
        None, description="登录成功标志: URL 包含的字符串或页面元素选择器")
    domain: Optional[str] = Field(None, description="适用域名")
    description: Optional[str] = Field("", description="描述")
    viewport_width: int = Field(1920, description="视口宽度")
    viewport_height: int = Field(1080, description="视口高度")


class AutoLoginResult(BaseModel):
    """自动登录结果"""
    success: bool
    message: str
    token_id: Optional[str] = None
    screenshot: Optional[str] = Field(None, description="登录后截图 (base64)")
    cookies_count: int = 0
    local_storage_count: int = 0
    headers_count: int = 0
    logs: List[str] = Field(default_factory=list)


# ========== 定时任务模型 ==========

class ScheduledTask(BaseModel):
    """定时对比任务"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    user_id: Optional[str] = Field(None, description="创建者用户ID")
    name: str = Field(..., description="任务名称")

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v):
        return str(v) if v is not None else v
    page_a: PageConfig = Field(..., description="页面 A 配置")
    page_b: PageConfig = Field(..., description="页面 B 配置")
    viewport: Optional[ViewportConfig] = Field(default_factory=ViewportConfig)
    full_page: bool = Field(True)
    scroll_before_capture: bool = Field(False, description="截图前自动下滑")
    threshold: float = Field(0.1, ge=0, le=1)
    ignore_regions: Optional[List[IgnoreRegion]] = Field(default_factory=list, description="Regions to ignore during comparison")
    ignore_images: bool = Field(False, description="Ignore all image/video/canvas elements during comparison")
    ignore_image_selectors: Optional[List[str]] = Field(default_factory=list, description="CSS selectors for image elements to ignore")
    interval_minutes: int = Field(60, description="执行间隔 (分钟)")
    enabled: bool = Field(True, description="是否启用")
    last_run_at: Optional[float] = Field(None, description="上次执行时间")
    last_similarity: Optional[float] = Field(None, description="上次执行相似度")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    # 飞书通知相关
    notify_on_failure: bool = Field(False, description="执行失败时通知")
    notify_on_threshold: bool = Field(False, description="差异超过容忍度时通知")
    feishu_webhook: Optional[str] = Field(None, description="飞书机器人 Webhook 地址")
    notify_user_open_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标用户open_id列表")
    notify_chat_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标群聊chat_id列表")
    # 共享授权
    shared_user_ids: Optional[List[str]] = Field(default_factory=list, description="被授权用户ID列表")
    # 软删除
    is_deleted: bool = Field(False, description="是否已删除")
    # 分组
    group_id: str = Field("", description="所属分组ID")


class ScheduledTaskCreate(BaseModel):
    """创建/更新定时任务请求"""
    name: str
    page_a: PageConfig
    page_b: PageConfig
    viewport: Optional[ViewportConfig] = Field(default_factory=ViewportConfig)
    full_page: bool = True
    scroll_before_capture: bool = False
    threshold: float = Field(0.1, ge=0, le=1)
    ignore_regions: Optional[List[IgnoreRegion]] = Field(default_factory=list, description="Regions to ignore during comparison")
    ignore_images: bool = Field(False, description="Ignore all image/video/canvas elements during comparison")
    ignore_image_selectors: Optional[List[str]] = Field(default_factory=list, description="CSS selectors for image elements to ignore")
    interval_minutes: int = Field(60, ge=1, description="最小 1 分钟")
    enabled: bool = True
    # 飞书通知相关
    notify_on_failure: bool = Field(False, description="执行失败时通知")
    notify_on_threshold: bool = Field(False, description="差异超过容忍度时通知")
    feishu_webhook: Optional[str] = Field(None, description="飞书机器人 Webhook 地址")
    notify_user_open_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标用户open_id列表")
    notify_chat_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标群聊chat_id列表")
    # 共享授权
    shared_user_ids: Optional[List[str]] = Field(default_factory=list, description="被授权用户ID列表")
    # 分组
    group_id: Optional[str] = Field(None, description="所属分组ID")


class ScheduledRunRecord(BaseModel):
    """定时任务执行记录"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v):
        return str(v) if v is not None else v
    task_id: str
    task_name: str
    similarity: float
    diff_pixel_count: int = 0
    total_pixel_count: int = 0
    page_a_url: str = ""
    page_b_url: str = ""
    screenshot_a: Optional[str] = Field(None, description="base64")
    screenshot_b: Optional[str] = Field(None, description="base64")
    diff_image: Optional[str] = Field(None, description="base64")
    screenshot_a_url: Optional[str] = Field(None, description="OSS URL")
    screenshot_b_url: Optional[str] = Field(None, description="OSS URL")
    diff_image_url: Optional[str] = Field(None, description="OSS URL")
    action_screenshots: Optional[List[Dict]] = Field(default_factory=list, description="操作步骤截图列表")
    error: Optional[str] = None
    created_at: float = Field(default_factory=time.time)


# ========== 定时巡检模型 ==========

class InspectionTask(BaseModel):
    """定时巡检任务：监控单个页面随时间的 UI 变化"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    user_id: Optional[str] = Field(None, description="创建者用户ID")
    name: str = Field(..., description="任务名称")

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v):
        return str(v) if v is not None else v
    page: PageConfig = Field(..., description="被巡检页面配置")
    viewport: Optional[ViewportConfig] = Field(default_factory=ViewportConfig)
    full_page: bool = Field(True)
    scroll_before_capture: bool = Field(False, description="截图前自动下滑")
    threshold: float = Field(0.1, ge=0, le=1)
    wait_after_load: int = Field(5000, description="页面加载后等待时间(毫秒)")
    ignore_regions: Optional[List[IgnoreRegion]] = Field(default_factory=list, description="Regions to ignore during comparison")
    ignore_images: bool = Field(False, description="Ignore all image/video/canvas elements during comparison")
    ignore_image_selectors: Optional[List[str]] = Field(default_factory=list, description="CSS selectors for image elements to ignore")
    interval_minutes: int = Field(60, description="执行间隔 (分钟)")
    enabled: bool = Field(True, description="是否启用")
    last_run_at: Optional[float] = Field(None)
    last_similarity: Optional[float] = Field(None)
    last_screenshot: Optional[str] = Field(None, description="上次截图 OSS URL（作为下次对比基线）")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    # 飞书通知相关
    notify_on_failure: bool = Field(False, description="执行失败时通知")
    notify_on_threshold: bool = Field(False, description="差异超过容忍度时通知")
    feishu_webhook: Optional[str] = Field(None, description="飞书机器人 Webhook 地址")
    notify_user_open_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标用户open_id列表")
    notify_chat_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标群聊chat_id列表")
    # 共享授权
    shared_user_ids: Optional[List[str]] = Field(default_factory=list, description="被授权用户ID列表")
    # 软删除
    is_deleted: bool = Field(False, description="是否已删除")
    # 分组
    group_id: str = Field("", description="所属分组ID")


class InspectionTaskCreate(BaseModel):
    """创建/更新巡检任务请求"""
    name: str
    page: PageConfig
    viewport: Optional[ViewportConfig] = Field(default_factory=ViewportConfig)
    full_page: bool = True
    scroll_before_capture: bool = False
    threshold: float = Field(0.1, ge=0, le=1)
    wait_after_load: int = Field(5000, ge=100)
    ignore_regions: Optional[List[IgnoreRegion]] = Field(default_factory=list, description="Regions to ignore during comparison")
    ignore_images: bool = Field(False, description="Ignore all image/video/canvas elements during comparison")
    ignore_image_selectors: Optional[List[str]] = Field(default_factory=list, description="CSS selectors for image elements to ignore")
    interval_minutes: int = Field(60, ge=1, description="最小 1 分钟")
    enabled: bool = True
    # 飞书通知相关
    notify_on_failure: bool = Field(False, description="执行失败时通知")
    notify_on_threshold: bool = Field(False, description="差异超过容忍度时通知")
    feishu_webhook: Optional[str] = Field(None, description="飞书机器人 Webhook 地址")
    notify_user_open_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标用户open_id列表")
    notify_chat_ids: Optional[List[str]] = Field(default_factory=list, description="通知目标群聊chat_id列表")
    # 共享授权
    shared_user_ids: Optional[List[str]] = Field(default_factory=list, description="被授权用户ID列表")
    # 分组
    group_id: Optional[str] = Field(None, description="所属分组ID")


class InspectionRunRecord(BaseModel):
    """巡检执行记录"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    task_id: str

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v):
        return str(v) if v is not None else v
    task_name: str
    page_url: str = ""
    similarity: Optional[float] = Field(None, description="与上次截图的相似度，首次执行为 None")
    diff_pixel_count: int = 0
    total_pixel_count: int = 0
    screenshot_current: Optional[str] = Field(None, description="本次截图 base64")
    screenshot_previous: Optional[str] = Field(None, description="上次截图 base64")
    diff_image: Optional[str] = Field(None, description="差异图 base64")
    screenshot_current_url: Optional[str] = Field(None, description="本次截图 OSS URL")
    screenshot_previous_url: Optional[str] = Field(None, description="上次截图 OSS URL")
    diff_image_url: Optional[str] = Field(None, description="差异图 OSS URL")
    action_screenshots: Optional[List[Dict]] = Field(default_factory=list, description="操作步骤截图列表")
    is_baseline: bool = Field(False, description="是否为基线（首次执行）")
    error: Optional[str] = None
    created_at: float = Field(default_factory=time.time)


# ==================== Group & Batch Models ====================

class GroupCreate(BaseModel):
    """创建分组"""
    name: str = Field(..., min_length=1, max_length=255)
    type: Literal["scheduled", "inspection", "token", "history"]


class GroupUpdate(BaseModel):
    """重命名分组"""
    name: str = Field(..., min_length=1, max_length=255)


class BatchDelete(BaseModel):
    """批量删除"""
    ids: List[str] = Field(..., min_length=1, max_length=500)


class BatchMove(BaseModel):
    """批量移动到分组"""
    ids: List[str] = Field(..., min_length=1, max_length=500)
    group_id: str = Field("", description="Target group_id, empty = ungrouped")


class BatchToken(BaseModel):
    """批量修改Token"""
    ids: List[str] = Field(..., min_length=1, max_length=500)
    token_id: str = Field(...)
    target: str = Field("both", description="a/b/both for scheduled tasks, ignored for inspections")


class BatchNotify(BaseModel):
    """批量修改通知设置"""
    ids: List[str] = Field(..., min_length=1, max_length=500)
    notify_on_failure: bool = False
    notify_on_threshold: bool = False
    notify_user_open_ids: List[str] = Field(default_factory=list)
    notify_chat_ids: List[str] = Field(default_factory=list)
    feishu_webhook: str = ""


class BatchShare(BaseModel):
    """批量修改授权用户"""
    ids: List[str] = Field(..., min_length=1, max_length=500)
    shared_user_ids: List[str] = Field(default_factory=list)

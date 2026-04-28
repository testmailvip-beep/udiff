"""
日志模块
提供结构化日志输出，支持 trace ID（请求追踪 ID）
"""
import os
import time
import uuid
import json
from typing import Optional, Any
from functools import wraps
import threading

# 日志级别
LEVEL_DEBUG = "DEBUG"
LEVEL_INFO = "INFO"
LEVEL_WARNING = "WARNING"
LEVEL_ERROR = "ERROR"

# 当前环境
ENV = os.environ.get("ENV", "dev")


class LogContext:
    """日志上下文，包含 trace ID 等信息"""
    
    def __init__(self, trace_id: str = None, user_id: str = None, **extra):
        self.trace_id = trace_id or self._generate_trace_id()
        self.user_id = user_id
        self.extra = extra
    
    def _generate_trace_id(self) -> str:
        """生成 trace ID"""
        return f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
    
    def to_dict(self) -> dict:
        result = {"trace_id": self.trace_id}
        if self.user_id:
            result["user_id"] = self.user_id
        result.update(self.extra)
        return result
    
    def __repr__(self):
        return f"LogContext(trace_id={self.trace_id}, user_id={self.user_id})"


# 全局日志配置
_log_lock = threading.Lock()
_log_handlers = []


def add_handler(handler):
    """添加日志处理器"""
    with _log_lock:
        _log_handlers.append(handler)


def _get_handlers():
    """获取日志处理器列表"""
    return list(_log_handlers)


class ConsoleHandler:
    """控制台日志处理器"""
    
    def emit(self, level: str, msg: str, ctx: LogContext):
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        ctx_str = json.dumps(ctx.to_dict(), ensure_ascii=False)
        print(f"[{timestamp}] [{level}] [{ctx_str}] {msg}")


class JsonHandler:
    """JSON 格式日志处理器"""
    
    def emit(self, level: str, msg: str, ctx: LogContext):
        log_entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "level": level,
            "trace_id": ctx.trace_id,
            "message": msg,
        }
        if ctx.user_id:
            log_entry["user_id"] = ctx.user_id
        if ctx.extra:
            log_entry["extra"] = ctx.extra
        print(json.dumps(log_entry, ensure_ascii=False))


# 默认添加控制台处理器
add_handler(ConsoleHandler())


def _log(level: str, msg: str, ctx: Optional[LogContext] = None, **kwargs):
    """内部日志输出"""
    if ctx is None:
        ctx = LogContext(**kwargs)
    
    for handler in _get_handlers():
        try:
            handler.emit(level, msg, ctx)
        except Exception as e:
            print(f"Log handler error: {e}")


def CtxInfo(ctx: LogContext, msg: str, **kwargs):
    """输出信息日志"""
    _log(LEVEL_INFO, msg, ctx, **kwargs)


def CtxWarning(ctx: LogContext, msg: str, **kwargs):
    """输出警告日志"""
    _log(LEVEL_WARNING, msg, ctx, **kwargs)


def CtxError(ctx: LogContext, msg: str, **kwargs):
    """输出错误日志"""
    _log(LEVEL_ERROR, msg, ctx, **kwargs)


def CtxDebug(ctx: LogContext, msg: str, **kwargs):
    """输出调试日志"""
    if ENV == "dev":
        _log(LEVEL_DEBUG, msg, ctx, **kwargs)


def Info(msg: str, **kwargs):
    """输出信息日志（无上下文）"""
    _log(LEVEL_INFO, msg, None, **kwargs)


def Warning(msg: str, **kwargs):
    """输出警告日志（无上下文）"""
    _log(LEVEL_WARNING, msg, None, **kwargs)


def Error(msg: str, **kwargs):
    """输出错误日志（无上下文）"""
    _log(LEVEL_ERROR, msg, None, **kwargs)


def Debug(msg: str, **kwargs):
    """输出调试日志（无上下文）"""
    if ENV == "dev":
        _log(LEVEL_DEBUG, msg, None, **kwargs)


def GetTraceFromCtx(ctx) -> str:
    """
    从请求上下文获取 trace ID
    用于模拟 Go 版本的 mccCommon.GetTraceFromCtx
    """
    if ctx is None:
        return LogContext().trace_id
    
    # 如果 ctx 已经是 LogContext
    if isinstance(ctx, LogContext):
        return ctx.trace_id
    
    # 如果是 FastAPI Request 对象
    if hasattr(ctx, "state") and hasattr(ctx.state, "trace_id"):
        return ctx.state.trace_id
    
    # 如果是字典
    if isinstance(ctx, dict):
        return ctx.get("trace_id", LogContext().trace_id)
    
    return LogContext().trace_id


def GetLogContext(ctx = None, user_id: str = None, **extra) -> LogContext:
    """
    获取日志上下文
    自动从请求中提取 trace ID
    """
    trace_id = GetTraceFromCtx(ctx)
    return LogContext(trace_id=trace_id, user_id=user_id, **extra)


class RequestLogMiddleware:
    """FastAPI 请求日志中间件"""
    
    def __init__(self, app):
        self.app = app
    
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        
        # 生成或提取 trace ID
        trace_id = None
        headers = dict(scope.get("headers", []))
        
        # 从请求头获取 trace ID
        if b"x-trace-id" in headers:
            trace_id = headers[b"x-trace-id"].decode("utf-8")
        elif b"trace-id" in headers:
            trace_id = headers[b"trace-id"].decode("utf-8")
        
        if not trace_id:
            trace_id = LogContext().trace_id
        
        # 创建日志上下文并挂载到 scope
        scope["log_context"] = LogContext(trace_id=trace_id)
        
        await self.app(scope, receive, send)

"""
UI Diff Tool - FastAPI 主服务
提供 RESTful API 和前端静态文件服务
支持飞书 OAuth 登录与用户数据隔离
"""
import os
import time
import asyncio
import urllib.parse
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Cookie, Request, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.middleware.cors import CORSMiddleware

from models import (
    CompareRequest, CompareResult, TokenProfile,
    TokenProfileCreate, PageConfig, ViewportConfig,
    ScheduledTask, ScheduledTaskCreate, ScheduledRunRecord,
    InspectionTask, InspectionTaskCreate, InspectionRunRecord,
    AutoLoginRequest, AutoLoginResult,
    GroupCreate, GroupUpdate, BatchDelete, BatchMove, BatchToken, BatchNotify, BatchShare,
)
import token_store
import diff_engine
import scheduler
import config
import user_store
import feishu_auth
import admin_config
import database as db
import oss_store
import log

SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")


@asynccontextmanager
async def lifespan(app):
    # 跳过自动建表，如有需要可设置 INIT_DB=1 启用
    if os.environ.get("INIT_DB", "0") == "1":
        db.init_db()
    scheduler.start_scheduler()
    yield
    scheduler.stop_scheduler()


app = FastAPI(
    title="UI Diff Tool",
    description="页面可视化对比工具 - 支持飞书登录、Headers、Token 注入与页面操作对比",
    version="1.1.0",
    lifespan=lifespan,
)

_cors_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=("*" not in _cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)

# 添加请求日志中间件
from starlette.middleware.base import BaseHTTPMiddleware

class LogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # 生成或获取 trace ID
        trace_id = request.headers.get("X-Trace-Id") or request.headers.get("x-trace-id")
        if not trace_id:
            trace_id = log.LogContext().trace_id
        
        # 将 trace_id 存储到 request.state 中，供后续处理函数使用
        request.state.trace_id = trace_id
        
        # 创建日志上下文
        ctx = log.LogContext(trace_id=trace_id)
        
        # 记录请求开始
        log.CtxInfo(ctx, f"请求开始: {request.method} {request.url.path}")
        
        try:
            response = await call_next(request)
            log.CtxInfo(ctx, f"请求完成: {request.method} {request.url.path} - {response.status_code}")
            # 在响应头中添加 trace ID
            response.headers["X-Trace-Id"] = trace_id
            return response
        except Exception as e:
            log.CtxError(ctx, f"请求异常: {request.method} {request.url.path} - {str(e)}")
            raise

app.add_middleware(LogMiddleware)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


# ========== 认证依赖 ==========

def _get_user_id_from_cookie(udiff_session: Optional[str] = Cookie(None)) -> Optional[str]:
    """从 cookie 解析 user_id，未登录返回 None"""
    if not udiff_session:
        return None
    return user_store.verify_session_token(udiff_session)


async def get_current_user_id(udiff_session: Optional[str] = Cookie(None)) -> Optional[str]:
    """
    获取当前用户 ID，必须通过飞书登录。
    飞书未配置时返回 503，未登录时返回 401。
    """
    if not config.is_auth_enabled():
        raise HTTPException(status_code=503, detail="飞书认证未配置，请联系管理员配置后使用")
    uid = _get_user_id_from_cookie(udiff_session)
    if not uid:
        raise HTTPException(status_code=401, detail="未登录，请先通过飞书登录")
    return uid


def _check_is_admin(user_id: Optional[str]) -> bool:
    """检查当前用户是否为管理员"""
    if not user_id:
        print(f"[Admin] user_id 为空")
        return False
    user = user_store.get_user(user_id)
    if not user:
        print(f"[Admin] 用户不存在: {user_id}")
        return False
    print(f"[Admin] 管理员列表: {admin_config.get_admin_list()}")
    print(f"[Admin] 用户信息: name={user.get('name')}, email={user.get('email')}, user_id={user.get('user_id')}, open_id={user.get('open_id')}")
    return admin_config.is_admin(
        user_name=user.get("name", ""),
        email=user.get("email", ""),
        user_id=user.get("user_id", ""),
        open_id=user.get("open_id", ""),
    )


# ========== 静态文件 ==========

@app.get("/")
async def serve_index():
    return FileResponse(
        os.path.join(STATIC_DIR, "index.html"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ========== 飞书认证 API ==========

@app.get("/api/auth/status")
async def auth_status(udiff_session: Optional[str] = Cookie(None)):
    """检查认证状态：是否启用飞书登录、当前用户信息"""
    auth_enabled = config.is_auth_enabled()
    user = None
    if auth_enabled and udiff_session:
        uid = user_store.verify_session_token(udiff_session)
        if uid:
            user = user_store.get_user(uid)
    is_admin = False
    if user:
        is_admin = admin_config.is_admin(
            user_name=user.get("name", ""),
            email=user.get("email", ""),
            user_id=user.get("user_id", ""),
            open_id=user.get("open_id", ""),
        )

    return {
        "auth_enabled": auth_enabled,
        "logged_in": user is not None,
        "is_admin": is_admin,
        "user": {
            "id": user["id"],
            "name": user["name"],
            "en_name": user.get("en_name", ""),
            "avatar_url": user.get("avatar_url", ""),
            "email": user.get("email", ""),
            "open_id": user.get("open_id", ""),
        } if user else None,
    }


@app.get("/api/auth/feishu/login")
async def feishu_login(request: Request):
    """跳转到飞书 OAuth 授权页面"""
    cfg = config.get_feishu_config()
    if not cfg["app_id"] or not cfg["app_secret"]:
        raise HTTPException(400, "飞书应用未配置，请先在设置中配置 App ID 和 App Secret")

    host = request.headers.get("host", "")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    if host:
        callback_url = f"{scheme}://{host}/api/auth/feishu/callback"
    else:
        callback_url = f"{str(request.base_url).rstrip('/')}/api/auth/feishu/callback"
    print(f"[Auth] redirect_uri = {callback_url}")
    redirect_uri = urllib.parse.quote(callback_url, safe="")
    authorize_url = feishu_auth.build_authorize_url(cfg["app_id"], redirect_uri)
    return RedirectResponse(authorize_url)


@app.get("/api/auth/feishu/callback")
async def feishu_callback(code: str = Query(...)):
    """飞书 OAuth 回调：交换授权码获取用户信息，创建会话"""
    cfg = config.get_feishu_config()
    if not cfg["app_id"] or not cfg["app_secret"]:
        raise HTTPException(400, "飞书应用未配置")

    try:
        feishu_user = await feishu_auth.exchange_code_for_user(
            cfg["app_id"], cfg["app_secret"], code
        )
    except Exception as e:
        print(f"[Auth] 飞书回调失败: {e}")
        raise HTTPException(400, f"飞书登录失败: {str(e)}")

    tenant_key = feishu_user.get("tenant_key", "")
    print(f"[Auth] 用户登录: name={feishu_user.get('name')}, "
          f"open_id={feishu_user.get('open_id')}, tenant_key={tenant_key}")

    allowed = cfg.get("allowed_tenant_key", "")
    if allowed and tenant_key != allowed:
        print(f"[Auth] 组织校验失败: 期望 {allowed}, 实际 {tenant_key}")
        raise HTTPException(403, "当前账号不属于授权组织，无法登录")

    user = user_store.get_or_create_user(feishu_user)
    token = user_store.create_session_token(user["id"])

    response = RedirectResponse("/", status_code=302)
    response.set_cookie(
        key="udiff_session",
        value=token,
        max_age=config.SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )
    return response


@app.post("/api/auth/logout")
async def logout():
    """注销登录"""
    response = JSONResponse({"ok": True})
    response.delete_cookie("udiff_session")
    return response


# ========== 管理员管理 API ==========

@app.get("/api/settings/admins")
async def get_admins(user_id: Optional[str] = Depends(get_current_user_id)):
    """获取管理员列表，仅管理员可见"""
    if not _check_is_admin(user_id):
        raise HTTPException(403, "仅管理员可访问")
    return {"admins": admin_config.get_admin_list()}


@app.post("/api/settings/admins")
async def save_admins(body: dict, user_id: Optional[str] = Depends(get_current_user_id)):
    """保存管理员列表，仅管理员可操作"""
    if not _check_is_admin(user_id):
        raise HTTPException(403, "仅管理员可操作")
    admins = body.get("admins", [])
    if isinstance(admins, str):
        admins = [a.strip() for a in admins.split(",") if a.strip()]
    admin_config.save_admin_list(admins)
    return {"ok": True, "admins": admins}


# ========== 飞书配置 API（管理用） ==========

@app.get("/api/settings/feishu")
async def get_feishu_settings(udiff_session: Optional[str] = Cookie(None)):
    """获取飞书配置（脱敏）。飞书未配置时允许匿名访问（引导配置），配置后仅管理员可见"""
    if config.is_auth_enabled():
        uid = _get_user_id_from_cookie(udiff_session)
        if not uid or not _check_is_admin(uid):
            raise HTTPException(403, "仅管理员可访问此设置")
    cfg = config.get_feishu_config()
    return {
        "app_id": cfg["app_id"],
        "has_secret": bool(cfg["app_secret"]),
        "allowed_tenant_key": cfg.get("allowed_tenant_key", ""),
    }


@app.post("/api/settings/feishu")
async def save_feishu_settings(body: dict, udiff_session: Optional[str] = Cookie(None)):
    """保存飞书配置。飞书未配置时允许匿名访问（首次引导），配置后仅管理员可操作"""
    if config.is_auth_enabled():
        uid = _get_user_id_from_cookie(udiff_session)
        if not uid or not _check_is_admin(uid):
            raise HTTPException(403, "仅管理员可修改此设置")
    app_id = body.get("app_id", "").strip()
    app_secret = body.get("app_secret", "").strip()
    allowed_tenant_key = body.get("allowed_tenant_key", "").strip()
    if not app_id or not app_secret:
        raise HTTPException(400, "请填写 App ID 和 App Secret")
    config.save_feishu_config(app_id, app_secret, allowed_tenant_key)
    return {"ok": True, "message": "飞书配置已保存，页面刷新后生效"}


@app.get("/api/users")
async def api_list_users(user_id: Optional[str] = Depends(get_current_user_id)):
    """List registered users for notification recipient picker (max 500)"""
    users = user_store.list_users()[:500]
    return [{"id": u.get("id"), "open_id": u.get("open_id"), "name": u.get("name", ""), "avatar_url": u.get("avatar_url", "")} for u in users if u.get("open_id")]


@app.get("/api/feishu/chats")
async def api_feishu_chats(user_id: Optional[str] = Depends(get_current_user_id)):
    """List chats the Feishu bot has joined"""
    import feishu_notify
    try:
        chats = await feishu_notify.list_bot_chats()
        return {"items": chats, "error": None}
    except Exception as e:
        print(f"[API] 获取飞书群列表失败: {e}")
        return {"items": [], "error": str(e)}


# ========== 对比 API ==========

@app.post("/api/compare", response_model=CompareResult)
async def compare_pages(request: CompareRequest, req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    
    log.CtxInfo(ctx, f"开始对比任务: {request.task_name}, 页面A: {request.page_a.url}, 页面B: {request.page_b.url}")
    
    try:
        result = await diff_engine.run_comparison(request, user_id=user_id)

        # 合并 request 和 result 数据，用于保存历史记录
        history_data = request.model_dump()
        history_data.update({
            "screenshot_a_url": result.screenshot_a_url,
            "screenshot_b_url": result.screenshot_b_url,
            "diff_image_url": result.diff_image_url,
        })

        # 保存历史记录失败不影响对比结果返回
        try:
            db.add_history({
                "task_id": result.task_id,
                "task_name": result.task_name,
                "page_a_url": result.page_a_url,
                "page_b_url": result.page_b_url,
                "similarity": result.similarity,
                "diff_pixel_count": result.diff_pixel_count,
                "created_at": result.created_at,
            }, history_data, user_id)
        except Exception as history_err:
            log.CtxWarning(ctx, f"保存历史记录失败: {str(history_err)}, 但对比结果已返回")

        log.CtxInfo(ctx, f"对比完成: {request.task_name}, 相似度: {result.similarity}%")
        
        return result
    except Exception as e:
        log.CtxError(ctx, f"对比失败: {request.task_name}, 错误: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"对比失败: {str(e)}")


@app.post("/api/quick-compare")
async def quick_compare(
    req: Request,
    url_a: str = Query(...),
    url_b: str = Query(...),
    user_id: Optional[str] = Depends(get_current_user_id),
):
    request = CompareRequest(
        page_a=PageConfig(url=url_a),
        page_b=PageConfig(url=url_b),
    )
    return await compare_pages(request, req, user_id)


# ========== Token 管理 API ==========

@app.get("/api/tokens")
async def list_tokens(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), keyword: Optional[str] = Query(None, max_length=100), group_id: Optional[str] = Query(None), user_id: Optional[str] = Depends(get_current_user_id)):
    return token_store.list_tokens(user_id, page, page_size, keyword=keyword, group_id=group_id)


@app.get("/api/tokens/deleted")
async def list_deleted_tokens(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), user_id: Optional[str] = Depends(get_current_user_id)):
    return token_store.list_deleted_tokens(user_id, page, page_size)


@app.post("/api/tokens", response_model=TokenProfile)
async def create_token(profile: TokenProfileCreate, req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"创建 Token: {profile.name}")
    result = token_store.create_token(profile, user_id)
    log.CtxInfo(ctx, f"创建 Token 成功: {profile.name}, id: {result.id}")
    return result


@app.post("/api/tokens/{id}/restore")
async def restore_token(id: str, req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"恢复 Token: {id}")
    if token_store.restore_token(id, user_id):
        log.CtxInfo(ctx, f"恢复 Token 成功: {id}")
        return {"message": "恢复成功", "id": id}
    log.CtxError(ctx, f"恢复 Token 失败: {id}")
    raise HTTPException(status_code=404, detail="Token 配置不存在")


@app.get("/api/tokens/{id}", response_model=TokenProfile)
async def get_token(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    token = token_store.get_token(id, user_id)
    if not token:
        raise HTTPException(status_code=404, detail="Token 配置不存在")
    return token


@app.put("/api/tokens/{id}", response_model=TokenProfile)
async def update_token(id: str, profile: TokenProfileCreate, req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"更新 Token: {id}, name: {profile.name}")
    result = token_store.update_token(id, profile, user_id)
    if not result:
        log.CtxError(ctx, f"更新 Token 失败: {id}")
        raise HTTPException(status_code=404, detail="Token 配置不存在")
    log.CtxInfo(ctx, f"更新 Token 成功: {id}")
    return result


@app.delete("/api/tokens/{id}")
async def delete_token(id: str, req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"删除 Token: {id}")
    if token_store.delete_token(id, user_id):
        log.CtxInfo(ctx, f"删除 Token 成功: {id}")
        return {"message": "删除成功", "id": id}
    log.CtxError(ctx, f"删除 Token 失败: {id}")
    raise HTTPException(status_code=404, detail="Token 配置不存在")


@app.post("/api/auto-login", response_model=AutoLoginResult)
async def auto_login(request: AutoLoginRequest, req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"自动登录: {request.name}, URL: {request.login_url}")
    try:
        result = await diff_engine.auto_login(request, user_id=user_id)
        log.CtxInfo(ctx, f"自动登录成功: {request.name}")
        return result
    except Exception as e:
        log.CtxError(ctx, f"自动登录失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"自动登录失败: {str(e)}")


# ========== OSS 图片代理 ==========

@app.get("/api/oss-debug")
async def oss_debug(user_id: Optional[str] = Depends(get_current_user_id)):
    """OSS 连接诊断，检查是否能正常访问 OSS"""
    info = await asyncio.get_event_loop().run_in_executor(
        None, oss_store.check_oss_health
    )
    return info


@app.get("/api/oss-proxy")
async def oss_image_proxy(url: str = Query(..., description="OSS 图片 URL"), user_id: Optional[str] = Depends(get_current_user_id)):
    """通过后端代理访问 OSS 图片，避免跨域和权限问题"""
    print(f"[oss-proxy] 收到请求: url={url}")
    oss_key = oss_store.extract_oss_key(url)
    if not oss_key:
        print(f"[oss-proxy] 无法提取 oss key, url={url}")
        raise HTTPException(status_code=400, detail="无效的 OSS URL")

    print(f"[oss-proxy] 提取到 key={oss_key}, 准备下载")
    import mimetypes
    content_type, _ = mimetypes.guess_type(oss_key)
    if not content_type:
        content_type = "image/png"

    data = await asyncio.get_event_loop().run_in_executor(
        None, oss_store.download_object, oss_key
    )
    if data is None:
        print(f"[oss-proxy] 下载失败: key={oss_key}")
        raise HTTPException(status_code=404, detail="图片不存在")

    print(f"[oss-proxy] 下载成功: key={oss_key}, size={len(data)}, type={content_type}")
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=86400",
            "Access-Control-Allow-Origin": "*",
        },
    )


# ========== 历史记录 API ==========

@app.get("/api/history")
async def get_history(req: Request, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), keyword: Optional[str] = Query(None, max_length=100), similarity_min: Optional[float] = Query(None, ge=0, le=100), similarity_max: Optional[float] = Query(None, ge=0, le=100), group_id: Optional[str] = Query(None), user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, "获取历史记录列表")
    return db.get_history(user_id, page, page_size, keyword=keyword, similarity_min=similarity_min, similarity_max=similarity_max, group_id=group_id)


@app.get("/api/history/deleted")
async def list_deleted_history(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), user_id: Optional[str] = Depends(get_current_user_id)):
    """获取已删除的历史记录列表"""
    return db.list_deleted_history(user_id, page, page_size)


@app.post("/api/history/{id}/restore")
async def restore_history(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """恢复已删除的历史记录"""
    if db.restore_history(id, user_id):
        return {"message": "恢复成功", "id": id}
    raise HTTPException(status_code=404, detail="历史记录不存在")


@app.get("/api/history/{id}")
async def get_history_detail(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """获取历史记录详情（含完整参数）"""
    detail = db.get_history_detail(id, user_id)
    if not detail:
        raise HTTPException(status_code=404, detail="历史记录不存在")
    print(f"[history detail] id={id}, screenshot_a_url={detail.get('screenshot_a_url', '(字段不存在)')}, "
          f"screenshot_b_url={detail.get('screenshot_b_url', '(字段不存在)')}, "
          f"diff_image_url={detail.get('diff_image_url', '(字段不存在)')}")
    for _f in ("screenshot_a_url", "screenshot_b_url", "diff_image_url"):
        _v = detail.get(_f)
        if _v and isinstance(_v, str) and _v.startswith("http"):
            detail[_f] = f"/api/oss-proxy?url={urllib.parse.quote(_v, safe='')}"
    return detail


@app.delete("/api/history/{id}")
async def delete_history(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """删除单条历史记录"""
    if db.delete_history_record(id, user_id):
        return {"message": "删除成功", "id": id}
    raise HTTPException(status_code=404, detail="历史记录不存在")


@app.delete("/api/history")
async def clear_history(user_id: Optional[str] = Depends(get_current_user_id)):
    db.clear_history(user_id)
    return {"message": "历史已清空"}


# ========== 定时任务 API ==========

@app.get("/api/scheduled-tasks")
async def list_scheduled_tasks(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), keyword: Optional[str] = Query(None, max_length=100), similarity_min: Optional[float] = Query(None, ge=0, le=100), similarity_max: Optional[float] = Query(None, ge=0, le=100), enabled: Optional[bool] = Query(None), group_id: Optional[str] = Query(None), user_id: Optional[str] = Depends(get_current_user_id)):
    if similarity_min is not None and similarity_max is not None and similarity_min > similarity_max:
        raise HTTPException(status_code=422, detail="similarity_min must be <= similarity_max")
    return scheduler.list_tasks(user_id, page, page_size, keyword=keyword, similarity_min=similarity_min, similarity_max=similarity_max, enabled=enabled, group_id=group_id)


@app.get("/api/scheduled-tasks/deleted")
async def list_deleted_scheduled_tasks(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), user_id: Optional[str] = Depends(get_current_user_id)):
    """获取已删除的定时任务列表"""
    return scheduler.list_deleted_tasks(user_id, page, page_size)


@app.post("/api/scheduled-tasks/{id}/restore")
async def restore_scheduled_task(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """恢复已删除的定时任务"""
    if scheduler.restore_task(id, user_id):
        return {"message": "恢复成功", "id": id}
    raise HTTPException(status_code=404, detail="定时任务不存在")


@app.get("/api/scheduled-tasks/{id}", response_model=ScheduledTask)
async def get_scheduled_task(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    task = scheduler.get_task(id, user_id)
    if not task:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    return task


@app.post("/api/scheduled-tasks", response_model=ScheduledTask)
async def create_scheduled_task(req: ScheduledTaskCreate, http_req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(http_req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"创建定时任务: {req.name}")
    try:
        result = scheduler.create_task(req, user_id)
        log.CtxInfo(ctx, f"创建定时任务成功: {req.name}, id: {result.id}")
        return result
    except Exception as e:
        log.CtxError(ctx, f"创建定时任务失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"创建失败: {str(e)}")


@app.put("/api/scheduled-tasks/{id}", response_model=ScheduledTask)
async def update_scheduled_task(id: str, req: ScheduledTaskCreate, http_req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(http_req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"更新定时任务: {id}, name: {req.name}")
    result = scheduler.update_task(id, req, user_id)
    if not result:
        log.CtxError(ctx, f"更新定时任务失败: {id}")
        raise HTTPException(status_code=404, detail="定时任务不存在")
    log.CtxInfo(ctx, f"更新定时任务成功: {id}")
    return result


@app.delete("/api/scheduled-tasks/{id}")
async def delete_scheduled_task(id: str, http_req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(http_req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"删除定时任务: {id}")
    if scheduler.delete_task(id, user_id):
        log.CtxInfo(ctx, f"删除定时任务成功: {id}")
        return {"message": "删除成功", "id": id}
    log.CtxError(ctx, f"删除定时任务失败: {id}")
    raise HTTPException(status_code=404, detail="定时任务不存在")


@app.patch("/api/scheduled-tasks/{id}/toggle")
async def toggle_scheduled_task(id: str, enabled: bool = Query(...), user_id: Optional[str] = Depends(get_current_user_id)):
    result = scheduler.toggle_task(id, enabled, user_id)
    if not result:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    return result


@app.post("/api/scheduled-tasks/{id}/run")
async def run_scheduled_task_now(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    task = scheduler.get_task(id, user_id)
    if not task:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    try:
        # Use task owner's user_id for execution so token lookup works for shared users
        exec_uid = task.user_id or user_id
        record = await scheduler.execute_task(task, exec_uid)
        return record.model_dump(exclude={"screenshot_a", "screenshot_b", "diff_image"})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"执行失败: {str(e)}")


@app.get("/api/scheduled-tasks/{id}/runs")
async def get_task_runs(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    return scheduler.get_runs(id, user_id)


# ========== 定时巡检 ==========

@app.get("/api/inspections")
async def list_inspections(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), keyword: Optional[str] = Query(None, max_length=100), similarity_min: Optional[float] = Query(None, ge=0, le=100), similarity_max: Optional[float] = Query(None, ge=0, le=100), enabled: Optional[bool] = Query(None), group_id: Optional[str] = Query(None), user_id: Optional[str] = Depends(get_current_user_id)):
    if similarity_min is not None and similarity_max is not None and similarity_min > similarity_max:
        raise HTTPException(status_code=422, detail="similarity_min must be <= similarity_max")
    result = scheduler.list_inspections(user_id, page, page_size, keyword=keyword, similarity_min=similarity_min, similarity_max=similarity_max, enabled=enabled, group_id=group_id)
    result["items"] = [t.model_dump(exclude={"last_screenshot"}) for t in result["items"]]
    return result


@app.get("/api/inspections/deleted")
async def list_deleted_inspections(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100), user_id: Optional[str] = Depends(get_current_user_id)):
    """获取已删除的巡检任务列表"""
    result = scheduler.list_deleted_inspections(user_id, page, page_size)
    result["items"] = [t.model_dump(exclude={"last_screenshot"}) for t in result["items"]]
    return result


@app.post("/api/inspections/{id}/restore")
async def restore_inspection(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """恢复已删除的巡检任务"""
    if scheduler.restore_inspection(id, user_id):
        return {"message": "恢复成功", "id": id}
    raise HTTPException(404, "巡检任务不存在")


@app.get("/api/inspections/{id}")
async def get_inspection(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    task = scheduler.get_inspection(id, user_id)
    if not task:
        raise HTTPException(404, "巡检任务不存在")
    return task.model_dump(exclude={"last_screenshot"})


@app.post("/api/inspections")
async def create_inspection(req: InspectionTaskCreate, http_req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(http_req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"创建巡检任务: {req.name}")
    try:
        result = scheduler.create_inspection(req, user_id)
        log.CtxInfo(ctx, f"创建巡检任务成功: {req.name}, id: {result.id}")
        return result.model_dump(exclude={"last_screenshot"})
    except Exception as e:
        log.CtxError(ctx, f"创建巡检任务失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"创建失败: {str(e)}")


@app.put("/api/inspections/{id}")
async def update_inspection(id: str, req: InspectionTaskCreate, http_req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(http_req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"更新巡检任务: {id}, name: {req.name}")
    task = scheduler.update_inspection(id, req, user_id)
    if not task:
        log.CtxError(ctx, f"更新巡检任务失败: {id}")
        raise HTTPException(404, "巡检任务不存在")
    log.CtxInfo(ctx, f"更新巡检任务成功: {id}")
    return task.model_dump(exclude={"last_screenshot"})


@app.delete("/api/inspections/{id}")
async def delete_inspection(id: str, http_req: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    trace_id = getattr(http_req.state, "trace_id", None) or "unknown"
    ctx = log.LogContext(trace_id=trace_id, user_id=user_id)
    log.CtxInfo(ctx, f"删除巡检任务: {id}")
    if not scheduler.delete_inspection(id, user_id):
        log.CtxError(ctx, f"删除巡检任务失败: {id}")
        raise HTTPException(404, "巡检任务不存在")
    log.CtxInfo(ctx, f"删除巡检任务成功: {id}")
    return {"message": "删除成功", "id": id}


@app.patch("/api/inspections/{id}/toggle")
async def toggle_inspection(id: str, enabled: bool = Query(...), user_id: Optional[str] = Depends(get_current_user_id)):
    task = scheduler.toggle_inspection(id, enabled, user_id)
    if not task:
        raise HTTPException(404, "巡检任务不存在")
    return task.model_dump(exclude={"last_screenshot"})


@app.post("/api/inspections/{id}/reset-baseline")
async def reset_inspection_baseline(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    ok = scheduler.reset_inspection_baseline(id, user_id)
    if not ok:
        raise HTTPException(404, "巡检任务不存在")
    return {"ok": True, "message": "基线已重置，下次执行将重新建立基线"}


@app.post("/api/inspections/{id}/run")
async def run_inspection_now(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    task = scheduler.get_inspection(id, user_id)
    if not task:
        raise HTTPException(404, "巡检任务不存在")
    try:
        # Use task owner's user_id for execution so token lookup works for shared users
        exec_uid = task.user_id or user_id
        record = await scheduler.execute_inspection(task, exec_uid)
        return record.model_dump(exclude={"screenshot_current", "screenshot_previous", "diff_image"})
    except Exception as e:
        raise HTTPException(500, f"巡检执行失败: {str(e)}")


@app.get("/api/inspections/{id}/runs")
async def get_inspection_runs(id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    return scheduler.get_inspection_runs(id, user_id)


ALLOWED_RUN_TABLES = {"scheduled_runs", "inspection_runs"}

@app.get("/api/run-action-shots/{table}/{run_id}")
async def get_run_action_screenshots(table: str, run_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """获取执行记录的操作步骤截图（支持 scheduled_runs 和 inspection_runs）"""
    if table not in ALLOWED_RUN_TABLES:
        raise HTTPException(status_code=400, detail="无效的表名")
    shots = await asyncio.get_event_loop().run_in_executor(
        None, db.get_run_action_shots, table, run_id
    )
    if shots is None:
        raise HTTPException(status_code=404, detail="记录不存在")
    # Convert OSS URLs to proxy format
    for shot in shots:
        url = shot.get("screenshot_url")
        if url and isinstance(url, str) and url.startswith("http"):
            shot["screenshot_url"] = f"/api/oss-proxy?url={urllib.parse.quote(url, safe='')}"
    return shots


# ========== 运行记录截图 ==========

@app.get("/api/run-image/{table}/{run_id}/{field}")
async def get_run_image(table: str, run_id: str, field: str, user_id: Optional[str] = Depends(get_current_user_id)):
    """从运行记录中获取截图，返回图片二进制数据"""
    print(f"[run-image] 收到请求: table={table}, run_id={run_id}, field={field}")
    data = await asyncio.get_event_loop().run_in_executor(
        None, db.get_run_image, table, run_id, field
    )
    if not data:
        print(f"[run-image] 未找到图片: table={table}, run_id={run_id}, field={field}")
        raise HTTPException(status_code=404, detail="图片不存在")

    # New path: OSS URL — redirect to proxy
    if data.startswith("url:"):
        oss_url = data[4:]
        proxy_url = f"/api/oss-proxy?url={urllib.parse.quote(oss_url, safe='')}"
        return RedirectResponse(proxy_url, status_code=302)

    # Legacy path: decode base64
    print(f"[run-image] 找到 base64 数据: {len(data)} chars")
    try:
        import base64
        img_bytes = base64.b64decode(data)
    except Exception as e:
        print(f"[run-image] base64 解码失败: {e}")
        raise HTTPException(status_code=500, detail="图片解码失败")

    content_type = "image/png"
    if img_bytes[:2] == b'\xff\xd8':
        content_type = "image/jpeg"
    elif img_bytes[:3] == b'GIF':
        content_type = "image/gif"

    return Response(
        content=img_bytes,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


# ========== 分组管理 ==========

@app.get("/api/groups")
async def list_groups(type: str = Query(..., description="scheduled/inspection/token/history"), user_id: Optional[str] = Depends(get_current_user_id)):
    return db.list_groups(user_id, type)


@app.post("/api/groups")
async def create_group(body: GroupCreate, user_id: Optional[str] = Depends(get_current_user_id)):
    return db.create_group(body.name, body.type, user_id)


@app.put("/api/groups/{group_id}")
async def update_group(group_id: str, body: GroupUpdate, user_id: Optional[str] = Depends(get_current_user_id)):
    if not db.update_group(group_id, body.name, user_id):
        raise HTTPException(404, "分组不存在")
    return {"message": "更新成功", "group_id": group_id}


@app.delete("/api/groups/{group_id}")
async def delete_group(group_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    if not db.delete_group(group_id, user_id):
        raise HTTPException(404, "分组不存在")
    return {"message": "删除成功", "group_id": group_id}


# ========== 批量操作 ==========

@app.post("/api/scheduled-tasks/batch-delete")
async def batch_delete_scheduled(body: BatchDelete, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_delete("scheduled", body.ids, user_id)
    return {"message": f"已删除 {count} 条", "count": count}


@app.post("/api/inspections/batch-delete")
async def batch_delete_inspections(body: BatchDelete, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_delete("inspection", body.ids, user_id)
    return {"message": f"已删除 {count} 条", "count": count}


@app.post("/api/tokens/batch-delete")
async def batch_delete_tokens(body: BatchDelete, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_delete("token", body.ids, user_id)
    return {"message": f"已删除 {count} 条", "count": count}


@app.post("/api/history/batch-delete")
async def batch_delete_history(body: BatchDelete, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_delete("history", body.ids, user_id)
    return {"message": f"已删除 {count} 条", "count": count}


@app.post("/api/scheduled-tasks/batch-move")
async def batch_move_scheduled(body: BatchMove, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_move_group("scheduled", body.ids, body.group_id, user_id)
    return {"message": f"已移动 {count} 条", "count": count}


@app.post("/api/inspections/batch-move")
async def batch_move_inspections(body: BatchMove, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_move_group("inspection", body.ids, body.group_id, user_id)
    return {"message": f"已移动 {count} 条", "count": count}


@app.post("/api/tokens/batch-move")
async def batch_move_tokens(body: BatchMove, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_move_group("token", body.ids, body.group_id, user_id)
    return {"message": f"已移动 {count} 条", "count": count}


@app.post("/api/history/batch-move")
async def batch_move_history(body: BatchMove, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_move_group("history", body.ids, body.group_id, user_id)
    return {"message": f"已移动 {count} 条", "count": count}


@app.post("/api/scheduled-tasks/batch-token")
async def batch_token_scheduled(body: BatchToken, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_token("scheduled", body.ids, body.token_id, body.target, user_id)
    return {"message": f"已更新 {count} 条", "count": count}


@app.post("/api/inspections/batch-token")
async def batch_token_inspections(body: BatchToken, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_token("inspection", body.ids, body.token_id, body.target, user_id)
    return {"message": f"已更新 {count} 条", "count": count}


@app.post("/api/scheduled-tasks/batch-notify")
async def batch_notify_scheduled(body: BatchNotify, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_notify("scheduled", body.model_dump(), user_id)
    return {"message": f"已更新 {count} 条", "count": count}


@app.post("/api/inspections/batch-notify")
async def batch_notify_inspections(body: BatchNotify, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_notify("inspection", body.model_dump(), user_id)
    return {"message": f"已更新 {count} 条", "count": count}


@app.post("/api/scheduled-tasks/batch-share")
async def batch_share_scheduled(body: BatchShare, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_share("scheduled", body.model_dump(), user_id)
    return {"message": f"已更新 {count} 条", "count": count}


@app.post("/api/inspections/batch-share")
async def batch_share_inspections(body: BatchShare, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_share("inspection", body.model_dump(), user_id)
    return {"message": f"已更新 {count} 条", "count": count}


@app.post("/api/tokens/batch-share")
async def batch_share_tokens(body: BatchShare, user_id: Optional[str] = Depends(get_current_user_id)):
    count = db.batch_update_share("token", body.model_dump(), user_id)
    return {"message": f"已更新 {count} 条", "count": count}


# ========== 健康检查 ==========

@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "version": "1.1.0",
        "auth_enabled": config.is_auth_enabled(),
        "timestamp": time.time(),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)

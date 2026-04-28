"""
UI Diff Tool - 飞书机器人通知
支持两种通知方式：
1. Webhook 方式 - 通过机器人 Webhook 发送消息
2. 应用消息方式 - 通过飞书应用 API 直接发送消息给用户/群聊（推荐）
"""
import asyncio
import time
import aiohttp
from typing import Optional, List
import config


# Token cache: Feishu app_access_token valid for 2 hours, cache for 100 minutes
_token_cache = {"token": None, "ts": 0}
_TOKEN_CACHE_TTL = 100 * 60  # 100 minutes


async def get_app_access_token() -> str:
    """获取飞书应用凭证（app_access_token），带 100 分钟缓存"""
    now = time.time()
    if _token_cache["token"] and now - _token_cache["ts"] < _TOKEN_CACHE_TTL:
        return _token_cache["token"]

    cfg = config.get_feishu_config()
    app_id = cfg.get("app_id")
    app_secret = cfg.get("app_secret")

    if not app_id or not app_secret:
        raise Exception("飞书应用未配置")

    url = "https://open.feishu.cn/open-apis/auth/v3/app_access_token/internal/"
    payload = {"app_id": app_id, "app_secret": app_secret}

    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            data = await resp.json()
            if data.get("code") != 0:
                raise Exception(f"获取飞书凭证失败: {data.get('msg')}")
            token = data["app_access_token"]
            _token_cache["token"] = token
            _token_cache["ts"] = time.time()
            return token


async def send_feishu_app_message(
    receive_id: str,
    title: str,
    content: str,
    color: str = "green",
    receive_id_type: str = "open_id"
) -> bool:
    """
    通过飞书应用消息 API 发送消息给用户或群聊

    Args:
        receive_id: 用户的 open_id 或群聊的 chat_id
        title: 消息标题
        content: 消息内容（支持 Markdown）
        color: 卡片颜色 (green/warning/red/blue)
        receive_id_type: "open_id" 或 "chat_id"

    Returns:
        是否发送成功
    """
    if not receive_id:
        return False

    try:
        app_token = await get_app_access_token()
    except Exception as e:
        print(f"[飞书应用消息] 获取凭证失败: {e}")
        return False

    try:
        import json as _json
        card = {
            "config": {
                "wide_screen_mode": True
            },
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": title
                },
                "template": color
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": content
                }
            ]
        }

        url = "https://open.feishu.cn/open-apis/im/v1/messages"
        headers = {
            "Authorization": f"Bearer {app_token}",
            "Content-Type": "application/json; charset=utf-8"
        }
        params = {
            "receive_id_type": receive_id_type
        }
        payload = {
            "receive_id": receive_id,
            "msg_type": "interactive",
            "content": _json.dumps(card, ensure_ascii=False)
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                url, json=payload, params=params, headers=headers,
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    result = await resp.json()
                    return result.get("code", 0) == 0
                return False
    except Exception as e:
        print(f"[飞书应用消息] 发送失败: {e}")
        return False


async def send_feishu_notification(
    webhook_url: str,
    title: str,
    content: str,
    color: str = "green"
) -> bool:
    """
    发送飞书机器人消息

    Args:
        webhook_url: 飞书机器人 Webhook 地址
        title: 消息标题
        content: 消息内容
        color: 卡片颜色 (green/warning/red/blue)

    Returns:
        是否发送成功
    """
    if not webhook_url:
        return False

    card = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": title
                },
                "template": color
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": content
                }
            ]
        }
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(webhook_url, json=card, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    result = await resp.json()
                    return result.get("code", 0) == 0
                return False
    except Exception as e:
        print(f"[飞书通知] 发送失败: {e}")
        return False


async def _send_to_all(
    title: str,
    content: str,
    color: str,
    user_open_ids: Optional[List[str]] = None,
    chat_ids: Optional[List[str]] = None,
    webhook_url: Optional[str] = None,
    owner_open_id: Optional[str] = None,
):
    """Send notification to all configured targets concurrently"""
    tasks = []
    sent_user_ids = set()

    for uid in (user_open_ids or []):
        if uid:
            sent_user_ids.add(uid)
            tasks.append(send_feishu_app_message(uid, title, content, color, "open_id"))

    chat_list = [cid for cid in (chat_ids or []) if cid]
    for cid in chat_list:
        tasks.append(send_feishu_app_message(cid, title, content, color, "chat_id"))

    # Fallback: owner gets notified only when NO explicit users/chats configured
    has_explicit_targets = bool(sent_user_ids) or bool(chat_list)
    if owner_open_id and not has_explicit_targets:
        tasks.append(send_feishu_app_message(owner_open_id, title, content, color, "open_id"))

    # Webhook always fires regardless of explicit targets — it is a team-level channel, not a personal fallback
    if webhook_url:
        tasks.append(send_feishu_notification(webhook_url, title, content, color))

    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for i, r in enumerate(results):
            if isinstance(r, Exception):
                print(f"[飞书通知] 第{i+1}个目标发送失败: {r}")


async def notify_task_failed(
    task_name: str,
    task_type: str,
    error: str,
    task_url: str = "",
    user_open_ids: Optional[List[str]] = None,
    chat_ids: Optional[List[str]] = None,
    webhook_url: Optional[str] = None,
    owner_open_id: Optional[str] = None,
) -> None:
    """Notify all configured recipients about task failure"""
    content = f"**任务名称**: {task_name}\n"
    content += f"**任务类型**: {task_type}\n"
    content += f"**错误信息**: {error}\n"
    if task_url:
        content += f"**查看详情**: [点击查看]({task_url})"

    await _send_to_all(
        f"❌ {task_name} 执行失败", content, "red",
        user_open_ids=user_open_ids, chat_ids=chat_ids,
        webhook_url=webhook_url, owner_open_id=owner_open_id,
    )


async def notify_below_threshold(
    task_name: str,
    task_type: str,
    similarity: float,
    threshold: float,
    diff_pixels: int,
    task_url: str = "",
    user_open_ids: Optional[List[str]] = None,
    chat_ids: Optional[List[str]] = None,
    webhook_url: Optional[str] = None,
    owner_open_id: Optional[str] = None,
) -> None:
    """Notify all configured recipients about similarity below threshold"""
    content = f"**任务名称**: {task_name}\n"
    content += f"**任务类型**: {task_type}\n"
    content += f"**相似度**: {similarity:.2f}% (阈值: {threshold}%)\n"
    content += f"**差异像素**: {diff_pixels}\n"
    if task_url:
        content += f"**查看详情**: [点击查看]({task_url})"

    await _send_to_all(
        f"⚠️ {task_name} 相似度低于阈值", content, "warning",
        user_open_ids=user_open_ids, chat_ids=chat_ids,
        webhook_url=webhook_url, owner_open_id=owner_open_id,
    )


# ========== Chat List ==========

_chat_cache = {"data": None, "ts": 0}
_CHAT_CACHE_TTL = 300  # 5 minutes


async def list_bot_chats() -> list:
    """List all chats the bot is a member of, with 5-min cache"""
    now = time.time()
    if _chat_cache["data"] is not None and now - _chat_cache["ts"] < _CHAT_CACHE_TTL:
        return _chat_cache["data"]

    token = await get_app_access_token()
    chats = []
    page_token = ""

    async with aiohttp.ClientSession() as session:
        for _ in range(50):
            url = "https://open.feishu.cn/open-apis/im/v1/chats"
            params = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token
            async with session.get(
                url, params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                data = await resp.json()
                if data.get("code") != 0:
                    raise Exception(f"获取群聊列表失败: {data.get('msg')}")
                items = data.get("data", {}).get("items", [])
                for item in items:
                    chats.append({
                        "chat_id": item["chat_id"],
                        "name": item.get("name", ""),
                        "avatar": item.get("avatar", ""),
                    })
                if not data.get("data", {}).get("has_more", False):
                    break
                page_token = data.get("data", {}).get("page_token", "")

    _chat_cache["data"] = chats
    _chat_cache["ts"] = now
    return chats

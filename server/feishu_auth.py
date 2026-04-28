"""
UI Diff Tool - 飞书用户授权
通过 OAuth 2.0 授权码模式获取用户身份信息
仅需基础 OAuth 权限，无需额外 API scope
"""
import httpx


async def get_app_access_token(app_id: str, app_secret: str) -> str:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            "https://open.feishu.cn/open-apis/auth/v3/app_access_token/internal/",
            json={"app_id": app_id, "app_secret": app_secret},
        )
        data = resp.json()
        if data.get("code") != 0:
            raise Exception(f"获取凭证失败: {data.get('msg')}")
        return data["app_access_token"]


async def exchange_code_for_user(app_id: str, app_secret: str, code: str) -> dict:
    """
    通过用户授权码获取用户身份信息
    1. 获取 app_access_token
    2. 用授权码换取 user_access_token
    3. 用 user_access_token 获取用户基本信息（含 tenant_key）
    """
    app_token = await get_app_access_token(app_id, app_secret)

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            "https://open.feishu.cn/open-apis/authen/v1/oidc/access_token",
            headers={"Authorization": f"Bearer {app_token}", "Content-Type": "application/json"},
            json={"grant_type": "authorization_code", "code": code},
        )
        data = resp.json()
        if data.get("code") != 0:
            raise Exception(f"用户授权失败: {data.get('msg')}")

        token_data = data.get("data", {})
        user_access_token = token_data.get("access_token")
        if not user_access_token:
            raise Exception("未获取到用户凭证")

        resp2 = await client.get(
            "https://open.feishu.cn/open-apis/authen/v1/user_info",
            headers={"Authorization": f"Bearer {user_access_token}"},
        )
        user_data = resp2.json()
        if user_data.get("code") != 0:
            raise Exception(f"获取用户信息失败: {user_data.get('msg')}")

        info = user_data.get("data", {})

    return {
        "open_id": info.get("open_id", ""),
        "union_id": info.get("union_id", ""),
        "user_id": info.get("user_id", ""),
        "name": info.get("name", ""),
        "en_name": info.get("en_name", ""),
        "avatar_url": info.get("avatar_url") or info.get("avatar_middle") or info.get("avatar_thumb") or "",
        "email": info.get("enterprise_email") or info.get("email") or "",
        "mobile": info.get("mobile", ""),
        "tenant_key": info.get("tenant_key", ""),
    }


def build_authorize_url(app_id: str, redirect_uri: str, state: str = "") -> str:
    """构建飞书用户授权页面 URL（redirect_uri 应由调用方预先编码）"""
    url = (
        f"https://open.feishu.cn/open-apis/authen/v1/authorize"
        f"?app_id={app_id}"
        f"&redirect_uri={redirect_uri}"
    )
    if state:
        from urllib.parse import quote
        url += f"&state={quote(state, safe='')}"
    return url

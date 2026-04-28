"""
UI Diff Tool - 截图 & Diff 引擎
使用 Playwright 进行页面截图，使用 Pillow + NumPy 进行图片对比
"""
import asyncio
import base64
import io
import os
import re
import time
from typing import List, Optional, Dict, Tuple
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFilter
from playwright.async_api import async_playwright, Page, BrowserContext

from models import (
    PageConfig, ActionStep, ActionType, SelectorType, ViewportConfig,
    HeaderItem, CookieItem, CompareRequest, CompareResult,
    SegmentCompare, AutoLoginRequest, AutoLoginResult,
    TokenProfileCreate,
)
import token_store
import oss_store
from image_comparator import (
    compare_images, DiffConfig,
    PIXEL_SENSITIVITY, SSIM_THRESHOLD, SSIM_SEVERE_THRESHOLD, MAX_SSIM_PIXELS,
)


# 线程池用于 CPU 密集型图片处理
_executor = ThreadPoolExecutor(max_workers=4)

# 反 headless 检测脚本（参考 puppeteer-extra-plugin-stealth）
STEALTH_JS = """
// 1. webdriver
Object.defineProperty(navigator, 'webdriver', { get: () => false });

// 2. chrome runtime (完整模拟，包含 app/csi/loadTimes)
window.chrome = {
    app: { isInstalled: false, InstallState: { DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed' }, RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running' }, getDetails: function(){}, getIsInstalled: function(){}, installState: function(cb){ if(cb) cb('not_installed'); }, runningState: function(){ return 'cannot_run'; } },
    runtime: { OnInstalledReason: { CHROME_UPDATE: 'chrome_update', INSTALL: 'install', SHARED_MODULE_UPDATE: 'shared_module_update', UPDATE: 'update' }, OnRestartRequiredReason: { APP_UPDATE: 'app_update', OS_UPDATE: 'os_update', PERIODIC: 'periodic' }, PlatformArch: { ARM: 'arm', MIPS: 'mips', MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' }, PlatformNaclArch: { ARM: 'arm', MIPS: 'mips', MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' }, PlatformOs: { ANDROID: 'android', CROS: 'cros', LINUX: 'linux', MAC: 'mac', OPENBSD: 'openbsd', WIN: 'win' }, RequestUpdateCheckStatus: { NO_UPDATE: 'no_update', THROTTLED: 'throttled', UPDATE_AVAILABLE: 'update_available' }, connect: function(){}, sendMessage: function(){} },
    loadTimes: function(){ return { commitLoadTime: Date.now() / 1000 - 2, connectionInfo: 'h2', finishDocumentLoadTime: Date.now() / 1000 - 1, finishLoadTime: Date.now() / 1000, firstPaintAfterLoadTime: 0, firstPaintTime: Date.now() / 1000 - 0.5, navigationType: 'Other', npnNegotiatedProtocol: 'h2', requestTime: Date.now() / 1000 - 3, startLoadTime: Date.now() / 1000 - 2.5, wasAlternateProtocolAvailable: false, wasFetchedViaSpdy: true, wasNpnNegotiated: true }; },
    csi: function(){ return { onloadT: Date.now(), startE: Date.now() - 3000, pageT: 3000, tran: 15 }; },
};

// 3. plugins (headless 下为空，伪造常见插件)
Object.defineProperty(navigator, 'plugins', {
    get: () => {
        const plugins = [
            { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
            { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai', description: '' },
            { name: 'Native Client', filename: 'internal-nacl-plugin', description: '' },
        ];
        plugins.length = 3;
        return plugins;
    },
});
Object.defineProperty(navigator, 'mimeTypes', {
    get: () => {
        const mimes = [
            { type: 'application/pdf', suffixes: 'pdf', description: 'Portable Document Format', enabledPlugin: { name: 'Chrome PDF Plugin' } },
        ];
        mimes.length = 1;
        return mimes;
    },
});

// 4. languages
Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en-US', 'en'] });

// 5. platform
Object.defineProperty(navigator, 'platform', { get: () => 'MacIntel' });

// 6. hardwareConcurrency
Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });

// 7. deviceMemory
Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });

// 8. permissions (headless 下 Notification permission 为 denied，正常浏览器为 prompt)
const originalQuery = window.navigator.permissions?.query;
if (originalQuery) {
    window.navigator.permissions.query = (parameters) => (
        parameters.name === 'notifications'
            ? Promise.resolve({ state: 'prompt', onchange: null })
            : originalQuery(parameters)
    );
}

// 9. connection
if (!navigator.connection) {
    Object.defineProperty(navigator, 'connection', {
        get: () => ({ rtt: 50, type: 'wifi', downlink: 10, effectiveType: '4g', saveData: false }),
    });
}

// 10. outerWidth/outerHeight (headless 下为 0)
if (window.outerWidth === 0) {
    Object.defineProperty(window, 'outerWidth', { get: () => window.innerWidth });
}
if (window.outerHeight === 0) {
    Object.defineProperty(window, 'outerHeight', { get: () => window.innerHeight + 85 });
}

// 11. navigator.userAgentData (Headless Chrome 暴露 HeadlessChrome brand，必须覆盖)
if (navigator.userAgentData) {
    Object.defineProperty(navigator, 'userAgentData', {
        get: () => ({
            brands: [
                { brand: 'Google Chrome', version: '131' },
                { brand: 'Chromium', version: '131' },
                { brand: 'Not_A Brand', version: '24' },
            ],
            mobile: false,
            platform: 'macOS',
            getHighEntropyValues: function(hints) {
                return Promise.resolve({
                    architecture: 'x86',
                    bitness: '64',
                    brands: [
                        { brand: 'Google Chrome', version: '120.0.6099.109' },
                        { brand: 'Chromium', version: '120.0.6099.109' },
                        { brand: 'Not_A Brand', version: '24.0.0.0' },
                    ],
                    fullVersionList: [
                        { brand: 'Google Chrome', version: '120.0.6099.109' },
                        { brand: 'Chromium', version: '120.0.6099.109' },
                        { brand: 'Not_A Brand', version: '24.0.0.0' },
                    ],
                    mobile: false,
                    model: '',
                    platform: 'macOS',
                    platformVersion: '14.2.0',
                    uaFullVersion: '120.0.6099.109',
                    wow64: false,
                });
            },
            toJSON: function() {
                return { brands: this.brands, mobile: false, platform: 'macOS' };
            },
        }),
    });
}

// 12. WebGL renderer (Headless 用 SwiftShader，是最大特征之一)
(function() {
    const getParamOrig = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function(param) {
        // UNMASKED_VENDOR_WEBGL
        if (param === 0x9245) return 'Google Inc. (Apple)';
        // UNMASKED_RENDERER_WEBGL
        if (param === 0x9246) return 'ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro, Unspecified Version)';
        return getParamOrig.call(this, param);
    };
    if (typeof WebGL2RenderingContext !== 'undefined') {
        const getParam2Orig = WebGL2RenderingContext.prototype.getParameter;
        WebGL2RenderingContext.prototype.getParameter = function(param) {
            if (param === 0x9245) return 'Google Inc. (Apple)';
            if (param === 0x9246) return 'ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro, Unspecified Version)';
            return getParam2Orig.call(this, param);
        };
    }
})();

// 13. document.hasFocus() (headless 下返回 false)
Document.prototype.hasFocus = function() { return true; };

// 14. screenX/screenY (headless 下为 0，正常浏览器有值)
if (window.screenX === 0 && window.screenY === 0) {
    Object.defineProperty(window, 'screenX', { get: () => 10 });
    Object.defineProperty(window, 'screenY', { get: () => 10 });
}

// 15. Notification (headless 下 permission 为 denied)
if (typeof Notification !== 'undefined') {
    Object.defineProperty(Notification, 'permission', { get: () => 'default' });
}

// 16. screen 属性完善 (headless 下 colorDepth/pixelDepth 可能异常)
try {
    if (screen.colorDepth === 0) {
        Object.defineProperty(screen, 'colorDepth', { get: () => 24 });
    }
    if (screen.pixelDepth === 0) {
        Object.defineProperty(screen, 'pixelDepth', { get: () => 24 });
    }
} catch(e) {}
"""


def _resolve_locator(page: Page, selector: str, selector_type: str = "css"):
    """
    根据选择器类型返回 Playwright Locator 对象。
    支持: css, xpath, text, id, test_id
    """
    st = selector_type.lower() if selector_type else "css"
    if st == "xpath":
        return page.locator(f"xpath={selector}")
    elif st == "text":
        # 使用 get_by_text 替代旧版 text= 选择器，对中文和弹窗文本识别更好
        # 先尝试精确匹配，找不到再用模糊匹配
        return page.get_by_text(selector, exact=True)
    elif st == "id":
        return page.locator(f"#{selector}")
    elif st == "test_id":
        return page.get_by_test_id(selector)
    else:
        return page.locator(selector)


async def _scroll_until_visible(page: Page, selector: str, selector_type: str = "css",
                                allow_scroll: bool = False) -> None:
    """
    定位目标元素，必要时等待或滚动页面查找。
    弹窗/modal 元素可能异步渲染，先等待出现再定位。
    """
    loc = _resolve_locator(page, selector, selector_type)

    # 1. 先在当前 DOM 中查找
    try:
        count = await loc.count()
        if count > 0:
            try:
                await loc.first.scroll_into_view_if_needed(timeout=3000)
            except Exception:
                pass
            return
    except Exception:
        pass

    # 2. 等待元素出现（弹窗/modal 可能异步渲染，最多等 5 秒）
    print(f"  [操作定位] 元素未在 DOM 中，等待动态渲染: {selector}")
    for wait_i in range(10):
        await asyncio.sleep(0.5)
        try:
            count = await loc.count()
            if count > 0:
                print(f"  [操作定位] 等待 {(wait_i + 1) * 0.5}s 后找到元素")
                try:
                    await loc.first.scroll_into_view_if_needed(timeout=3000)
                except Exception:
                    pass
                return
        except Exception:
            pass

    if not allow_scroll:
        print(f"  [操作定位] 等待 5s 仍未找到: {selector}（未开启下滑查找）")
        return

    # 3. 允许滚动：逐步下滑整页查找（非弹窗场景）
    print(f"  [滚动查找] 等待未果，开始下滑整页查找: {selector}")

    scroll_step = 500
    total_height = await page.evaluate("(document.body ? document.body.scrollHeight : 0) || (document.documentElement ? document.documentElement.scrollHeight : 0) || 0")
    viewport_height = await page.evaluate("window.innerHeight")
    max_scrolls = max(int((total_height - viewport_height) / scroll_step) + 2, 5)

    await page.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(0.3)

    for i in range(max_scrolls):
        try:
            if await loc.count() > 0:
                await loc.first.scroll_into_view_if_needed(timeout=3000)
                print(f"  [滚动查找] 第 {i} 次滚动后找到元素")
                return
        except Exception:
            pass
        await page.evaluate(f"window.scrollBy(0, {scroll_step})")
        await asyncio.sleep(0.4)

    # 最后一次检查
    try:
        if await loc.count() > 0:
            await loc.first.scroll_into_view_if_needed(timeout=3000)
            print(f"  [滚动查找] 页面底部找到元素")
            return
    except Exception:
        pass

    raise Exception(f"遍历整页（{total_height}px）仍未找到元素: [{selector_type}] {selector}")


async def _resolve_click(page: Page, selector: str, selector_type: str = "css",
                         timeout: int = 10000, allow_scroll: bool = False):
    await _scroll_until_visible(page, selector, selector_type, allow_scroll=allow_scroll)
    loc = _resolve_locator(page, selector, selector_type)
    try:
        await loc.first.click(timeout=timeout)
    except Exception as e:
        # 文本模式：精确匹配失败时回退到模糊匹配
        if selector_type and selector_type.lower() == "text":
            print(f"  [点击] 精确文本匹配失败，尝试模糊匹配: {selector}")
            fuzzy_loc = page.get_by_text(selector, exact=False)
            await fuzzy_loc.first.click(timeout=timeout)
        else:
            # Fallback: JS click bypasses visibility/actionability checks
            # (e.g. element hidden inside a hover dropdown)
            print(f"  [点击] Playwright click 失败 ({e}), 尝试 JS dispatchEvent 点击")
            try:
                clicked = await page.evaluate("""(info) => {
                    let el;
                    if (info.st === 'css') {
                        el = document.querySelector(info.sel);
                    } else if (info.st === 'id') {
                        el = document.getElementById(info.sel);
                    } else if (info.st === 'xpath') {
                        el = document.evaluate(info.sel, document, null,
                            XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
                    } else if (info.st === 'test_id') {
                        el = document.querySelector('[data-testid="' + info.sel + '"]');
                    }
                    if (el) {
                        el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}));
                        return true;
                    }
                    return false;
                }""", {"sel": selector, "st": selector_type.lower() if selector_type else "css"})
                if clicked:
                    print(f"  [点击] JS fallback 点击成功")
                else:
                    raise e
            except Exception:
                raise e


async def _resolve_fill(page: Page, selector: str, selector_type: str = "css",
                        value: str = "", allow_scroll: bool = False):
    await _scroll_until_visible(page, selector, selector_type, allow_scroll=allow_scroll)
    loc = _resolve_locator(page, selector, selector_type)
    try:
        await loc.first.fill(value)
    except Exception:
        if selector_type and selector_type.lower() == "text":
            fuzzy_loc = page.get_by_text(selector, exact=False)
            await fuzzy_loc.first.fill(value)
        else:
            raise


async def _resolve_hover(page: Page, selector: str, selector_type: str = "css",
                         timeout: int = 10000, allow_scroll: bool = False):
    await _scroll_until_visible(page, selector, selector_type, allow_scroll=allow_scroll)
    loc = _resolve_locator(page, selector, selector_type)
    try:
        await loc.first.hover(timeout=timeout)
    except Exception:
        if selector_type and selector_type.lower() == "text":
            fuzzy_loc = page.get_by_text(selector, exact=False)
            await fuzzy_loc.first.hover(timeout=timeout)
        else:
            raise


async def _resolve_select(page: Page, selector: str, selector_type: str = "css",
                          value: str = "", allow_scroll: bool = False):
    await _scroll_until_visible(page, selector, selector_type, allow_scroll=allow_scroll)
    loc = _resolve_locator(page, selector, selector_type)
    await loc.select_option(value)

SCREENSHOTS_DIR = os.path.join(os.path.dirname(__file__), "screenshots")
os.makedirs(SCREENSHOTS_DIR, exist_ok=True)

BROWSER_PROFILES_DIR = os.path.join(os.path.dirname(__file__), "data", "browser_profiles")
os.makedirs(BROWSER_PROFILES_DIR, exist_ok=True)

BROWSER_LAUNCH_ARGS = [
    '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage',
    '--disable-web-security', '--disable-features=VizDisplayCompositor',
    '--disable-blink-features=AutomationControlled',
]


def _get_profile_dir(token_id: str) -> str:
    """获取 token 对应的持久化浏览器 profile 目录"""
    return os.path.join(BROWSER_PROFILES_DIR, token_id)


def _has_profile(token_id: str) -> bool:
    """检查 token 是否有对应的持久化浏览器 profile"""
    d = _get_profile_dir(token_id)
    return os.path.isdir(d) and len(os.listdir(d)) > 0


def _cleanup_temp_profile(tmp_dir: Optional[str]):
    """清理临时 profile 副本目录"""
    if tmp_dir:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def _refresh_token_credentials(page: Page, token_id: str, original_domains: set = None):
    """
    页面加载成功后，提取当前浏览器中最新的 cookies 回写到数据库。
    只刷新 cookies（服务器会自然轮换），不覆盖 localStorage（保留用户保存时的认证状态，
    避免登录页的 isAuthenticated=false 等状态覆盖有效 Token）。

    original_domains: token 原始 cookies 的域名集合，用于过滤第三方 cookies，
                      防止每次执行后 cookies 数量不断增长。
    """
    import database as db

    # 提取当前 cookies（包含 expires，避免回注入时变成 session cookie）
    all_cookies = await page.context.cookies()
    cookies_data = []
    for c in all_cookies:
        # 过滤第三方 cookies：只保留与 token 原始域名匹配的 cookies
        if original_domains:
            cookie_domain = (c.get("domain") or "").lstrip(".")
            matched = any(
                cookie_domain == d or cookie_domain.endswith("." + d)
                for d in original_domains
            )
            if not matched:
                continue

        item = {
            "name": c["name"],
            "value": c["value"],
            "domain": c.get("domain"),
            "path": c.get("path", "/"),
            "httpOnly": c.get("httpOnly", False),
            "secure": c.get("secure", False),
            "sameSite": c.get("sameSite", "Lax"),
        }
        # 保存过期时间，-1 表示 session cookie，>0 表示持久 cookie
        if c.get("expires") and c["expires"] > 0:
            item["expires"] = c["expires"]
        cookies_data.append(item)

    if cookies_data:
        db.update_token_credentials(token_id, cookies_data, None)
        print(f"[准备页面] ✓ Token cookies 已刷新到数据库 (cookies={len(cookies_data)}，localStorage 保持不变)")


def _find_full_chromium() -> Optional[str]:
    """查找 Playwright 安装的完整 Chromium 可执行文件路径（非 headless shell）"""
    try:
        import glob as _glob
        pkg_dir = os.path.dirname(__import__('playwright').__file__)
        browsers_base = os.path.join(pkg_dir, 'driver', 'package', '.local-browsers')
        for d in sorted(_glob.glob(os.path.join(browsers_base, 'chromium-*')), reverse=True):
            if 'headless' in d:
                continue
            for root, dirs, files in os.walk(d):
                for f in files:
                    fp = os.path.join(root, f)
                    if ('chrome' in f.lower() and 'crash' not in f.lower()
                            and not f.endswith('.pak') and os.access(fp, os.X_OK)):
                        return fp
    except Exception:
        pass
    return None


async def _stabilize_page_for_screenshot(page: Page):
    """
    Stabilize a page before taking screenshots or executing actions.
    Handles common web page elements that cause flaky visual diffs.
    """
    try:
        result = await page.evaluate("""() => {
            const actions = [];

            // 1. Disable all CSS animations and transitions
            //    Prevents screenshots from capturing mid-animation states
            const style = document.createElement('style');
            style.id = '__udiff_stabilize';
            style.textContent = `
                *, *::before, *::after {
                    animation-duration: 0s !important;
                    animation-delay: 0s !important;
                    transition-duration: 0s !important;
                    transition-delay: 0s !important;
                }
                #onetrust-banner-sdk, #onetrust-consent-sdk,
                .onetrust-pc-dark-filter, #onetrust-pc-sdk,
                [class*="cookie-consent"], [class*="cookie-banner"],
                [class*="cookieConsent"], [class*="CookieBanner"],
                [id*="cookie-consent"], [id*="cookie-banner"],
                .cc-banner, .cc-window,
                [class*="consent-banner"], [class*="privacy-banner"] {
                    display: none !important;
                    visibility: hidden !important;
                }
                html.ot-overflow-hidden, body.ot-overflow-hidden,
                html.cookie-consent-active, body.cookie-consent-active {
                    overflow: auto !important;
                }
            `;
            if (!document.getElementById('__udiff_stabilize')) {
                document.head.appendChild(style);
                actions.push('disabled_animations');
            }

            // 2. Dismiss cookie consent banners
            const cookieSelectors = [
                '[class*="cookie-consent"]', '[class*="cookie-banner"]',
                '[class*="cookieConsent"]', '[class*="CookieBanner"]',
                '[id*="cookie-consent"]', '[id*="cookie-banner"]',
                '[id*="onetrust"]', '#onetrust-banner-sdk',
                '.cc-banner', '.cc-window',
                '[class*="gdpr"]', '[id*="gdpr"]',
                '[class*="consent-banner"]', '[class*="privacy-banner"]',
            ];
            for (const sel of cookieSelectors) {
                document.querySelectorAll(sel).forEach(el => {
                    el.style.display = 'none';
                    actions.push('cookie_banner: ' + sel);
                });
            }
            // Also try clicking common "Accept" buttons on cookie banners
            const acceptTexts = ['Accept', 'Accept All', 'Got it', 'OK',
                                 '接受', '同意', '我知道了', '知道了'];
            for (const text of acceptTexts) {
                const escaped = text.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');
                const re = new RegExp('(^|\\\\s|\\\\b)' + escaped + '(\\\\s|$|\\\\b)', 'i');
                const btns = document.querySelectorAll('button, a, [role="button"]');
                for (const btn of btns) {
                    const btnText = (btn.textContent || '').trim();
                    if (btnText.length < 50 && re.test(btnText) && btn.offsetParent !== null) {
                        try { btn.click(); actions.push('clicked_accept: ' + text); } catch(e) {}
                        break;
                    }
                }
            }

            // 3. Hide common floating widgets (chat bubbles, feedback, etc.)
            const widgetSelectors = [
                '[class*="intercom"]', '#intercom-container',
                '[class*="zendesk"]', '#launcher',
                '[class*="drift"]', '[class*="crisp"]',
                '[class*="tawk"]', '[class*="livechat"]',
                '[class*="chat-widget"]', '[class*="chatWidget"]',
                '[class*="feedback-widget"]', '[class*="feedbackWidget"]',
                '[class*="floating-btn"]', '[class*="float-btn"]',
                '[class*="back-to-top"]', '[class*="backToTop"]',
                '[class*="scroll-top"]',
            ];
            for (const sel of widgetSelectors) {
                document.querySelectorAll(sel).forEach(el => {
                    el.style.display = 'none';
                    actions.push('widget: ' + sel);
                });
            }

            // 4. Pause all videos
            document.querySelectorAll('video').forEach(v => {
                try { v.pause(); actions.push('paused_video'); } catch(e) {}
            });

            // 5. Stop all Swiper autoplay (also done in _execute_actions,
            //    but doing it here catches cases without actions)
            document.querySelectorAll('.swiper').forEach(el => {
                if (el.swiper && el.swiper.autoplay) {
                    el.swiper.autoplay.stop();
                    actions.push('swiper_autoplay_stopped');
                }
            });

            // 6. Stop CSS scroll-based animations (IntersectionObserver driven)
            //    Trigger all lazy/reveal animations immediately
            document.querySelectorAll('[class*="animate-"], [data-aos], [class*="reveal"], [class*="fade-in"]').forEach(el => {
                el.style.opacity = '1';
                el.style.transform = 'none';
                el.style.visibility = 'visible';
            });

            // 7. Remove notification permission prompts and other overlays
            document.querySelectorAll('[class*="notification-prompt"], [class*="push-prompt"], [class*="app-banner"]').forEach(el => {
                el.style.display = 'none';
                actions.push('notification_prompt');
            });

            return actions;
        }""")
        if result:
            print(f"[稳定化] 完成 {len(result)} 项: {', '.join(result[:8])}")
    except Exception as e:
        print(f"[稳定化] 跳过: {str(e)[:80]}")


async def _collect_image_regions(page: Page, ignore_all: bool = False,
                                 selectors: List[str] = None,
                                 scale: float = 1.0,
                                 use_absolute: bool = False) -> List[dict]:
    """Collect bounding boxes of image elements to use as ignore regions.

    Args:
        page: Playwright page
        ignore_all: If True, collect all img/picture/video/canvas + background-image elements
        selectors: Optional CSS selectors for fine-grained control
        scale: device_scale_factor to convert CSS pixels to physical pixels
        use_absolute: If True, add window.scrollX/Y for document-absolute coords (full-page mode)

    Returns list of {x, y, width, height, label} dicts in physical pixel coordinates.
    """
    if not ignore_all and not selectors:
        return []

    # Validate CSS selectors to prevent DoS via complex nested selectors
    if selectors:
        import re
        _DANGEROUS_PATTERN = re.compile(r':has\s*\(.*:has\s*\(', re.IGNORECASE)
        safe_selectors = []
        for sel in selectors:
            sel = sel.strip()
            if not sel:
                continue
            if len(sel) > 500:
                print(f"[忽略图片] CSS selector too long ({len(sel)} chars), skipping: {sel[:50]}...")
                continue
            if _DANGEROUS_PATTERN.search(sel):
                print(f"[忽略图片] CSS selector contains nested :has(), skipping: {sel[:50]}...")
                continue
            safe_selectors.append(sel)
        selectors = safe_selectors
        if not selectors and not ignore_all:
            return []

    try:
        regions = await page.evaluate("""(args) => {
            const ignoreAll = args.ignoreAll;
            const selectors = args.selectors || [];
            const scale = args.scale || 1.0;
            const useAbsolute = args.useAbsolute || false;
            const regions = [];
            const scrollX = useAbsolute ? window.scrollX : 0;
            const scrollY = useAbsolute ? window.scrollY : 0;

            // Determine which elements to target
            let targets;
            if (selectors.length > 0) {
                try { targets = document.querySelectorAll(selectors.join(', ')); }
                catch(e) { return regions; }
            } else if (ignoreAll) {
                targets = document.querySelectorAll('img, picture, video, canvas');
            } else {
                return regions;
            }

            // Collect bounding boxes of matched elements
            targets.forEach(el => {
                const rect = el.getBoundingClientRect();
                if (rect.width > 1 && rect.height > 1) {
                    regions.push({
                        x: Math.round((rect.left + scrollX) * scale),
                        y: Math.round((rect.top + scrollY) * scale),
                        width: Math.round(rect.width * scale),
                        height: Math.round(rect.height * scale),
                        label: 'auto:' + el.tagName.toLowerCase()
                    });
                }
            });

            // When ignoring all images, also find elements with CSS background-image
            if (ignoreAll) {
                const allEls = document.querySelectorAll('*');
                const limit = 5000;
                let count = 0;
                for (const el of allEls) {
                    if (count >= limit) break;
                    if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || el.tagName === 'HEAD') continue;
                    const bg = getComputedStyle(el).backgroundImage;
                    if (bg && bg !== 'none' && bg.startsWith('url(')) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 10 && rect.height > 10) {
                            regions.push({
                                x: Math.round((rect.left + scrollX) * scale),
                                y: Math.round((rect.top + scrollY) * scale),
                                width: Math.round(rect.width * scale),
                                height: Math.round(rect.height * scale),
                                label: 'auto:background-image'
                            });
                        }
                    }
                    count++;
                }
            }

            return regions;
        }""", {"ignoreAll": ignore_all, "selectors": selectors or [], "scale": scale, "useAbsolute": use_absolute})

        if regions:
            print(f"[忽略图片] 检测到 {len(regions)} 个图片元素区域")
        return regions
    except Exception as e:
        print(f"[忽略图片] 收集图片区域失败: {e}")
        return []


async def _dismiss_page_load_modals(page: Page, timeout_ms: int = 5000):
    """
    等待并关闭页面加载时的弹窗（营销推广等）。
    支持 Ant Design, Element UI/Plus, Material UI, Bootstrap 及通用 role="dialog" 弹窗。
    先等 modal 容器出现，再点击关闭按钮。不会影响用户操作触发的弹窗。
    """
    modal_selectors = [
        '.ant-modal-wrap',
        '.el-dialog__wrapper',
        '.el-overlay .el-dialog',
        '.MuiDialog-root',
        '.modal.show',
        '[role="dialog"]:not([class*="cookie"]):not([class*="consent"])',
        '[class*="modal-overlay"]',
        '[class*="dialog-overlay"]',
    ]
    combined_selector = ', '.join(modal_selectors)
    try:
        modal_wrap = page.locator(combined_selector).first
        await modal_wrap.wait_for(state='visible', timeout=timeout_ms)
    except Exception:
        print(f"[准备页面] {timeout_ms}ms 内未检测到页面加载弹窗，继续")
        return

    close_selectors = [
        '.ant-modal-close',
        '.el-dialog__headerbtn',
        '.MuiDialog-root button[aria-label="close"]',
        '.MuiDialog-root button[aria-label="Close"]',
        '[class*="Modal"] [class*="Close"]:not([class*="modal-wrap"])',
        '[aria-label="Close"]',
        '[aria-label="close"]',
        'button.close',
        '.btn-close',
    ]
    for sel in close_selectors:
        try:
            close_btn = page.locator(sel).first
            await close_btn.click(timeout=2000)
            print(f"[准备页面] ✓ 已关闭页面加载弹窗 (selector: {sel})")
            await asyncio.sleep(1)
            return
        except Exception:
            continue

    # 所有关闭按钮都没找到，移除弹窗 DOM 节点（不用 display:none 以免影响后续弹窗）
    try:
        removed = await page.evaluate("""() => {
            let count = 0;
            const removeSelectors = [
                '.ant-modal-wrap', '.ant-modal-mask',
                '.el-dialog__wrapper', '.el-overlay',
                '.MuiDialog-root', '.MuiBackdrop-root',
                '.modal-backdrop',
                '[class*="modal-overlay"]', '[class*="dialog-overlay"]',
            ];
            for (const sel of removeSelectors) {
                document.querySelectorAll(sel).forEach(el => {
                    el.remove();
                    count++;
                });
            }
            return count;
        }""")
        if removed > 0:
            print(f"[准备页面] ✓ 已移除 {removed} 个页面加载弹窗 DOM 节点")
        await asyncio.sleep(0.5)
    except Exception:
        pass


async def _apply_token_profile(context: BrowserContext, token_id: str, url: str, user_id: str = None):
    """
    应用保存的 Token 配置到浏览器上下文（导航前阶段）。
    仅处理 cookies，localStorage 需在页面加载后单独处理。
    返回 profile 供后续使用。
    """
    profile = token_store.get_token(token_id, user_id=user_id)
    if not profile:
        raise ValueError(f"Token 配置 '{token_id}' 不存在")

    if profile.cookies:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        domain = profile.domain or parsed.hostname
        cookies = []
        for c in profile.cookies:
            ck = {
                "name": c.name,
                "value": c.value,
                "domain": c.domain or domain,
                "path": c.path or "/",
            }
            if getattr(c, 'httpOnly', None):
                ck["httpOnly"] = True
            if getattr(c, 'secure', None):
                ck["secure"] = True
            if getattr(c, 'sameSite', None) and c.sameSite != "Lax":
                ck["sameSite"] = c.sameSite
            if getattr(c, 'expires', None) and c.expires and c.expires > 0:
                ck["expires"] = c.expires
            cookies.append(ck)
        if cookies:
            await context.add_cookies(cookies)

    return profile


async def _reinject_storage_after_navigation(page: Page, page_config: PageConfig, token_profile=None):
    """
    页面导航后重新注入 localStorage 和 cookies，防止 SPA 跳转后丢失登录态。
    """
    import json as _json
    injected = False

    # 重新注入 localStorage
    if token_profile and token_profile.local_storage and len(token_profile.local_storage) > 0:
        try:
            ls_items = dict(token_profile.local_storage)
            for key, value in ls_items.items():
                await page.evaluate(f"""() => {{
                    try {{ window.localStorage.setItem({_json.dumps(key)}, {_json.dumps(value)}); }} catch(e) {{}}
                }}""")
            injected = True
            print(f"  [导航后注入] 已重新注入 {len(ls_items)} 个 localStorage 项")
        except Exception as e:
            print(f"  [导航后注入] localStorage 注入失败: {e}")

    # 重新注入 cookies（应对跨子域跳转）
    if token_profile and token_profile.cookies:
        try:
            from urllib.parse import urlparse
            current_host = urlparse(page.url).hostname or ""
            cookies = []
            for c in token_profile.cookies:
                ck = {
                    "name": c.name, "value": c.value,
                    "domain": c.domain or current_host, "path": c.path or "/",
                }
                if getattr(c, 'httpOnly', None):
                    ck["httpOnly"] = True
                if getattr(c, 'secure', None):
                    ck["secure"] = True
                if getattr(c, 'sameSite', None) and c.sameSite != "Lax":
                    ck["sameSite"] = c.sameSite
                if getattr(c, 'expires', None) and c.expires and c.expires > 0:
                    ck["expires"] = c.expires
                cookies.append(ck)
            if cookies:
                await page.context.add_cookies(cookies)
                injected = True
                print(f"  [导航后注入] 已重新注入 {len(cookies)} 个 cookies")
        except Exception as e:
            print(f"  [导航后注入] cookies 注入失败: {e}")

    # 注入后检查是否需要刷新：检测页面是否出现登录/未授权提示
    if injected:
        try:
            needs_reload = await page.evaluate("""() => {
                const text = (document.body?.innerText || '').slice(0, 2000);
                // 排除已登录状态的干扰词
                const excludePatterns = ['退出登录', '登录成功', '已登录', '注销登录', 'Logout', 'Sign out', 'Log out'];
                let cleanText = text;
                for (const ep of excludePatterns) {
                    cleanText = cleanText.split(ep).join('');
                }
                const loginKeywords = ['请登录', '请先登录', '请输入手机号', '请输入验证码',
                                       'Sign in', 'Please login', 'Please sign in',
                                       '未授权', 'Unauthorized'];
                for (const kw of loginKeywords) {
                    if (cleanText.includes(kw)) return true;
                }
                // 检查是否有登录表单
                // password 输入框是强信号，直接匹配
                if (document.querySelector('input[type="password"]')) return true;
                // tel 输入框容易误判（用户资料、订单页面等都有），仅在弹窗/对话框内匹配
                const telInModal = document.querySelector(
                    '[role="dialog"] input[type="tel"], .ant-modal input[type="tel"], [class*="modal" i] input[type="tel"]'
                );
                return !!telInModal;
            }""")
            if needs_reload:
                print(f"  [导航后注入] 检测到登录提示，刷新页面重新加载登录态")
                await page.reload(wait_until="domcontentloaded", timeout=15000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                print(f"  [导航后注入] 页面已刷新, URL: {page.url}")
            else:
                print(f"  [导航后注入] 页面登录态正常，无需刷新")
        except Exception as e:
            print(f"  [导航后注入] 登录态检测失败: {e}")


async def _execute_actions(page: Page, actions: List[ActionStep], allow_scroll: bool = False,
                           page_config: PageConfig = None, token_profile=None) -> tuple:
    """
    执行页面操作序列，支持多种选择器类型和多页面嵌套跳转。
    每个操作执行后截图保存。
    返回 (page, 操作截图列表)。page 可能在操作过程中切换到新标签页。
    allow_scroll: 是否允许下滑整页查找元素（由"截图前自动下滑"控制）
    """
    screenshots = []
    max_actions = 10

    # Stop all Swiper autoplay before executing actions,
    # so the carousel won't auto-advance between steps.
    try:
        await page.evaluate("""() => {
            document.querySelectorAll('.swiper').forEach(el => {
                if (el.swiper && el.swiper.autoplay) {
                    el.swiper.autoplay.stop();
                }
            });
            // Also try the older Swiper API (v3/v4)
            if (typeof Swiper !== 'undefined' && Swiper.instances) {
                Swiper.instances.forEach(s => s.autoplay && s.autoplay.stop());
            }
        }""")
        print("[Actions] Swiper autoplay stopped")
    except Exception:
        pass

    for i, action in enumerate(actions[:max_actions]):
        st = action.selector_type.value if action.selector_type else "css"
        desc = action.description or action.selector or action.type
        print(f"[Action {i+1}/{len(actions)}] {action.type}({st}) -> {desc}")

        try:
            url_before = page.url

            # 操作前截图
            try:
                pre_shot = await page.screenshot(timeout=10000)
                pre_b64 = base64.b64encode(pre_shot).decode()
                screenshots.append({
                    "step": i + 1,
                    "action": f"{action.type}({st})",
                    "desc": f"[操作前] {desc}",
                    "screenshot": pre_b64,
                })
                print(f"  [操作截图] 步骤 {i+1} 操作前截图完成 ({len(pre_shot)} bytes)")
            except Exception as e:
                print(f"  [操作截图] 步骤 {i+1} 操作前截图失败: {e}")

            if action.wait_for_navigation and action.type in (ActionType.CLICK, ActionType.PRESS_KEY):
                # Remove target="_blank" so navigation stays in current tab
                if action.selector:
                    try:
                        await page.evaluate("""(info) => {
                            let el;
                            if (info.st === 'css') {
                                el = document.querySelector(info.sel);
                            } else if (info.st === 'id') {
                                el = document.getElementById(info.sel);
                            } else if (info.st === 'test_id') {
                                el = document.querySelector('[data-testid="' + info.sel + '"]');
                            } else if (info.st === 'xpath') {
                                el = document.evaluate(info.sel, document, null,
                                    XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
                            } else if (info.st === 'text') {
                                const all = document.querySelectorAll('a');
                                for (const a of all) {
                                    if ((a.textContent || '').trim().includes(info.sel)) {
                                        el = a; break;
                                    }
                                }
                            }
                            if (el) {
                                const a = el.closest ? el.closest('a') : el;
                                if (a && a.tagName === 'A' && a.getAttribute('target') === '_blank') {
                                    a.removeAttribute('target');
                                }
                            }
                        }""", {"sel": action.selector, "st": st})
                    except Exception as e:
                        print(f"  [target] 移除 target=_blank 失败(可忽略): {e}")

                # Race: listen for both same-page navigation and new-tab popup
                popup_page = None

                def _on_popup(p):
                    nonlocal popup_page
                    popup_page = p

                page.once("popup", _on_popup)
                try:
                    # Try expect_navigation first; if a popup opens instead,
                    # the navigation will timeout but we'll have the popup.
                    async with page.expect_navigation(wait_until="domcontentloaded", timeout=8000):
                        await _do_action(page, action, st, allow_scroll)
                    try:
                        await page.wait_for_load_state("networkidle", timeout=10000)
                    except Exception:
                        pass
                    print(f"  -> 页面跳转完成, 当前 URL: {page.url}")
                except Exception as nav_err:
                    if "Timeout" not in str(nav_err):
                        raise
                    # Navigation timed out — check if a popup opened
                    if popup_page:
                        try:
                            await popup_page.wait_for_load_state("domcontentloaded", timeout=15000)
                        except Exception:
                            pass
                        print(f"  -> 新标签页打开, 切换到: {popup_page.url}")
                        page = popup_page
                    else:
                        url_after_nav = page.url
                        if url_after_nav != url_before:
                            print(f"  -> SPA 路由跳转, 当前 URL: {url_after_nav}")
                        else:
                            print(f"  -> 点击完成但无页面跳转, URL: {url_after_nav}")
                finally:
                    page.remove_listener("popup", _on_popup)
                # 跳转后重新注入登录态
                await _reinject_storage_after_navigation(page, page_config, token_profile)
            else:
                await _do_action(page, action, st, allow_scroll)

            if action.type != ActionType.WAIT:
                delay_ms = action.delay or 500
                await asyncio.sleep(delay_ms / 1000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass

            # 检测 SPA 路由跳转（URL 变了但没触发真正的 navigation）
            url_after = page.url
            if url_after != url_before and not (action.wait_for_navigation and action.type in (ActionType.CLICK, ActionType.PRESS_KEY)):
                print(f"  [检测] 操作后 URL 变化: {url_before[:60]} -> {url_after[:60]}")
                await _reinject_storage_after_navigation(page, page_config, token_profile)

            # 操作后截图 - wait for animations to settle first
            try:
                await page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            except Exception:
                await asyncio.sleep(0.3)
            try:
                shot = await page.screenshot(timeout=10000)
                shot_b64 = base64.b64encode(shot).decode()
                screenshots.append({
                    "step": i + 1,
                    "action": f"{action.type}({st})",
                    "desc": f"[操作后] {desc}",
                    "screenshot": shot_b64,
                })
                print(f"  [操作截图] 步骤 {i+1} 操作后截图完成 ({len(shot)} bytes)")
            except Exception as e:
                print(f"  [操作截图] 步骤 {i+1} 操作后截图失败: {e}")

        except Exception as e:
            err_msg = str(e)
            # If execution context was destroyed by navigation, wait for reload and continue
            if "context was destroyed" in err_msg or "Execution context" in err_msg:
                print(f"[Action {i+1}] 页面导航导致上下文销毁，等待重新加载...")
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=15000)
                    await page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                print(f"  -> 页面重新加载完成, URL: {page.url}")
                # 重新注入登录态
                await _reinject_storage_after_navigation(page, page_config, token_profile)
                # Take post-action screenshot after recovery
                try:
                    shot = await page.screenshot(timeout=10000)
                    shot_b64 = base64.b64encode(shot).decode()
                    screenshots.append({
                        "step": i + 1,
                        "action": f"{action.type}({st})",
                        "desc": f"[操作后-恢复] {desc}",
                        "screenshot": shot_b64,
                    })
                except Exception:
                    pass
                continue
            # 如果 click 被弹窗遮挡，自动关闭弹窗并重试一次
            if 'intercepts pointer events' in err_msg and action.type == ActionType.CLICK:
                print(f"[Action {i+1}] 检测到弹窗遮挡，尝试关闭后重试...")
                await _dismiss_page_load_modals(page, timeout_ms=1000)
                try:
                    await _do_action(page, action, st, allow_scroll)
                    await asyncio.sleep((action.delay or 500) / 1000)
                    try:
                        await page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:
                        pass
                    await asyncio.sleep(1)
                    try:
                        shot = await page.screenshot(timeout=10000)
                        shot_b64 = base64.b64encode(shot).decode()
                        screenshots.append({
                            "step": i + 1,
                            "action": f"{action.type}({st})",
                            "desc": f"[操作后] {desc}",
                            "screenshot": shot_b64,
                        })
                        print(f"  [操作截图] 步骤 {i+1} 重试成功 ({len(shot)} bytes)")
                    except Exception:
                        pass
                    continue
                except Exception as retry_err:
                    print(f"[Action {i+1}] 重试仍失败: {retry_err}")
                    e = retry_err

            print(f"[Action {i+1}] {action.type} 执行失败: {e}")
            # 诊断：检查目标元素和页面状态
            try:
                selector_val = action.selector or ''
                diag = await page.evaluate("""(info) => {
                    const result = { url: location.href, title: document.title };

                    // 1. 搜索目标文本/元素是否存在于页面中
                    if (info.selectorType === 'text' && info.selector) {
                        const allEls = document.querySelectorAll('*');
                        const matches = [];
                        for (const el of allEls) {
                            const t = (el.textContent || '').trim();
                            if (t.includes(info.selector) && el.children.length === 0) {
                                const rect = el.getBoundingClientRect();
                                if (rect.width > 0 && rect.height > 0) {
                                    matches.push({
                                        tag: el.tagName, text: t.slice(0, 60),
                                        visible: rect.width > 0 && rect.height > 0,
                                        inViewport: rect.top >= 0 && rect.top < window.innerHeight,
                                        pos: `(${Math.round(rect.left)},${Math.round(rect.top)})`,
                                        size: `${Math.round(rect.width)}x${Math.round(rect.height)}`,
                                    });
                                }
                            }
                        }
                        result.textMatches = matches.slice(0, 5);
                    } else if (info.selector) {
                        try {
                            const el = document.querySelector(info.selector);
                            if (el) {
                                const rect = el.getBoundingClientRect();
                                result.elementFound = true;
                                result.elementVisible = rect.width > 0 && rect.height > 0;
                                result.elementInViewport = rect.top >= 0 && rect.top < window.innerHeight;
                            } else {
                                result.elementFound = false;
                            }
                        } catch(e) { result.selectorError = e.message; }
                    }

                    // 2. 页面基本信息
                    result.bodyText = (document.body?.innerText || '').length;
                    result.scrollHeight = Math.max(document.body?.scrollHeight || 0, document.documentElement?.scrollHeight || 0);
                    result.hasModal = !!(document.querySelector('.ant-modal-wrap') || document.querySelector('[role="dialog"]'));

                    return result;
                }""", {"selector": selector_val, "selectorType": st})
                print(f"[Action {i+1} 诊断] 页面: {diag.get('url','?')[:80]}, title={diag.get('title','?')}")
                print(f"  页面文本={diag.get('bodyText',0)}字, scrollHeight={diag.get('scrollHeight',0)}px, 有弹窗={diag.get('hasModal',False)}")
                if 'textMatches' in diag:
                    if diag['textMatches']:
                        print(f"  文本匹配 '{selector_val}' 找到 {len(diag['textMatches'])} 个:")
                        for m in diag['textMatches']:
                            print(f"    <{m['tag']}> {m['size']} pos={m['pos']} 可见={m['visible']} 视口内={m['inViewport']} text=\"{m['text']}\"")
                    else:
                        print(f"  文本匹配 '{selector_val}' 未找到任何元素")
                elif 'elementFound' in diag:
                    if diag['elementFound']:
                        print(f"  元素 '{selector_val}' 存在, 可见={diag.get('elementVisible')}, 视口内={diag.get('elementInViewport')}")
                    else:
                        print(f"  元素 '{selector_val}' 不存在于 DOM 中")
                elif 'selectorError' in diag:
                    print(f"  选择器错误: {diag['selectorError']}")
            except Exception as diag_err:
                print(f"[Action {i+1} 诊断失败]: {diag_err}")
            try:
                shot = await page.screenshot(timeout=10000)
                shot_b64 = base64.b64encode(shot).decode()
                screenshots.append({
                    "step": i + 1,
                    "action": f"{action.type}({st})",
                    "desc": f"[失败] {desc}",
                    "screenshot": shot_b64,
                })
            except Exception:
                pass

    return page, screenshots


_SWIPER_BULLET_RE = re.compile(
    r'\.swiper-pagination-bullet(?::nth-child\((\d+)\))?'
)


def _parse_swiper_bullet_index(selector: str, selector_type: str):
    """If selector targets a swiper pagination bullet, return 0-based slide index; else None."""
    if selector_type != "css":
        return None
    m = _SWIPER_BULLET_RE.search(selector)
    if m:
        return int(m.group(1)) - 1 if m.group(1) else 0
    return None


def _extract_swiper_container(selector: str):
    """Extract container CSS prefix before .swiper-pagination-bullet, or None."""
    idx = selector.find('.swiper-pagination-bullet')
    if idx > 0:
        return selector[:idx].strip()
    return None


async def _swiper_slide_to(page: Page, selector: str, selector_type: str,
                           slide_index: int, allow_scroll: bool = False):
    """Navigate swiper to a specific slide. Try clicking bullet first; fallback to JS API."""
    # Try clicking the pagination bullet if it exists in the DOM
    try:
        loc = _resolve_locator(page, selector, selector_type)
        count = await loc.count()
        if count > 0:
            await loc.first.click(timeout=5000)
            print(f"  [Swiper] Clicked pagination bullet: {selector}")
            return
    except Exception:
        pass

    # Fallback: Swiper JS API
    container_sel = _extract_swiper_container(selector)
    print(f"  [Swiper] Pagination bullet not found, using JS API slideTo({slide_index})")

    result = await page.evaluate("""(args) => {
        const containerSel = args.container;
        const targetIndex = args.index;
        let swipers = [];

        if (containerSel) {
            const container = document.querySelector(containerSel);
            if (container) {
                const el = container.querySelector('.swiper') || container.closest('.swiper');
                if (el && el.swiper) swipers.push(el.swiper);
            }
        }

        if (swipers.length === 0) {
            document.querySelectorAll('.swiper').forEach(el => {
                if (el.swiper) swipers.push(el.swiper);
            });
        }

        // Use the first swiper with enough slides
        for (const swiper of swipers) {
            if (swiper.slides && swiper.slides.length > targetIndex) {
                swiper.slideTo(targetIndex, 300);
                return { ok: true, total: swiper.slides.length, index: targetIndex };
            }
        }

        return { ok: false, found: swipers.length };
    }""", {"container": container_sel, "index": slide_index})

    if result.get("ok"):
        print(f"  [Swiper] slideTo({slide_index}) success ({result['total']} total slides)")
        await asyncio.sleep(0.5)
    else:
        raise Exception(
            f"Swiper slide navigation failed: no swiper with >={slide_index + 1} slides "
            f"(found {result.get('found', 0)} swipers)"
        )


async def _do_action(page: Page, action: ActionStep, st: str, allow_scroll: bool = False):
    """执行单个操作步骤"""
    if action.type == ActionType.CLICK:
        if action.selector:
            # Swiper pagination bullet: try DOM click, fallback to JS API
            swiper_idx = _parse_swiper_bullet_index(action.selector, st)
            if swiper_idx is not None:
                await _swiper_slide_to(page, action.selector, st, swiper_idx, allow_scroll)
            else:
                await _resolve_click(page, action.selector, st, allow_scroll=allow_scroll)
        elif action.x is not None and action.y is not None:
            await page.mouse.click(action.x, action.y)

    elif action.type == ActionType.INPUT:
        if action.selector and action.value is not None:
            await _resolve_fill(page, action.selector, st, action.value, allow_scroll=allow_scroll)

    elif action.type == ActionType.HOVER:
        if action.selector:
            await _resolve_hover(page, action.selector, st, allow_scroll=allow_scroll)

    elif action.type == ActionType.SCROLL:
        scroll_y = action.y or 500
        scroll_x = action.x or 0
        await page.evaluate(f"window.scrollBy({scroll_x}, {scroll_y})")

    elif action.type == ActionType.WAIT:
        wait_time = action.delay or 1000
        await asyncio.sleep(wait_time / 1000)

    elif action.type == ActionType.SELECT:
        if action.selector and action.value:
            await _resolve_select(page, action.selector, st, action.value, allow_scroll=allow_scroll)

    elif action.type == ActionType.PRESS_KEY:
        if action.value:
            await page.keyboard.press(action.value)


async def _prepare_page(page_config: PageConfig, viewport: ViewportConfig, wait_after_load: int = 5000,
                        user_id: str = None, allow_scroll_find: bool = False):
    """
    启动浏览器、创建页面并完成导航和预处理。
    返回 (playwright_instance, browser_or_context, page, action_shots, temp_profile_dir) 五元组。
    异常时内部自动清理已创建的 playwright/浏览器资源，不会泄漏。
    """
    p = await async_playwright().start()
    try:
        browser_or_ctx, page, action_shots, temp_profile_dir = await _prepare_page_impl(
            p, page_config, viewport, wait_after_load, user_id, allow_scroll_find)
        return p, browser_or_ctx, page, action_shots, temp_profile_dir
    except Exception:
        # playwright.stop() 会同时关闭所有浏览器和上下文
        try:
            await p.stop()
        except Exception:
            pass
        raise


async def _wait_for_page_ready(page, wait_ms: int = 5000, label: str = "准备页面"):
    """Wait for page to be fully loaded: networkidle, fonts, images, layout stability, content readiness.

    Reusable for both initial page load and post-action navigation.
    """
    # 1. networkidle
    try:
        await page.wait_for_load_state("networkidle", timeout=wait_ms)
        print(f"[{label}] ✓ 页面达到 networkidle 状态")
    except Exception:
        print(f"[{label}] networkidle 未达到 ({wait_ms}ms内), 继续...")

    # 2. Web fonts
    try:
        await page.evaluate("() => document.fonts.ready", timeout=3000)
        print(f"[{label}] ✓ 字体加载完成")
    except Exception:
        print(f"[{label}] 字体加载超时, 继续...")

    # 3. Visible images (max 5s, poll every 500ms)
    _img_done = False
    for _img_i in range(10):
        try:
            img_status = await page.evaluate("""() => {
                const imgs = Array.from(document.querySelectorAll('img[src], img[srcset]'));
                const visible = imgs.filter(img => img.offsetParent !== null);
                if (visible.length === 0) return { done: true, total: 0, loaded: 0 };
                const loaded = visible.filter(img => img.complete && img.naturalWidth > 0);
                return { done: loaded.length >= visible.length, total: visible.length, loaded: loaded.length };
            }""")
            if img_status.get("done"):
                print(f"[{label}] ✓ 图片加载完成 ({img_status.get('loaded')}/{img_status.get('total')})")
                _img_done = True
                break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    if not _img_done:
        print(f"[{label}] ⚠ 图片加载超时 (5s), 继续...")

    # 4. Layout stability (max 4s, require 2 consecutive stable readings)
    _last_height = -1
    _stable_count = 0
    for _stab_i in range(8):
        try:
            h = await page.evaluate("""() => {
                let maxH = Math.max(
                    document.body ? document.body.scrollHeight : 0,
                    document.documentElement ? document.documentElement.scrollHeight : 0
                );
                for (const sel of ['#app', '#root', '#__next', '#__nuxt', '.app-wrapper']) {
                    const el = document.querySelector(sel);
                    if (el && el.scrollHeight > 0) maxH = Math.max(maxH, el.scrollHeight);
                }
                return maxH;
            }""")
            if h == _last_height:
                _stable_count += 1
                if _stable_count >= 2:
                    print(f"[{label}] ✓ 布局稳定 (height={h}, 等了{_stab_i * 500}ms)")
                    break
            else:
                _stable_count = 0
            _last_height = h
        except Exception:
            break
        await asyncio.sleep(0.5)

    # 5. Content readiness (skeleton/spinner detection)
    content_ready = False
    check_rounds = min(max(1, wait_ms // 500), 20)  # cap at 20 rounds (10s)
    stage_deadline = asyncio.get_event_loop().time() + (check_rounds * 0.5)
    for i in range(check_rounds):
        if asyncio.get_event_loop().time() >= stage_deadline:
            print(f"[{label}] ⚠ 内容就绪检测超时 (达到阶段截止时间)")
            break
        try:
            check = await page.evaluate("""() => {
                const body = document.body;
                if (!body) return { ready: false, textLen: 0 };
                const text = (body.innerText || '').trim();
                const images = document.querySelectorAll('img[src], img[srcset]');
                const hasImages = images.length > 3;
                const hasText = text.length > 200;
                const hasSkeletons = document.querySelectorAll(
                    '[class*="skeleton"], [class*="Skeleton"], [class*="loading"], [class*="spinner"], [class*="placeholder"]'
                ).length;
                const isReady = (hasText || hasImages) && hasSkeletons < 3;
                return { ready: isReady, textLen: text.length, imgCount: images.length, skeletons: hasSkeletons };
            }""")
            if check.get("ready"):
                print(f"[{label}] ✓ 页面内容已就绪 (等了{(i+1)*500}ms, text={check.get('textLen')}字, img={check.get('imgCount')}张)")
                content_ready = True
                break
        except Exception as check_err:
            err_str = str(check_err)
            if "context was destroyed" in err_str or "navigation" in err_str.lower():
                print(f"[{label}] 检测到页面导航，等待重新加载...")
                remaining_ms = max(1000, int((stage_deadline - asyncio.get_event_loop().time()) * 1000))
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=min(remaining_ms, 15000))
                    remaining_ms = max(1000, int((stage_deadline - asyncio.get_event_loop().time()) * 1000))
                    await page.wait_for_load_state("networkidle", timeout=min(remaining_ms, 10000))
                except Exception:
                    pass
        await asyncio.sleep(0.5)

    if not content_ready:
        print(f"[{label}] ⚠ {wait_ms}ms内未检测到充足内容, 使用当前状态截图")


async def _prepare_page_impl(p, page_config: PageConfig, viewport: ViewportConfig, wait_after_load: int = 5000,
                              user_id: str = None, allow_scroll_find: bool = False,
                              existing_browser=None):
    """_prepare_page 的实际实现，p 由调用方管理生命周期。
    existing_browser: 传入已有浏览器实例则复用（仅传统模式），跳过浏览器启动。"""
    from urllib.parse import urlparse

    browser_or_ctx = None
    temp_profile_dir = None

    extra_headers = {}
    token_profile = None
    use_persistent = False

    if page_config.token_id and page_config.token_id not in (None, "", "undefined"):
        token_profile = token_store.get_token(page_config.token_id, user_id=user_id)
        if not token_profile:
            raise ValueError(f"Token 配置 '{page_config.token_id}' 不存在")
        print(f"[准备页面] 使用 Token: {token_profile.name} (id={token_profile.id})")
        if token_profile.headers:
            for h in token_profile.headers:
                extra_headers[h.key] = h.value
        use_persistent = _has_profile(page_config.token_id)
    else:
        print(f"[准备页面] 未选择 Token, URL={page_config.url}")

    if page_config.headers:
        for h in page_config.headers:
            extra_headers[h.key] = h.value

    # ===== 持久化模式：复用 auto_login 保存的完整浏览器 profile =====
    temp_profile_dir = None
    if use_persistent:
        if existing_browser:
            print(f"[准备页面] ⚠ existing_browser 与持久化模式不兼容，忽略 existing_browser，使用持久化 profile")
            existing_browser = None
        import shutil, tempfile
        orig_profile_dir = _get_profile_dir(page_config.token_id)
        temp_profile_dir = tempfile.mkdtemp(prefix=f"udiff_profile_{page_config.token_id}_")
        shutil.copytree(orig_profile_dir, temp_profile_dir, dirs_exist_ok=True)
        print(f"[准备页面] ✓ 使用持久化浏览器 profile 副本 (原始: {orig_profile_dir})")
        chromium_path = _find_full_chromium()
        launch_kwargs = dict(
            headless=True,
            args=BROWSER_LAUNCH_ARGS,
            viewport={"width": viewport.width, "height": viewport.height},
            device_scale_factor=viewport.device_scale_factor,
            extra_http_headers=extra_headers if extra_headers else None,
            ignore_https_errors=True,
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        if chromium_path:
            launch_kwargs["executable_path"] = chromium_path
            print(f"[准备页面] 使用完整 Chromium: {os.path.basename(chromium_path)}")
        context = await p.chromium.launch_persistent_context(temp_profile_dir, **launch_kwargs)
        await context.add_init_script(STEALTH_JS)
        browser_or_ctx = context
        page = context.pages[0] if context.pages else await context.new_page()
    else:
        # ===== 传统模式：手动注入 cookies/localStorage =====
        temp_profile_dir = None
        if existing_browser:
            browser = existing_browser
            print(f"[准备页面] 复用已有浏览器实例")
        else:
            print(f"[准备页面] 无持久化 profile, 使用传统注入模式")
            chromium_path = _find_full_chromium()
            launch_kw = dict(headless=True, args=BROWSER_LAUNCH_ARGS)
            if chromium_path:
                launch_kw["executable_path"] = chromium_path
                print(f"[准备页面] 使用完整 Chromium: {os.path.basename(chromium_path)}")
            browser = await p.chromium.launch(**launch_kw)
        context = await browser.new_context(
            viewport={"width": viewport.width, "height": viewport.height},
            device_scale_factor=viewport.device_scale_factor,
            extra_http_headers=extra_headers if extra_headers else None,
            ignore_https_errors=True,
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        await context.add_init_script(STEALTH_JS)
        browser_or_ctx = context if existing_browser else browser
        page = await context.new_page()

        parsed = urlparse(page_config.url)
        target_host = parsed.hostname

        def _get_root_domain(hostname: str) -> str:
            parts = hostname.split(".")
            if len(parts) >= 2:
                return "." + ".".join(parts[-2:])
            return "." + hostname

        def _get_all_cookie_domains(original_domain: str, target_hostname: str) -> list:
            domains = set()
            orig = (original_domain or "").lstrip(".")
            target_root = _get_root_domain(target_hostname).lstrip(".")
            if orig:
                domains.add("." + orig)
            if target_root:
                domains.add("." + target_root)
            DOMAIN_ALIASES = {}
            for d in list(domains):
                root = d.lstrip(".")
                if root in DOMAIN_ALIASES:
                    for alias in DOMAIN_ALIASES[root]:
                        domains.add("." + alias)
            return list(domains)

        if token_profile and token_profile.cookies:
            cookies = []
            for c in token_profile.cookies:
                all_domains = _get_all_cookie_domains(c.domain, target_host)
                for dom in all_domains:
                    ck = {
                        "name": c.name, "value": c.value,
                        "domain": dom, "path": c.path or "/",
                    }
                    # 保留 httpOnly/secure/sameSite 属性，确保和原始 cookie 行为一致
                    if getattr(c, 'httpOnly', None):
                        ck["httpOnly"] = True
                    if getattr(c, 'secure', None):
                        ck["secure"] = True
                    if getattr(c, 'sameSite', None) and c.sameSite != "Lax":
                        ck["sameSite"] = c.sameSite
                    # 保留过期时间，避免持久 cookie 变成 session cookie
                    if getattr(c, 'expires', None) and c.expires > 0:
                        ck["expires"] = c.expires
                    cookies.append(ck)
            if cookies:
                await context.add_cookies(cookies)
                unique_domains = sorted(set(ck["domain"] for ck in cookies))
                print(f"[准备页面] 已注入 {len(cookies)} 个 cookies, 覆盖域名: {unique_domains}")

        if page_config.cookies:
            cookies = []
            for c in page_config.cookies:
                cookies.append({
                    "name": c.name, "value": c.value,
                    "domain": c.domain or target_host, "path": c.path or "/",
                })
            if cookies:
                await context.add_cookies(cookies)

        has_local_storage = token_profile and token_profile.local_storage and len(token_profile.local_storage) > 0
        if has_local_storage:
            import json as _json
            ls_items = dict(token_profile.local_storage)
            if 'persist:root' in ls_items:
                try:
                    pr = _json.loads(ls_items['persist:root'])
                    cleaned_pr = {}
                    if 'auth' in pr:
                        cleaned_pr['auth'] = pr['auth']
                    if '_persist' in pr:
                        cleaned_pr['_persist'] = pr['_persist']
                    ls_items['persist:root'] = _json.dumps(cleaned_pr, ensure_ascii=False)
                    print(f"[准备页面] persist:root 已清理, 保留 auth + _persist (去掉 {len(pr) - len(cleaned_pr)} 个页面状态)")
                except Exception as e:
                    print(f"[准备页面] persist:root 清理失败, 使用原始值: {e}")

            items_json = _json.dumps(ls_items, ensure_ascii=False)
            init_js = f"""(() => {{
                try {{
                    const items = {items_json};
                    for (const [k, v] of Object.entries(items)) {{
                        window.localStorage.setItem(k, v);
                    }}
                }} catch(e) {{}}
            }})()"""
            await context.add_init_script(init_js)
            print(f"[准备页面] 已注册 init_script 注入 {len(ls_items)} 个 localStorage 项")
            for key in ls_items:
                val_preview = ls_items[key][:50] + "..." if len(ls_items[key]) > 50 else ls_items[key]
                print(f"  {key} = {val_preview}")

    # ===== 以下为通用逻辑（两种模式共用）=====
    console_errors = []
    api_responses = []
    page.on("pageerror", lambda err: console_errors.append(str(err)))

    # Auto-dismiss native browser dialogs (alert/confirm/prompt) to prevent hanging
    async def _safe_dismiss_dialog(dialog):
        try:
            await dialog.dismiss()
        except Exception:
            pass
    page.on("dialog", lambda d: asyncio.ensure_future(_safe_dismiss_dialog(d)))

    def _on_response(resp):
        url = resp.url
        if any(ext in url for ext in ['.js', '.css', '.png', '.jpg', '.svg', '.woff', '.ico']):
            return
        status = resp.status
        if status >= 400 or '/api/' in url:
            api_responses.append(f"{resp.request.method} {url[:100]} -> {status}")
    page.on("response", _on_response)

    target_url = page_config.url
    # wait_after_load 单位为毫秒，兼容旧数据（<=60 视为秒）
    wait_ms = wait_after_load if wait_after_load > 60 else wait_after_load * 1000
    print(f"[准备页面] 导航到目标 URL: {target_url} (最大等待={wait_ms}ms)")
    try:
        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
    except Exception as nav_err:
        print(f"[准备页面] 导航异常: {str(nav_err)[:120]}")

    # Wait for any client-side redirects to settle (e.g. logged-in user hitting /registration)
    await asyncio.sleep(0.3)
    _redirected = False
    for _nav_i in range(3):
        url_before = page.url
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=2000)
        except Exception:
            pass
        if page.url == url_before:
            break
        _redirected = True
        print(f"[准备页面] 检测到重定向: {url_before[:80]} -> {page.url[:80]}, 等待稳定...")
        try:
            await page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
    if _redirected:
        print(f"[准备页面] 页面最终URL: {page.url[:120]} (原目标: {target_url[:80]})")

    await _wait_for_page_ready(page, wait_ms)

    # Update baseline URL to post-redirect value (for post-action navigation detection)
    # Captured AFTER readiness checks, since they may trigger additional redirects
    settled_url = page.url

    print(f"[准备页面] 页面加载完成, 最终 URL: {page.url}")

    if console_errors:
        print(f"[准备页面] ⚠ 检测到 {len(console_errors)} 个页面JS错误:")
        for err in console_errors[:5]:
            print(f"  {err[:200]}")

    if api_responses:
        print(f"[准备页面] API 响应 ({len(api_responses)} 个):")
        for ar in api_responses[:10]:
            print(f"  {ar}")

    if page_config.wait_for:
        try:
            await page.wait_for_selector(
                page_config.wait_for, timeout=page_config.wait_timeout or 10000
            )
        except Exception as e:
            print(f"等待选择器 '{page_config.wait_for}' 超时: {e}")

    # Stabilize page before actions/screenshot: dismiss popups, disable animations, hide dynamic elements
    await _stabilize_page_for_screenshot(page)

    # Dismiss page-load modals (marketing popups, etc.) that may obstruct screenshots
    await _dismiss_page_load_modals(page, timeout_ms=3000)

    # Wait for two animation frames so stabilization CSS and modal dismissal take effect
    try:
        await page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        await asyncio.sleep(0.5)
    except Exception:
        await asyncio.sleep(0.8)

    action_shots = []
    if page_config.actions:
        page, action_shots = await _execute_actions(page, page_config.actions, allow_scroll=allow_scroll_find,
                                                 page_config=page_config, token_profile=token_profile)
        await asyncio.sleep(0.5)

        # If actions navigated to a different page, wait for it to fully load
        current_url = page.url
        if current_url != settled_url:
            print(f"[准备页面] 操作后页面跳转到: {current_url[:100]}, 等待加载完成...")
            await _wait_for_page_ready(page, wait_ms, label="导航后就绪")
            await _stabilize_page_for_screenshot(page)

    # 统一滚动到页面顶部，确保截图起始位置一致
    try:
        await page.evaluate("""() => {
            window.scrollTo(0, 0);
            if (document.documentElement) document.documentElement.scrollTop = 0;
            if (document.body) document.body.scrollTop = 0;
            // Also reset SPA container scroll positions
            for (const sel of ['#app', '#root', '#__next', '#__nuxt', '.app-wrapper']) {
                const el = document.querySelector(sel);
                if (el) el.scrollTop = 0;
            }
        }""")
        await asyncio.sleep(0.3)
    except Exception:
        pass

    # 页面加载成功后，将最新的 cookies/localStorage 回写数据库
    # 这样即使容器重建导致浏览器 profile 丢失，传统注入模式也能用最新的登录态
    if token_profile and page_config.token_id:
        try:
            # 收集 token 原始 cookies 的域名，用于过滤第三方 cookies
            orig_domains = set()
            if token_profile.cookies:
                for c in token_profile.cookies:
                    d = (c.domain or "").lstrip(".")
                    if d:
                        orig_domains.add(d)
            await _refresh_token_credentials(page, page_config.token_id, orig_domains or None)
        except Exception as e:
            print(f"[准备页面] 刷新 Token 凭据失败（不影响截图）: {e}")

    return browser_or_ctx, page, action_shots, temp_profile_dir


async def _wait_fonts_or_skip(page, timeout_ms=3000):
    """等待字体加载完成，超时则跳过，让浏览器自然显示 fallback 字体"""
    try:
        fonts_loaded = await page.evaluate(
            """(timeout) => new Promise(resolve => {
                const timer = setTimeout(() => resolve(false), timeout);
                document.fonts.ready.then(() => { clearTimeout(timer); resolve(true); }).catch(() => resolve(false));
            })""", timeout_ms
        )
        if not fonts_loaded:
            print("[字体] 字体加载超时，跳过字体等待（保留 @font-face 规则，使用浏览器 fallback）")
            # Give a brief moment for layout to settle with fallback fonts
            await asyncio.sleep(0.2)
    except Exception:
        pass


async def _warmup_lazy_content(page: Page, scroll_height: int, vh: int):
    """Scroll through full page to trigger lazy-loaded content, then return to top."""
    step = max(vh - 50, 200)
    y = 0
    while y < scroll_height:
        y = min(y + step, scroll_height)
        await page.evaluate(f"window.scrollTo({{top: {y}, behavior: 'instant'}})")
        await asyncio.sleep(0.2)
    await page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    await asyncio.sleep(0.5)


async def _wait_for_post_warmup_ready(page: Page, label: str = "懒加载就绪"):
    """Lightweight readiness check after warmup scroll triggers lazy content."""
    # 1. Network idle — catch pending image/resource requests
    try:
        await page.wait_for_load_state("networkidle", timeout=3000)
        print(f"[{label}] ✓ 网络空闲")
    except Exception:
        print(f"[{label}] 网络未完全空闲 (3s), 继续...")

    # 2. Image loading (max 8s, poll every 500ms)
    for _i in range(16):
        try:
            img_status = await page.evaluate("""() => {
                const imgs = Array.from(document.querySelectorAll('img[src], img[srcset]'));
                const visible = imgs.filter(img => img.offsetParent !== null);
                if (visible.length === 0) return { done: true, total: 0, loaded: 0 };
                const loaded = visible.filter(img => img.complete && img.naturalWidth > 0);
                return { done: loaded.length >= visible.length, total: visible.length, loaded: loaded.length };
            }""")
            if img_status.get("done"):
                print(f"[{label}] ✓ 图片全部加载 ({img_status.get('loaded')}/{img_status.get('total')})")
                break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    else:
        print(f"[{label}] ⚠ 图片加载超时 (8s), 继续...")

    # 3. Layout stability — require 2 consecutive stable readings
    _last_height = -1
    _stable_count = 0
    for _ in range(8):
        try:
            h = await page.evaluate("""() => {
                let maxH = Math.max(
                    document.body ? document.body.scrollHeight : 0,
                    document.documentElement ? document.documentElement.scrollHeight : 0
                );
                for (const sel of ['#app', '#root', '#__next', '#__nuxt', '.app-wrapper']) {
                    const el = document.querySelector(sel);
                    if (el && el.scrollHeight > 0) maxH = Math.max(maxH, el.scrollHeight);
                }
                return maxH;
            }""")
            if h == _last_height:
                _stable_count += 1
                if _stable_count >= 2:
                    print(f"[{label}] ✓ 布局稳定 (height={h})")
                    break
            else:
                _stable_count = 0
            _last_height = h
        except Exception:
            break
        await asyncio.sleep(0.5)


async def _take_screenshot_from_page(
    page, action_shots: List[dict], full_page: bool,
    viewport: ViewportConfig,
    ignore_images: bool = False,
    ignore_image_selectors: List[str] = None,
    label: str = "截图",
) -> Tuple[bytes, List[dict], List[dict]]:
    """Shared screenshot logic: page diagnosis, font wait, warmup scroll, capture.
    Returns (screenshot_bytes, action_shots, image_regions)."""
    use_full_page = full_page
    try:
        pre_info = await page.evaluate("""() => ({
            url: location.href,
            title: document.title,
            bodyH: document.body ? document.body.scrollHeight : 0,
            htmlH: document.documentElement ? document.documentElement.scrollHeight : 0,
            textLen: (document.body?.innerText || '').trim().length,
        })""")
        body_h = pre_info.get('bodyH', 0)
        html_h = pre_info.get('htmlH', 0)
        print(f"[{label}诊断] url={pre_info.get('url','?')[:80]}, title={pre_info.get('title','?')}, "
              f"bodyH={body_h}, htmlH={html_h}, text={pre_info.get('textLen')}字")
        if use_full_page and body_h < 100:
            print(f"[{label}] body 高度过小 ({body_h}px), 自动切换为视口截图")
            use_full_page = False
    except Exception as diag_err:
        print(f"[{label}诊断] 跳过: {str(diag_err)[:80]}")
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass

    try:
        await _wait_fonts_or_skip(page)
    except Exception:
        pass

    if use_full_page:
        try:
            dims = await page.evaluate("() => ({vh: window.innerHeight, sh: Math.max(document.body?.scrollHeight||0, document.documentElement?.scrollHeight||0)})")
            if dims['sh'] > dims['vh'] * 1.5:
                await _warmup_lazy_content(page, dims['sh'], dims['vh'])
                await _stabilize_page_for_screenshot(page)
        except Exception as warmup_err:
            print(f"[{label}] warmup 异常: {str(warmup_err)[:80]}")
        try:
            await _wait_for_post_warmup_ready(page)
        except Exception:
            pass

    image_regions = await _collect_image_regions(page, ignore_images, ignore_image_selectors,
                                                 scale=viewport.device_scale_factor,
                                                 use_absolute=use_full_page)

    try:
        img = await page.screenshot(full_page=use_full_page, type="jpeg", quality=95, timeout=15000)
        if len(img) < 10000:
            print(f"[{label}] ⚠ 截图过小 ({len(img)} bytes), 尝试视口截图回退...")
            img2 = await page.screenshot(full_page=False, type="jpeg", quality=95, timeout=10000)
            if len(img2) > len(img):
                return img2, action_shots, image_regions
        return img, action_shots, image_regions
    except Exception as e:
        print(f"[{label}] full_page={use_full_page} 超时/失败, 回退视口截图: {str(e)[:60]}")
        try:
            return await page.screenshot(full_page=False, type="jpeg", quality=95, timeout=10000), action_shots, image_regions
        except Exception as e2:
            print(f"[{label}] 视口截图也失败: {str(e2)[:60]}")
            raise


async def capture_screenshot(
    page_config: PageConfig,
    viewport: ViewportConfig,
    full_page: bool = True,
    wait_after_load: int = 5000,
    user_id: str = None,
    allow_scroll_find: bool = False,
    ignore_images: bool = False,
    ignore_image_selectors: List[str] = None,
) -> Tuple[bytes, List[dict], List[dict]]:
    """捕获单个页面的完整截图，返回 (截图bytes, 操作步骤截图列表, 图片忽略区域列表)"""
    p = browser_or_ctx = page = _tmp_profile = None
    action_shots = []
    p, browser_or_ctx, page, action_shots, _tmp_profile = await _prepare_page(
        page_config, viewport, wait_after_load=wait_after_load,
        user_id=user_id, allow_scroll_find=allow_scroll_find)
    try:
        return await _take_screenshot_from_page(
            page, action_shots, full_page, viewport,
            ignore_images=ignore_images,
            ignore_image_selectors=ignore_image_selectors,
            label="截图")
    finally:
        if browser_or_ctx:
            await browser_or_ctx.close()
        if p:
            await p.stop()
        _cleanup_temp_profile(_tmp_profile)


async def launch_browser_for_retry(p):
    """Launch a standalone browser for retry use. Caller must close it when done."""
    chromium_path = _find_full_chromium()
    launch_kw = dict(headless=True, args=BROWSER_LAUNCH_ARGS)
    if chromium_path:
        launch_kw["executable_path"] = chromium_path
    return await p.chromium.launch(**launch_kw)


async def capture_screenshot_reuse_browser(
    p, browser,
    page_config: PageConfig,
    viewport: ViewportConfig,
    full_page: bool = True,
    wait_after_load: int = 5000,
    user_id: str = None,
    ignore_images: bool = False,
    ignore_image_selectors: List[str] = None,
) -> Tuple[bytes, List[dict], List[dict]]:
    """Like capture_screenshot but reuses an existing Playwright instance and browser.
    Creates a new context+page per call and closes them afterward (browser stays open).
    Only works for non-persistent (traditional) mode."""
    browser_or_ctx, page, action_shots, _tmp_profile = await _prepare_page_impl(
        p, page_config, viewport, wait_after_load=wait_after_load,
        user_id=user_id, allow_scroll_find=False,
        existing_browser=browser)
    try:
        return await _take_screenshot_from_page(
            page, action_shots, full_page, viewport,
            ignore_images=ignore_images,
            ignore_image_selectors=ignore_image_selectors,
            label="截图-重试")
    finally:
        await browser_or_ctx.close()
        _cleanup_temp_profile(_tmp_profile)


async def capture_scroll_segments(
    page_config: PageConfig,
    viewport: ViewportConfig,
    logs: List[str] = None,
    label: str = "",
    overlap_ratio: float = 0.2,
    wait_after_load: int = 5000,
    user_id: str = None,
    ignore_images: bool = False,
    ignore_image_selectors: List[str] = None,
) -> Tuple[List[Tuple[int, bytes]], List[dict], List[List[dict]]]:
    """
    逐段截图：自动检测可滚动容器，每次截取当前视口并下滑。
    相邻两段保留 overlap_ratio 比例的重叠区域，确保不遗漏任何内容。
    返回 ([(scroll_y, screenshot_bytes), ...], action_shots, per_segment_image_regions) 元组。
    """
    if logs is None:
        logs = []

    def log(msg):
        line = f"[{label}] {msg}" if label else msg
        logs.append(line)
        print(line)

    async def _safe_evaluate(pg, expression, arg=None, retries=2):
        """Execute page.evaluate with navigation recovery."""
        for attempt in range(retries + 1):
            try:
                if arg is not None:
                    return await pg.evaluate(expression, arg)
                return await pg.evaluate(expression)
            except Exception as e:
                err_str = str(e).lower()
                if "context was destroyed" in err_str or "execution context" in err_str or "navigation" in err_str:
                    if attempt < retries:
                        log(f"page.evaluate 因页面导航失败，等待重新加载后重试 ({attempt+1}/{retries})...")
                        try:
                            await pg.wait_for_load_state("domcontentloaded", timeout=15000)
                        except Exception:
                            pass
                        try:
                            await pg.wait_for_load_state("networkidle", timeout=10000)
                        except Exception:
                            pass
                        await asyncio.sleep(1)
                        continue
                raise

    p = browser_or_ctx = page = _tmp_profile = None
    _scroll_action_shots = []
    p, browser_or_ctx, page, _scroll_action_shots, _tmp_profile = await _prepare_page(
        page_config, viewport, wait_after_load=wait_after_load,
        user_id=user_id, allow_scroll_find=True)
    try:
        # 提前等待字体加载（超时则跳过），避免后续每段截图都卡在字体上
        await _wait_fonts_or_skip(page)

        vh = viewport.height
        overlap = int(vh * overlap_ratio)
        step = max(vh - overlap, 1)
        log(f"视口高度={vh}px, 滚动步长={step}px, 重叠={overlap}px")

        scroll_info = await _safe_evaluate(page, """() => {
            const body = document.body;
            const html = document.documentElement;
            const bodyH = body ? body.scrollHeight : 0;
            const htmlH = html ? html.scrollHeight : 0;
            const windowH = window.innerHeight;
            const windowScrollable = Math.max(bodyH, htmlH) > windowH + 50;

            // ========== 1. 检测 scroll-snap ==========
            function getSnap(el) {
                if (!el) return 'none';
                const st = window.getComputedStyle(el);
                return st.scrollSnapType || st.webkitScrollSnapType || 'none';
            }
            const htmlSnap = getSnap(html);
            const bodySnap = getSnap(body);
            const hasWindowSnap = (htmlSnap !== 'none' && htmlSnap !== '')
                               || (bodySnap !== 'none' && bodySnap !== '');

            // ========== 2. 检测 fixed/sticky 元素 (头部/底部栏) ==========
            let fixedTopH = 0, fixedBottomH = 0;
            for (const el of document.querySelectorAll('*')) {
                const st = window.getComputedStyle(el);
                if (st.position !== 'fixed' && st.position !== 'sticky') continue;
                if (st.display === 'none' || st.visibility === 'hidden') continue;
                const rect = el.getBoundingClientRect();
                if (rect.width < 100 || rect.height < 5 || rect.height > windowH * 0.4) continue;
                if (rect.top <= 5) fixedTopH = Math.max(fixedTopH, Math.ceil(rect.bottom));
                if (rect.bottom >= windowH - 5) fixedBottomH = Math.max(fixedBottomH, Math.ceil(windowH - rect.top));
            }

            // ========== 3. 检测可滚动容器 ==========
            function isScrollable(el) {
                const st = window.getComputedStyle(el);
                const ovY = st.overflowY;
                const ovAll = st.overflow;
                return ['auto', 'scroll', 'overlay'].some(v => ovY === v || ovAll === v);
            }

            // 3a. 优先尝试常见 SPA 框架根容器的直接子元素
            let spaContainer = null;
            const spaRoots = ['#__next', '#app', '#root', '#__nuxt', '.app-wrapper'];
            for (const sel of spaRoots) {
                try {
                    const root = document.querySelector(sel);
                    if (!root) continue;
                    // 检查根容器自身
                    if (isScrollable(root) && root.scrollHeight > root.clientHeight + 10 && root.clientHeight >= 200) {
                        if (!spaContainer || root.scrollHeight > spaContainer.scrollHeight) spaContainer = root;
                    }
                    // 检查直接子元素
                    for (const child of root.children) {
                        if (child.tagName === 'SCRIPT' || child.tagName === 'STYLE') continue;
                        if (!isScrollable(child)) continue;
                        if (child.scrollHeight <= child.clientHeight + 10 || child.clientHeight < 200) continue;
                        if (!spaContainer || child.scrollHeight > spaContainer.scrollHeight) spaContainer = child;
                    }
                } catch(e) {}
            }

            // 3b. 通用遍历：找 scrollHeight 最高的可滚动容器
            let generalContainer = null;
            let generalH = 0;
            for (const el of document.querySelectorAll('*')) {
                if (el === body || el === html || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                if (el.scrollHeight <= el.clientHeight + 10) continue;
                if (el.clientHeight < 200) continue;
                if (!isScrollable(el)) continue;
                if (el.scrollHeight > generalH) {
                    generalContainer = el;
                    generalH = el.scrollHeight;
                }
            }

            // 3c. 选择最终容器：SPA 容器优先（通常更准确）
            const bestContainer = spaContainer || generalContainer;
            const containerSnap = bestContainer ? getSnap(bestContainer) : 'none';
            const hasContainerSnap = containerSnap !== 'none' && containerSnap !== '';

            // ========== 4. 检测是否使用 transform 模拟滚动 (fullpage.js 等) ==========
            let usesTransformScroll = false;
            if (!windowScrollable && !bestContainer) {
                // 没有原生滚动，检查是否有 transform 驱动的滚动
                const sections = document.querySelectorAll('section, [class*="section"], [class*="slide"], [class*="page"]');
                if (sections.length >= 2) {
                    for (const sec of sections) {
                        const st = window.getComputedStyle(sec);
                        if (st.transform !== 'none' || st.willChange === 'transform') {
                            usesTransformScroll = true;
                            break;
                        }
                    }
                }
            }

            function describeEl(el) {
                if (!el) return null;
                let desc = el.tagName.toLowerCase();
                if (el.id) desc += '#' + el.id;
                if (el.className && typeof el.className === 'string') {
                    desc += '.' + el.className.trim().split(/\\s+/).slice(0, 3).join('.');
                }
                return desc.substring(0, 100);
            }

            return {
                bodyScrollHeight: bodyH,
                htmlScrollHeight: htmlH,
                windowHeight: windowH,
                windowScrollable: windowScrollable,
                hasContainer: !!bestContainer,
                containerDesc: describeEl(bestContainer),
                containerScrollHeight: bestContainer ? bestContainer.scrollHeight : 0,
                containerClientHeight: bestContainer ? bestContainer.clientHeight : 0,
                isSpaContainer: !!spaContainer,
                hasWindowSnap: hasWindowSnap,
                hasContainerSnap: hasContainerSnap,
                fixedTopH: fixedTopH,
                fixedBottomH: fixedBottomH,
                usesTransformScroll: usesTransformScroll,
            };
        }""")

        log(f"页面信息: body.scrollHeight={scroll_info['bodyScrollHeight']}px, "
            f"html.scrollHeight={scroll_info['htmlScrollHeight']}px, "
            f"window.innerHeight={scroll_info['windowHeight']}px")
        if scroll_info['fixedTopH'] or scroll_info['fixedBottomH']:
            log(f"  固定元素: 顶部={scroll_info['fixedTopH']}px, 底部={scroll_info['fixedBottomH']}px")
        if scroll_info['hasWindowSnap'] or scroll_info['hasContainerSnap']:
            log(f"  scroll-snap: window={scroll_info['hasWindowSnap']}, container={scroll_info['hasContainerSnap']}")
        if scroll_info['usesTransformScroll']:
            log(f"  检测到 transform 模拟滚动 (fullpage.js 类型)")

        # ========== 确定滚动模式 ==========
        use_container = False
        scroll_height = max(scroll_info['bodyScrollHeight'], scroll_info['htmlScrollHeight'])

        if scroll_info['hasContainer'] and scroll_info['containerScrollHeight'] > scroll_height:
            use_container = True
            scroll_height = scroll_info['containerScrollHeight']
            spa_tag = " (SPA框架容器)" if scroll_info['isSpaContainer'] else ""
            log(f"检测到内部可滚动容器{spa_tag}: {scroll_info['containerDesc']}, "
                f"scrollHeight={scroll_info['containerScrollHeight']}px, "
                f"clientHeight={scroll_info['containerClientHeight']}px")
        elif not scroll_info['windowScrollable'] and scroll_info['hasContainer']:
            use_container = True
            scroll_height = scroll_info['containerScrollHeight']
            spa_tag = " (SPA框架容器)" if scroll_info['isSpaContainer'] else ""
            log(f"window 不可滚动，使用内部容器{spa_tag}: {scroll_info['containerDesc']}, "
                f"scrollHeight={scroll_info['containerScrollHeight']}px")
        else:
            log(f"使用 window 滚动, scrollHeight={scroll_height}px")

        # ========== 处理固定头/底栏：调整有效视口高度 ==========
        fixed_top_css = scroll_info['fixedTopH']
        fixed_bottom_css = scroll_info['fixedBottomH']
        fixed_offset = fixed_top_css + fixed_bottom_css
        if fixed_offset > 0 and fixed_offset < vh * 0.5:
            effective_vh = vh - fixed_offset
            overlap = int(effective_vh * overlap_ratio)
            step = max(effective_vh - overlap, 1)
            log(f"考虑固定元素后: 有效视口={effective_vh}px, 滚动步长={step}px, 重叠={overlap}px")

        # ========== 锁定滚动容器（必须在 snap/smooth 处理之前，因为后者需引用容器） ==========
        if use_container:
            await _safe_evaluate(page, """() => {
                function isScrollable(el) {
                    const st = window.getComputedStyle(el);
                    const ovY = st.overflowY;
                    const ovAll = st.overflow;
                    return ['auto', 'scroll', 'overlay'].some(v => ovY === v || ovAll === v);
                }
                const body = document.body;
                const html = document.documentElement;
                // 优先从 SPA 根容器查找
                const spaRoots = ['#__next', '#app', '#root', '#__nuxt', '.app-wrapper'];
                let best = null; let bestH = 0;
                for (const sel of spaRoots) {
                    try {
                        const root = document.querySelector(sel);
                        if (!root) continue;
                        const candidates = [root, ...root.children];
                        for (const el of candidates) {
                            if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                            if (!isScrollable(el)) continue;
                            if (el.scrollHeight <= el.clientHeight + 10 || el.clientHeight < 200) continue;
                            if (el.scrollHeight > bestH) { best = el; bestH = el.scrollHeight; }
                        }
                    } catch(e) {}
                }
                // 没找到 SPA 容器则遍历全部
                if (!best) {
                    for (const el of document.querySelectorAll('*')) {
                        if (el === body || el === html || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                        if (el.scrollHeight <= el.clientHeight + 10 || el.clientHeight < 200) continue;
                        if (!isScrollable(el)) continue;
                        if (el.scrollHeight > bestH) { best = el; bestH = el.scrollHeight; }
                    }
                }
                if (best) window.__udiff_scroll_container = best;
            }""")
            log(f"已锁定滚动容器到 window.__udiff_scroll_container")

        # ========== 处理 scroll-snap：临时移除以实现连续滚动 ==========
        has_snap = scroll_info['hasWindowSnap'] or scroll_info['hasContainerSnap']
        if has_snap:
            await _safe_evaluate(page, """() => {
                const html = document.documentElement;
                const body = document.body;
                window.__udiff_snap_backup = [];
                for (const el of [html, body]) {
                    if (!el) continue;
                    const orig = el.style.scrollSnapType;
                    if (orig || window.getComputedStyle(el).scrollSnapType !== 'none') {
                        window.__udiff_snap_backup.push({ el, orig });
                        el.style.scrollSnapType = 'none';
                    }
                }
                const container = window.__udiff_scroll_container;
                if (container) {
                    const orig = container.style.scrollSnapType;
                    if (orig || window.getComputedStyle(container).scrollSnapType !== 'none') {
                        window.__udiff_snap_backup.push({ el: container, orig });
                        container.style.scrollSnapType = 'none';
                    }
                }
                // 移除 snap 容器直接子元素的 snap-align（snap-align 只在直接子元素上生效）
                const snapParents = [html, body];
                if (container) snapParents.push(container);
                for (const parent of snapParents) {
                    if (!parent) continue;
                    for (const child of parent.children) {
                        const st = window.getComputedStyle(child);
                        if (st.scrollSnapAlign && st.scrollSnapAlign !== 'none') {
                            window.__udiff_snap_backup.push({ el: child, orig: child.style.scrollSnapAlign, prop: 'scrollSnapAlign' });
                            child.style.scrollSnapAlign = 'none';
                        }
                    }
                }
            }""")
            log(f"已临时移除 scroll-snap 样式以实现连续滚动")

        # ========== 处理 smooth scroll：临时改为 auto ==========
        await _safe_evaluate(page, """() => {
            const html = document.documentElement;
            const body = document.body;
            window.__udiff_smooth_backup = [];
            for (const el of [html, body]) {
                if (!el) continue;
                const st = window.getComputedStyle(el);
                if (st.scrollBehavior === 'smooth') {
                    window.__udiff_smooth_backup.push({ el, orig: el.style.scrollBehavior });
                    el.style.scrollBehavior = 'auto';
                }
            }
            const container = window.__udiff_scroll_container;
            if (container) {
                const st = window.getComputedStyle(container);
                if (st.scrollBehavior === 'smooth') {
                    window.__udiff_smooth_backup.push({ el: container, orig: container.style.scrollBehavior });
                    container.style.scrollBehavior = 'auto';
                }
            }
        }""")

        # ========== 构建滚动函数 ==========
        # behavior:'instant' + 直接赋值 scrollTop 双保险
        container_scroll_js = """(y) => {
            const el = window.__udiff_scroll_container;
            if (!el) return null;
            try { el.scrollTo({ top: y, behavior: 'instant' }); } catch(e) { el.scrollTop = y; }
            return { scrollTop: el.scrollTop, scrollHeight: el.scrollHeight };
        }"""

        window_scroll_js = """(y) => {
            try { window.scrollTo({ top: y, behavior: 'instant' }); } catch(e) { window.scrollTo(0, y); }
            return {
                scrollTop: window.pageYOffset || (document.documentElement ? document.documentElement.scrollTop : 0) || (document.body ? document.body.scrollTop : 0),
                scrollHeight: Math.max((document.body ? document.body.scrollHeight : 0), (document.documentElement ? document.documentElement.scrollHeight : 0))
            };
        }"""

        scroll_js = container_scroll_js if use_container else window_scroll_js

        segments: List[Tuple[int, bytes]] = []
        per_segment_image_regions: List[List[dict]] = []  # image regions per segment
        max_segments = 50
        y = 0
        tried_fallback = False

        # 页面高度持续增长检测：连续 N 次增长则冻结高度，防止永远到不了底部
        height_grow_count = 0
        max_height_grows = 3
        height_frozen = False

        # 滚动停滞检测：连续 N 次 actual_y 不变则说明滚动失效
        last_actual_y = -1
        stall_count = 0
        max_stalls = 3

        # Warmup scroll to trigger lazy-loaded content before capture
        try:
            warmup_info = await _safe_evaluate(page, """() => ({
                vh: window.innerHeight,
                sh: Math.max(document.body?.scrollHeight||0, document.documentElement?.scrollHeight||0)
            })""")
            if warmup_info and warmup_info['sh'] > warmup_info['vh'] * 1.5:
                log(f"  Warmup scroll: height={warmup_info['sh']}px, vh={warmup_info['vh']}px")
                warmup_step = max(warmup_info['vh'] - 50, 200)
                warmup_y = 0
                while warmup_y < warmup_info['sh']:
                    warmup_y = min(warmup_y + warmup_step, warmup_info['sh'])
                    await _safe_evaluate(page, scroll_js, warmup_y)
                    await asyncio.sleep(0.2)
                await _safe_evaluate(page, scroll_js, 0)
                await asyncio.sleep(0.5)
                await _stabilize_page_for_screenshot(page)
                await _wait_for_post_warmup_ready(page, label="分段-懒加载就绪")
                log(f"  Warmup complete, re-stabilized")
        except Exception as warmup_err:
            log(f"  Warmup skipped: {str(warmup_err)[:80]}")

        # 3 分钟超时保护（从 warmup 完成后开始计时，不含 warmup 开销）
        scroll_start_time = time.time()
        scroll_timeout = 180  # 秒

        for seg_idx in range(max_segments):
            # 超时检查
            elapsed = time.time() - scroll_start_time
            if elapsed >= scroll_timeout:
                log(f"  ⚠ 滚动截图已超过 {scroll_timeout}s 超时限制，返回已采集的 {len(segments)} 段")
                break
            result = await _safe_evaluate(page, scroll_js, y)

            # 容器模式下返回 null，回退到 window
            if result is None and use_container:
                log(f"  ⚠ 容器滚动返回 null，回退到 window 滚动")
                use_container = False
                scroll_js = window_scroll_js
                result = await _safe_evaluate(page, scroll_js, y)

            actual_y = result['scrollTop'] if result else y
            current_scroll_height = result['scrollHeight'] if result else scroll_height

            # 关键：如果请求滚动到 y>0 但实际还在 0，说明当前模式不对
            if seg_idx == 0 and y == 0:
                pass  # 第一段总是从 0 开始，正常
            elif actual_y == 0 and y > 0 and not tried_fallback:
                tried_fallback = True
                if not use_container:
                    log(f"  ⚠ window.scrollTo({y}) 无效 (scrollTop 仍为 0)，切换到容器模式")
                    # 锁定容器后再切换
                    await _safe_evaluate(page, """() => {
                        function isScrollable(el) {
                            const st = window.getComputedStyle(el);
                            const ovY = st.overflowY; const ovAll = st.overflow;
                            return ['auto', 'scroll', 'overlay'].some(v => ovY === v || ovAll === v);
                        }
                        const body = document.body; const html = document.documentElement;
                        let best = null; let bestH = 0;
                        const spaRoots = ['#__next', '#app', '#root', '#__nuxt', '.app-wrapper'];
                        for (const sel of spaRoots) {
                            try {
                                const root = document.querySelector(sel);
                                if (!root) continue;
                                for (const el of [root, ...root.children]) {
                                    if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                                    if (!isScrollable(el)) continue;
                                    if (el.scrollHeight <= el.clientHeight + 10 || el.clientHeight < 200) continue;
                                    if (el.scrollHeight > bestH) { best = el; bestH = el.scrollHeight; }
                                }
                            } catch(e) {}
                        }
                        if (!best) {
                            for (const el of document.querySelectorAll('*')) {
                                if (el === body || el === html || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                                if (el.scrollHeight <= el.clientHeight + 10 || el.clientHeight < 200) continue;
                                if (!isScrollable(el)) continue;
                                if (el.scrollHeight > bestH) { best = el; bestH = el.scrollHeight; }
                            }
                        }
                        if (best) { window.__udiff_scroll_container = best; }
                    }""")
                    use_container = True
                    scroll_js = container_scroll_js
                else:
                    log(f"  ⚠ 容器 scrollTo({y}) 无效，切换到 window 模式")
                    use_container = False
                    scroll_js = window_scroll_js
                result = await _safe_evaluate(page, scroll_js, y)
                if result:
                    actual_y = result['scrollTop']
                    current_scroll_height = result['scrollHeight']
                    if actual_y > 0:
                        # 切换模式后用新模式的 scrollHeight，而非取 max
                        # 避免旧模式的错误大值导致终止条件永远不满足
                        scroll_height = current_scroll_height
                        log(f"  ✓ 回退成功，scrollTop={actual_y}px, scrollHeight={current_scroll_height}px")

            # Wait for viewport images to load (max 3s, poll every 0.5s)
            for _seg_img_i in range(6):
                try:
                    img_ready = await _safe_evaluate(page, """() => {
                        const imgs = Array.from(document.querySelectorAll('img[src], img[srcset]'));
                        const visible = imgs.filter(img => {
                            const rect = img.getBoundingClientRect();
                            return rect.top < window.innerHeight && rect.bottom > 0 && rect.width > 0;
                        });
                        if (visible.length === 0) return true;
                        return visible.every(img => img.complete && img.naturalWidth > 0);
                    }""")
                    if img_ready:
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.5)

            # Re-stabilize: trigger AOS/lazy animations for newly visible elements, dismiss scroll-triggered popups
            try:
                await _safe_evaluate(page, """() => {
                    // Ensure stabilize stylesheet still exists
                    if (!document.getElementById('__udiff_stabilize')) {
                        const style = document.createElement('style');
                        style.id = '__udiff_stabilize';
                        style.textContent = '*, *::before, *::after { animation-duration: 0s !important; animation-delay: 0s !important; transition-duration: 0s !important; transition-delay: 0s !important; } #onetrust-banner-sdk, #onetrust-consent-sdk, .onetrust-pc-dark-filter, #onetrust-pc-sdk, [class*="cookie-consent"], [class*="cookie-banner"], [class*="cookieConsent"], [class*="CookieBanner"], [id*="cookie-consent"], [id*="cookie-banner"], .cc-banner, .cc-window, [class*="consent-banner"], [class*="privacy-banner"] { display: none !important; visibility: hidden !important; } html.ot-overflow-hidden, body.ot-overflow-hidden, html.cookie-consent-active, body.cookie-consent-active { overflow: auto !important; }';
                        document.head.appendChild(style);
                    }
                    // Trigger AOS/reveal animations for newly scrolled-in elements
                    document.querySelectorAll('[class*="animate-"], [data-aos], [class*="reveal"], [class*="fade-in"]').forEach(el => {
                        el.style.opacity = '1';
                        el.style.transform = 'none';
                        el.style.visibility = 'visible';
                    });
                    // Dismiss any scroll-triggered popups/overlays
                    const modalSelectors = [
                        '.ant-modal-wrap', '.el-dialog__wrapper', '.el-overlay',
                        '.MuiDialog-root', '.modal.show',
                        '[class*="modal-overlay"]', '[class*="dialog-overlay"]',
                        '[class*="subscribe-popup"]', '[class*="newsletter-popup"]',
                    ];
                    for (const sel of modalSelectors) {
                        document.querySelectorAll(sel).forEach(el => {
                            if (el.offsetParent !== null) {
                                el.style.display = 'none';
                            }
                        });
                    }
                }""")
            except Exception:
                pass

            # Collect image regions at current scroll position (viewport-relative coords)
            seg_regions = await _collect_image_regions(page, ignore_images, ignore_image_selectors,
                                                      scale=viewport.device_scale_factor)
            per_segment_image_regions.append(seg_regions)

            try:
                shot = await page.screenshot(full_page=False, type="jpeg", quality=95, timeout=15000)
            except Exception as ss_err:
                log(f"  段{seg_idx}: 截图超时/失败: {str(ss_err)[:60]}, 重试...")
                await _wait_fonts_or_skip(page, timeout_ms=2000)
                shot = await page.screenshot(full_page=False, type="jpeg", quality=95, timeout=10000)
            segments.append((actual_y, shot))

            img = Image.open(io.BytesIO(shot))
            log(f"  段{seg_idx}: 请求scrollTo={y}px, 实际scrollTop={actual_y}px, "
                f"截图尺寸={img.width}x{img.height}, scrollHeight={current_scroll_height}px")

            # 滚动停滞检测：actual_y 连续不变说明滚动完全失效
            if seg_idx > 0 and actual_y == last_actual_y:
                stall_count += 1
                log(f"  ⚠ 滚动停滞 (actual_y={actual_y}px 未变化, 连续 {stall_count}/{max_stalls})")
                if stall_count >= max_stalls:
                    log(f"  ⚠ 滚动连续 {max_stalls} 次未前进，判定为滚动失效，停止采集 (共 {len(segments)} 段)")
                    break
            else:
                stall_count = 0
            last_actual_y = actual_y

            if current_scroll_height > scroll_height:
                if height_frozen:
                    log(f"  页面高度继续增长到 {current_scroll_height}px，但已冻结，忽略")
                else:
                    height_grow_count += 1
                    scroll_height = current_scroll_height
                    log(f"  页面高度增长到 {scroll_height}px (懒加载, 连续增长 {height_grow_count}/{max_height_grows})")
                    if height_grow_count >= max_height_grows:
                        height_frozen = True
                        log(f"  ⚠ 页面高度连续增长 {max_height_grows} 次，冻结 scroll_height={scroll_height}px 防止无法到底")
            else:
                # 高度未增长，重置连续计数（区分零星懒加载 vs 真正的无限滚动）
                height_grow_count = 0

            next_y = actual_y + step

            # 判断到底：下一次滚动位置 + 视口高度 >= 页面总高度
            if next_y + vh >= scroll_height:
                final_y = max(0, scroll_height - vh)
                if final_y > actual_y + 10:
                    result = await _safe_evaluate(page, scroll_js, final_y)
                    actual_final = result['scrollTop'] if result else final_y
                    # Wait for viewport images to load in final segment
                    for _final_img_i in range(6):
                        try:
                            img_ready = await _safe_evaluate(page, """() => {
                                const imgs = Array.from(document.querySelectorAll('img[src], img[srcset]'));
                                const visible = imgs.filter(img => {
                                    const rect = img.getBoundingClientRect();
                                    return rect.top < window.innerHeight && rect.bottom > 0 && rect.width > 0;
                                });
                                if (visible.length === 0) return true;
                                return visible.every(img => img.complete && img.naturalWidth > 0);
                            }""")
                            if img_ready:
                                break
                        except Exception:
                            pass
                        await asyncio.sleep(0.5)
                    # Re-stabilize final segment (AOS/reveal animations + scroll-triggered popups)
                    try:
                        await _safe_evaluate(page, """() => {
                            if (!document.getElementById('__udiff_stabilize')) {
                                const style = document.createElement('style');
                                style.id = '__udiff_stabilize';
                                style.textContent = '*, *::before, *::after { animation-duration: 0s !important; animation-delay: 0s !important; transition-duration: 0s !important; transition-delay: 0s !important; } #onetrust-banner-sdk, #onetrust-consent-sdk, .onetrust-pc-dark-filter, #onetrust-pc-sdk, [class*="cookie-consent"], [class*="cookie-banner"], [class*="cookieConsent"], [class*="CookieBanner"], [id*="cookie-consent"], [id*="cookie-banner"], .cc-banner, .cc-window, [class*="consent-banner"], [class*="privacy-banner"] { display: none !important; visibility: hidden !important; } html.ot-overflow-hidden, body.ot-overflow-hidden, html.cookie-consent-active, body.cookie-consent-active { overflow: auto !important; }';
                                document.head.appendChild(style);
                            }
                            document.querySelectorAll('[class*="animate-"], [data-aos], [class*="reveal"], [class*="fade-in"]').forEach(el => {
                                el.style.opacity = '1';
                                el.style.transform = 'none';
                                el.style.visibility = 'visible';
                            });
                            const modalSelectors = [
                                '.ant-modal-wrap', '.el-dialog__wrapper', '.el-overlay',
                                '.MuiDialog-root', '.modal.show',
                                '[class*="modal-overlay"]', '[class*="dialog-overlay"]',
                                '[class*="subscribe-popup"]', '[class*="newsletter-popup"]',
                            ];
                            for (const sel of modalSelectors) {
                                document.querySelectorAll(sel).forEach(el => {
                                    if (el.offsetParent !== null) {
                                        el.style.display = 'none';
                                    }
                                });
                            }
                        }""")
                    except Exception:
                        pass
                    # Collect image regions for final segment
                    final_seg_regions = await _collect_image_regions(page, ignore_images, ignore_image_selectors,
                                                                  scale=viewport.device_scale_factor)
                    per_segment_image_regions.append(final_seg_regions)
                    try:
                        shot = await page.screenshot(full_page=False, type="jpeg", quality=95, timeout=15000)
                    except Exception:
                        await _wait_fonts_or_skip(page, timeout_ms=2000)
                        shot = await page.screenshot(full_page=False, type="jpeg", quality=95, timeout=10000)
                    segments.append((actual_final, shot))
                    log(f"  段{seg_idx+1}(末尾): scrollTo={final_y}px, 实际={actual_final}px")
                log(f"已到达页面底部, 共 {len(segments)} 段")
                break

            y = next_y

        if len(segments) >= max_segments:
            log(f"达到最大分段数 {max_segments}, 停止滚动")

        # Convert fixed heights to physical pixels for stitching
        fixed_top_physical = int(fixed_top_css * viewport.device_scale_factor) if fixed_offset > 0 and fixed_offset < vh * 0.5 else 0
        fixed_bottom_physical = int(fixed_bottom_css * viewport.device_scale_factor) if fixed_offset > 0 and fixed_offset < vh * 0.5 else 0

        return segments, _scroll_action_shots, per_segment_image_regions, fixed_top_physical, fixed_bottom_physical
    finally:
        # 恢复被临时修改的 CSS 样式 (scroll-snap, scroll-behavior)
        try:
            await _safe_evaluate(page, """() => {
                // 恢复 scroll-snap
                if (window.__udiff_snap_backup) {
                    for (const item of window.__udiff_snap_backup) {
                        const prop = item.prop || 'scrollSnapType';
                        item.el.style[prop] = item.orig || '';
                    }
                    delete window.__udiff_snap_backup;
                }
                // 恢复 scroll-behavior
                if (window.__udiff_smooth_backup) {
                    for (const item of window.__udiff_smooth_backup) {
                        item.el.style.scrollBehavior = item.orig || '';
                    }
                    delete window.__udiff_smooth_backup;
                }
                delete window.__udiff_scroll_container;
            }""")
        except Exception:
            pass
        if browser_or_ctx:
            await browser_or_ctx.close()
        if p:
            await p.stop()
        _cleanup_temp_profile(_tmp_profile)



def image_to_base64(img_bytes: bytes, compress: bool = False) -> str:
    """将图片字节转为 base64 字符串"""
    return base64.b64encode(img_bytes).decode("utf-8")


def _png_to_jpeg(png_bytes: bytes, quality: int = 95) -> bytes:
    """Convert PNG bytes to JPEG bytes for efficient storage."""
    from PIL import Image
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def base64_to_image(b64_str: str) -> bytes:
    """将 base64 字符串转为图片字节"""
    return base64.b64decode(b64_str)


def flatten_segment_regions(segments_with_y: List[Tuple[int, bytes]],
                            per_segment_regions: List[List[dict]],
                            scale: float = 1.0,
                            fixed_top_px: int = 0) -> List[dict]:
    """Translate per-segment viewport-relative image regions to absolute coordinates
    matching the stitched full-page image.
    scroll_y values are CSS pixels; region coords are physical pixels (scaled).
    We multiply scroll_y by scale to unify coordinate systems.
    Note: fixed_top_px cropping in _stitch_segments shifts paste position by +crop_top,
    which exactly cancels the -crop_top region offset, so regions map correctly
    with just scroll_y_physical offset (no additional adjustment needed)."""
    result = []
    for i, regions in enumerate(per_segment_regions):
        if i >= len(segments_with_y):
            break
        scroll_y_css = segments_with_y[i][0]
        scroll_y_physical = int(scroll_y_css * scale)
        for r in regions:
            result.append({
                **r,
                "y": r["y"] + scroll_y_physical,
            })
    return result


def _stitch_segments(segments_with_y: List[Tuple[int, bytes]], viewport_width: int,
                     scale: float = 1.0,
                     fixed_top_px: int = 0, fixed_bottom_px: int = 0) -> bytes:
    """
    将带有 Y 偏移量的视口截图拼接为一张完整长图。
    利用每段的实际滚动位置定位，重叠部分自然由后面的截图覆盖，保证画面连续。
    scroll_y values are CSS pixels; images are physical pixels. Scale y-offsets accordingly.
    fixed_top_px/fixed_bottom_px: physical pixel heights of fixed headers/footers to crop
    from non-first/non-last segments to prevent repeated fixed elements in stitched image.
    """
    if not segments_with_y:
        return _make_blank_image(viewport_width, 100)

    images = [(int(y * scale), Image.open(io.BytesIO(data))) for y, data in segments_with_y]
    num_segments = len(images)

    # Crop fixed elements from segments to prevent repetition
    cropped_images = []
    for idx, (y, img) in enumerate(images):
        crop_top = 0
        crop_bottom = img.height
        if idx > 0 and fixed_top_px > 0:
            crop_top = fixed_top_px
        if idx < num_segments - 1 and fixed_bottom_px > 0:
            crop_bottom = img.height - fixed_bottom_px
        if crop_top < crop_bottom and (crop_top > 0 or crop_bottom < img.height):
            img = img.crop((0, crop_top, img.width, crop_bottom))
        cropped_images.append((y + crop_top, img))

    last_y, last_img = cropped_images[-1]
    total_h = last_y + last_img.height
    max_w = max((img.width for _, img in cropped_images), default=viewport_width)

    stitched = Image.new("RGBA", (max_w, total_h), (255, 255, 255, 255))
    for y, img in cropped_images:
        stitched.paste(img.convert("RGBA"), (0, y))

    buf = io.BytesIO()
    stitched.save(buf, format="PNG")
    return buf.getvalue()


def _make_blank_image(width: int, height: int) -> bytes:
    """生成白色占位图"""
    img = Image.new("RGBA", (width, height), (255, 255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def run_comparison(request: CompareRequest, user_id: str = None) -> CompareResult:
    """
    执行完整的对比流程。
    当 scroll_before_capture=True 时，逐段截图并分段对比。
    """
    viewport = request.viewport or ViewportConfig()
    scroll = request.scroll_before_capture
    task_id = str(int(time.time()))
    logs: List[str] = []

    def log(msg):
        logs.append(msg)
        print(msg)

    log(f"[对比开始] 模式={'分段下滑' if scroll else '普通'}, 视口={viewport.width}x{viewport.height}")
    log(f"  页面A: {request.page_a.url}")
    log(f"  页面B: {request.page_b.url}")

    wait_ms = request.wait_after_load or 5000
    req_ignore_images = request.ignore_images
    req_ignore_image_selectors = request.ignore_image_selectors or None

    if not scroll:
        log(f"[普通模式] 各截一张完整页面截图 (等待={wait_ms}ms)")
        result_a, result_b = await asyncio.gather(
            capture_screenshot(request.page_a, viewport, request.full_page, wait_after_load=wait_ms,
                               user_id=user_id, allow_scroll_find=request.scroll_before_capture,
                               ignore_images=req_ignore_images, ignore_image_selectors=req_ignore_image_selectors),
            capture_screenshot(request.page_b, viewport, request.full_page, wait_after_load=wait_ms,
                               user_id=user_id, allow_scroll_find=request.scroll_before_capture,
                               ignore_images=req_ignore_images, ignore_image_selectors=req_ignore_image_selectors),
        )
        screenshot_a, shots_a, img_regions_a = result_a
        screenshot_b, shots_b, img_regions_b = result_b

        all_action_shots = []
        for s in shots_a:
            all_action_shots.append({**s, "page": "A"})
        for s in shots_b:
            all_action_shots.append({**s, "page": "B"})

        # Scale user ignore_regions from CSS pixels to physical pixels
        normal_scale = viewport.device_scale_factor
        ignore_regions_data = []
        if request.ignore_regions:
            for r in request.ignore_regions:
                rd = r.model_dump()
                ignore_regions_data.append({
                    "x": int(rd["x"] * normal_scale),
                    "y": int(rd["y"] * normal_scale),
                    "width": int(rd["width"] * normal_scale),
                    "height": int(rd["height"] * normal_scale),
                    "label": rd.get("label", "user"),
                })
        # Merge auto-detected image regions (already in physical pixels)
        ignore_regions_data = ignore_regions_data + img_regions_a + img_regions_b
        ignore_regions_data = ignore_regions_data if ignore_regions_data else None

        diff_bytes, similarity, diff_pixels, total_pixels = compare_images(
            screenshot_a, screenshot_b, ignore_regions=ignore_regions_data
        )

        log(f"[普通模式] 截图完成, 相似度={similarity}%, 差异像素={diff_pixels}")

        # Screenshots are already JPEG, use directly for storage
        screenshot_a_b64 = image_to_base64(screenshot_a)
        screenshot_b_b64 = image_to_base64(screenshot_b)
        diff_b64 = image_to_base64(diff_bytes)

        # 使用 gather 并行上传三个图片
        screenshot_a_url, screenshot_b_url, diff_url = await asyncio.gather(
            asyncio.to_thread(oss_store.upload_screenshot, screenshot_a_b64),
            asyncio.to_thread(oss_store.upload_screenshot, screenshot_b_b64),
            asyncio.to_thread(oss_store.upload_screenshot, diff_b64),
        )

        # 可选：保留本地备份（如果需要）
        # for name, data in [("a", screenshot_a), ("b", screenshot_b), ("diff", diff_bytes)]:
        #     fpath = os.path.join(SCREENSHOTS_DIR, f"{task_id}_{name}.png")
        #     with open(fpath, "wb") as f:
        #         f.write(data)

        return CompareResult(
            task_id=task_id,
            task_name=request.task_name,
            screenshot_a=screenshot_a_b64,
            screenshot_b=screenshot_b_b64,
            diff_image=diff_b64,
            screenshot_a_url=screenshot_a_url,
            screenshot_b_url=screenshot_b_url,
            diff_image_url=diff_url,
            similarity=similarity,
            diff_pixel_count=diff_pixels,
            total_pixel_count=total_pixels,
            page_a_url=request.page_a.url,
            page_b_url=request.page_b.url,
            logs=logs,
            metadata={
                "viewport": viewport.model_dump(),
                "full_page": request.full_page,
                "threshold": request.threshold,
                "scroll_segments": 0,
                "action_screenshots": all_action_shots,
            }
        )

    # ===== 分段下滑对比模式 =====
    log(f"[分段模式] 开始对页面 A 进行滚动截图... (等待={wait_ms}ms)")
    segs_a, scroll_shots_a, seg_img_regions_a, fixed_top_a, fixed_bottom_a = await capture_scroll_segments(
        request.page_a, viewport, logs=logs, label="页面A", wait_after_load=wait_ms, user_id=user_id,
        ignore_images=req_ignore_images, ignore_image_selectors=req_ignore_image_selectors)
    log(f"[分段模式] 页面 A 截图完成, 共 {len(segs_a)} 段")

    log(f"[分段模式] 开始对页面 B 进行滚动截图... (等待={wait_ms}ms)")
    segs_b, scroll_shots_b, seg_img_regions_b, fixed_top_b, fixed_bottom_b = await capture_scroll_segments(
        request.page_b, viewport, logs=logs, label="页面B", wait_after_load=wait_ms, user_id=user_id,
        ignore_images=req_ignore_images, ignore_image_selectors=req_ignore_image_selectors)
    log(f"[分段模式] 页面 B 截图完成, 共 {len(segs_b)} 段")

    # Use max fixed heights for diff stitching, but each page uses its own for content stitching
    fixed_top_diff = max(fixed_top_a, fixed_top_b)
    fixed_bottom_diff = max(fixed_bottom_a, fixed_bottom_b)

    scroll_all_action_shots = []
    for s in scroll_shots_a:
        scroll_all_action_shots.append({**s, "page": "A"})
    for s in scroll_shots_b:
        scroll_all_action_shots.append({**s, "page": "B"})

    # 保留原始分段用于拼接总览图（不含补齐的空白段）
    orig_segs_a = list(segs_a)
    orig_segs_b = list(segs_b)

    max_len = max(len(segs_a), len(segs_b))
    blank = _make_blank_image(int(viewport.width * viewport.device_scale_factor),
                              int(viewport.height * viewport.device_scale_factor))

    # 补齐长度不同的情况：用较长方的 y 位置对齐
    for i in range(len(segs_a), max_len):
        y = segs_b[i][0] if i < len(segs_b) else (segs_a[-1][0] + viewport.height)
        segs_a.append((y, blank))
    for i in range(len(segs_b), max_len):
        y = segs_a[i][0] if i < len(segs_a) else (segs_b[-1][0] + viewport.height)
        segs_b.append((y, blank))

    log(f"[分段模式] 开始逐段对比, A={len(segs_a)}段, B={len(segs_b)}段, 对齐后={max_len}段")

    segments: List[SegmentCompare] = []
    all_diff_pixels = 0
    all_total_pixels = 0

    base_ignore_regions = [r.model_dump() for r in request.ignore_regions] if request.ignore_regions else []
    seg_scale = viewport.device_scale_factor

    for i in range(max_len):
        y_a, shot_a = segs_a[i]
        y_b, shot_b = segs_b[i]

        # Translate absolute ignore_regions to segment-relative coordinates (physical pixels)
        seg_scroll_y_physical = int(max(y_a, y_b) * seg_scale)
        viewport_h_physical = int(viewport.height * seg_scale)
        seg_ignore = []
        for r in base_ignore_regions:
            # User ignore_regions are in CSS pixels, convert to physical
            rx = int(r["x"] * seg_scale)
            ry = int(r["y"] * seg_scale) - seg_scroll_y_physical
            rw = int(r["width"] * seg_scale)
            rh = int(r["height"] * seg_scale)
            # Only include if region overlaps this segment's viewport
            if ry + rh > 0 and ry < viewport_h_physical:
                # Clip to segment bounds
                clipped_y = max(0, ry)
                clipped_h = min(rh + ry, viewport_h_physical) - clipped_y
                if clipped_h > 0:
                    seg_ignore.append({"x": rx, "y": clipped_y, "width": rw, "height": clipped_h,
                                       "label": r.get("label", "user")})

        if i < len(seg_img_regions_a):
            seg_ignore.extend(seg_img_regions_a[i])
        if i < len(seg_img_regions_b):
            seg_ignore.extend(seg_img_regions_b[i])

        diff_bytes, sim, d_px, t_px = compare_images(
            shot_a, shot_b, ignore_regions=seg_ignore if seg_ignore else None
        )

        segments.append(SegmentCompare(
            index=i,
            scroll_y=max(y_a, y_b),
            screenshot_a=image_to_base64(shot_a),
            screenshot_b=image_to_base64(shot_b),
            diff_image=image_to_base64(diff_bytes),
            similarity=sim,
            diff_pixel_count=d_px,
            total_pixel_count=t_px,
        ))

        all_diff_pixels += d_px
        all_total_pixels += t_px
        log(f"  段{i}: scrollY={max(y_a, y_b)}px, 相似度={sim}%, 差异像素={d_px}")

    if all_total_pixels > 0:
        weighted_sim_sum = sum(seg.similarity * seg.total_pixel_count for seg in segments)
        overall_similarity = round(weighted_sim_sum / all_total_pixels, 2)
    else:
        overall_similarity = 100.0

    log(f"[分段模式] 拼接总览长图...")
    scale = viewport.device_scale_factor
    stitched_a = _stitch_segments(orig_segs_a, viewport.width, scale=scale,
                                  fixed_top_px=fixed_top_a, fixed_bottom_px=fixed_bottom_a)
    stitched_b = _stitch_segments(orig_segs_b, viewport.width, scale=scale,
                                  fixed_top_px=fixed_top_b, fixed_bottom_px=fixed_bottom_b)
    # Stitch diff images from segments directly instead of re-running full comparison
    segment_diffs = [(seg.scroll_y, base64_to_image(seg.diff_image)) for seg in segments]
    overall_diff = _stitch_segments(segment_diffs, viewport.width, scale=scale,
                                   fixed_top_px=fixed_top_diff, fixed_bottom_px=fixed_bottom_diff)

    # Convert stitched PNG to JPEG for efficient storage and serving
    screenshot_a_b64 = image_to_base64(_png_to_jpeg(stitched_a))
    screenshot_b_b64 = image_to_base64(_png_to_jpeg(stitched_b))
    diff_b64 = image_to_base64(overall_diff)

    # 使用 gather 并行上传三个图片
    screenshot_a_url, screenshot_b_url, diff_url = await asyncio.gather(
        asyncio.to_thread(oss_store.upload_screenshot, screenshot_a_b64),
        asyncio.to_thread(oss_store.upload_screenshot, screenshot_b_b64),
        asyncio.to_thread(oss_store.upload_screenshot, diff_b64),
    )

    log(f"[对比完成] 总相似度={overall_similarity}%, 总段数={len(segments)}")

    return CompareResult(
        task_id=task_id,
        task_name=request.task_name,
        screenshot_a=screenshot_a_b64,
        screenshot_b=screenshot_b_b64,
        diff_image=diff_b64,
        screenshot_a_url=screenshot_a_url,
        screenshot_b_url=screenshot_b_url,
        diff_image_url=diff_url,
        similarity=overall_similarity,
        diff_pixel_count=all_diff_pixels,
        total_pixel_count=all_total_pixels,
        page_a_url=request.page_a.url,
        page_b_url=request.page_b.url,
        segments=segments,
        logs=logs,
        metadata={
            "viewport": viewport.model_dump(),
            "full_page": request.full_page,
            "threshold": request.threshold,
            "scroll_segments": len(segments),
            "overlap_ratio": 0.2,
            "action_screenshots": scroll_all_action_shots,
        }
    )


async def auto_login(request: AutoLoginRequest, user_id: str = None) -> AutoLoginResult:
    """
    使用 Playwright 模拟登录流程，抓取登录后的 cookies、localStorage，
    自动创建 Token Profile。
    """
    logs: List[str] = []

    def log(msg):
        logs.append(msg)
        print(f"[AutoLogin] {msg}")

    log(f"开始自动登录: {request.login_url}")

    # 生成临时 token_id 用于 profile 目录名
    import hashlib
    temp_token_id = hashlib.md5(f"{request.login_url}:{request.name}:{time.time()}".encode()).hexdigest()[:8]
    profile_dir = _get_profile_dir(temp_token_id)
    os.makedirs(profile_dir, exist_ok=True)
    log(f"使用持久化浏览器 profile: {profile_dir}")

    p = await async_playwright().start()
    context = None
    token_profile = None

    try:
        chromium_path = _find_full_chromium()
        al_launch_kwargs = dict(
            headless=True,
            args=[
                '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage',
                '--disable-blink-features=AutomationControlled',
                '--disable-web-security',
                '--disable-features=IsolateOrigins,site-per-process',
            ],
            viewport={"width": request.viewport_width, "height": request.viewport_height},
            ignore_https_errors=True,
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        if chromium_path:
            al_launch_kwargs["executable_path"] = chromium_path
            log(f"使用完整 Chromium: {os.path.basename(chromium_path)}")
        context = await p.chromium.launch_persistent_context(profile_dir, **al_launch_kwargs)

        await context.add_init_script(STEALTH_JS)

        page = context.pages[0] if context.pages else await context.new_page()

        # 记录网络请求中的 auth headers
        captured_auth_headers: Dict[str, str] = {}

        def on_request(req):
            for key in ('Authorization', 'X-Token', 'X-Access-Token', 'X-Auth-Token'):
                val = req.headers.get(key.lower(), '')
                if val and key not in captured_auth_headers:
                    captured_auth_headers[key] = val

        page.on("request", on_request)

        # 1. 导航到登录页
        log(f"导航到登录页...")
        try:
            await page.goto(request.login_url, wait_until="domcontentloaded", timeout=15000)
        except Exception:
            await page.goto(request.login_url, wait_until="load", timeout=15000)
        await asyncio.sleep(0.15)
        log(f"登录页加载完成, URL={page.url}")

        # 2. 查找输入框
        username_sel = request.username_selector
        password_sel = request.password_selector
        submit_sel = request.submit_selector

        if not username_sel:
            for sel in [
                'input[type="email"]', 'input[type="text"][name*="user"]',
                'input[type="text"][name*="email"]', 'input[name="username"]',
                'input[name="account"]', 'input[type="text"][placeholder*="邮箱"]',
                'input[type="text"][placeholder*="账号"]', 'input[type="text"][placeholder*="用户"]',
                'input[type="text"][placeholder*="email"]', 'input[type="tel"]',
                'input[type="text"]',
            ]:
                if await page.query_selector(sel):
                    username_sel = sel
                    break
            log(f"自动检测用户名输入框: {username_sel or '未找到'}")

        if not password_sel:
            for sel in [
                'input[type="password"]', 'input[name="password"]',
                'input[placeholder*="密码"]', 'input[placeholder*="password"]',
            ]:
                if await page.query_selector(sel):
                    password_sel = sel
                    break
            log(f"自动检测密码输入框: {password_sel or '未找到'}")

        if not submit_sel:
            for sel in [
                'button[type="submit"]', 'input[type="submit"]',
                'button:has-text("登录")', 'button:has-text("Log in")',
                'button:has-text("Sign in")', 'button:has-text("登 录")',
                '.login-btn', '#login-btn', 'button.submit',
            ]:
                if await page.query_selector(sel):
                    submit_sel = sel
                    break
            log(f"自动检测提交按钮: {submit_sel or '未找到'}")

        if not username_sel or not password_sel:
            shot = await page.screenshot(type="png")
            return AutoLoginResult(
                success=False,
                message=f"未找到{'用户名' if not username_sel else '密码'}输入框，请手动指定选择器",
                screenshot=image_to_base64(shot),
                logs=logs,
            )

        # 2.5 执行用户指定的登录前操作（在填表单之前）
        if request.pre_login_actions:
            log(f"执行 {len(request.pre_login_actions)} 个登录前操作...")
            for i, action in enumerate(request.pre_login_actions):
                desc = action.description or action.selector
                a_st = action.selector_type.value if action.selector_type else "css"
                try:
                    loc = _resolve_locator(page, action.selector, a_st)
                    if await loc.count() == 0:
                        log(f"  操作{i+1} ⚠ 未找到元素: {action.selector} ({a_st})")
                        continue

                    if action.type == "check":
                        el = loc.first
                        is_checked = await el.is_checked() if await el.get_attribute("type") == "checkbox" else False
                        if not is_checked:
                            await el.click()
                            log(f"  操作{i+1} ✓ 勾选: {desc}")
                        else:
                            log(f"  操作{i+1} - 已勾选，跳过: {desc}")
                    elif action.type == "input" and action.value is not None:
                        await loc.first.fill(action.value)
                        log(f"  操作{i+1} ✓ 输入: {desc}")
                    else:
                        await loc.first.click()
                        log(f"  操作{i+1} ✓ 点击: {desc}")

                    await asyncio.sleep(0.08)
                except Exception as e:
                    log(f"  操作{i+1} ✗ 失败 ({desc}): {e}")

        # 3. 填写表单（使用逐字符键入以兼容 React 受控组件）
        u_st = request.username_selector_type.value if request.username_selector_type else "css"
        p_st = request.password_selector_type.value if request.password_selector_type else "css"
        s_st = request.submit_selector_type.value if request.submit_selector_type else "css"

        async def _keyboard_fill(selector, sel_type, value, label):
            """点击输入框 → 全选清空 → 逐字符键入"""
            log(f"填写{label}... (selector: {selector}, type: {sel_type})")
            await _resolve_click(page, selector, sel_type)
            await asyncio.sleep(0.03)
            await page.keyboard.press("Meta+a")
            await page.keyboard.press("Backspace")
            await page.keyboard.press("Control+a")
            await page.keyboard.press("Backspace")
            await page.keyboard.type(value, delay=5)

        await _keyboard_fill(username_sel, u_st, request.username, "用户名")
        await asyncio.sleep(0.05)

        await _keyboard_fill(password_sel, p_st, request.password, "密码")
        await asyncio.sleep(0.05)

        # 验证填入值是否正确
        try:
            u_val = await _resolve_locator(page, username_sel, u_st).input_value()
            p_val = await _resolve_locator(page, password_sel, p_st).input_value()
            log(f"填写验证: 用户名长度={len(u_val)}, 密码长度={len(p_val)}")
            if len(u_val) == 0 or len(p_val) == 0:
                log("⚠ 键盘输入似乎未生效，回退到 fill() 方法")
                await _resolve_fill(page, username_sel, u_st, request.username)
                await _resolve_fill(page, password_sel, p_st, request.password)
                await asyncio.sleep(0.08)
        except Exception as val_err:
            log(f"填写验证跳过: {str(val_err)[:60]}")

        # 3.5 填完表单后再勾选 checkbox（避免 React 重渲染取消勾选）
        async def _check_all_checkboxes():
            checked = 0
            native_cbs = await page.query_selector_all('input[type="checkbox"]')
            for cb in native_cbs:
                try:
                    if await cb.is_visible() and not await cb.is_checked():
                        label_text = await cb.evaluate("""el => {
                            return el.closest('label')?.textContent?.trim()
                                || el.parentElement?.textContent?.trim() || '';
                        }""")
                        await cb.click(force=True)
                        await asyncio.sleep(0.05)
                        if await cb.is_checked():
                            log(f"  ✓ 勾选 checkbox: {label_text[:60] or 'checkbox'}")
                            checked += 1
                        else:
                            parent = await cb.evaluate_handle("el => el.closest('label')")
                            if parent:
                                await parent.as_element().click()
                                await asyncio.sleep(0.05)
                except Exception as e:
                    log(f"  ⚠ checkbox 异常: {e}")

            role_cbs = await page.query_selector_all('[role="checkbox"]')
            for rc in role_cbs:
                try:
                    if await rc.is_visible():
                        aria = await rc.get_attribute('aria-checked')
                        if aria != 'true':
                            desc = await rc.text_content() or 'custom-checkbox'
                            await rc.click()
                            await asyncio.sleep(0.05)
                            log(f"  ✓ 点击 role=checkbox: {desc[:60]}")
                            checked += 1
                except Exception as e:
                    log(f"  ⚠ role-checkbox 异常: {e}")
            return checked

        log("勾选复选框（表单填写后）...")
        ck_count = await _check_all_checkboxes()
        if ck_count > 0:
            log(f"共勾选了 {ck_count} 个复选框")
        else:
            log("复选框已全部勾选或无复选框")
        await asyncio.sleep(0.05)

        # 3.6 提交前诊断：确认按钮状态和表单值
        try:
            pre_submit = await page.evaluate("""() => {
                const btn = document.querySelector('button[type="submit"]');
                const cbs = [...document.querySelectorAll('input[type="checkbox"]')];
                const roleCbs = [...document.querySelectorAll('[role="checkbox"]')];
                return {
                    btnDisabled: btn ? btn.disabled : null,
                    btnText: btn ? btn.textContent?.trim() : null,
                    checkboxes: cbs.map(c => ({checked: c.checked, label: c.closest('label')?.textContent?.trim()?.substring(0, 40) || ''})),
                    roleCheckboxes: roleCbs.map(r => ({checked: r.getAttribute('aria-checked'), text: r.textContent?.trim()?.substring(0, 40) || ''})),
                    errors: [...document.querySelectorAll('[class*="error"],[class*="Error"],.ant-form-item-explain,.el-form-item__error')].map(e => e.textContent?.trim()).filter(t => t && t.length > 2).slice(0, 3),
                };
            }""")
            log(f"提交前状态: 按钮disabled={pre_submit.get('btnDisabled')}, "
                f"按钮文字={pre_submit.get('btnText')}, "
                f"checkboxes={pre_submit.get('checkboxes')}, "
                f"roleCheckboxes={pre_submit.get('roleCheckboxes')}")
            if pre_submit.get('errors'):
                log(f"提交前错误: {pre_submit['errors']}")
        except Exception as diag_err:
            log(f"提交前诊断跳过: {str(diag_err)[:60]}")

        url_before = page.url

        # 在点击提交前设置网络监控，捕获登录 API 的请求和响应
        login_api_responses: List[dict] = []

        async def _on_login_response(response):
            url = response.url
            # 捕获所有 POST 请求和包含 login/auth/sign 的请求
            if response.request.method == "POST" or any(kw in url.lower() for kw in ['login', 'auth', 'sign', 'token', 'session']):
                entry = {"method": response.request.method, "url": url[:120], "status": response.status}
                try:
                    body = await response.text()
                    entry["body"] = body[:300]
                except Exception:
                    pass
                login_api_responses.append(entry)

        page.on("response", _on_login_response)

        # 监控 JS 控制台错误
        js_console_errors: List[str] = []
        page.on("console", lambda msg: js_console_errors.append(f"[{msg.type}] {msg.text[:150]}") if msg.type in ('error', 'warning') else None)
        page.on("pageerror", lambda err: js_console_errors.append(f"[pageerror] {str(err)[:150]}"))

        log(f"点击登录按钮... (selector: {submit_sel or 'Enter 键'}, type: {s_st})")

        if submit_sel:
            await _resolve_click(page, submit_sel, s_st)
        else:
            await page.keyboard.press("Enter")

        # 点击后立刻等待并截图，捕获验证码/弹窗等即时反馈
        await asyncio.sleep(0.3)
        try:
            post_click_shot = await page.screenshot(type="png", timeout=5000)
            import base64 as _b64
            post_click_b64 = _b64.b64encode(post_click_shot).decode()
            log(f"[点击后截图] 已捕获 ({len(post_click_shot)} bytes)")
        except Exception:
            post_click_b64 = None

        # 检查是否出现了验证码或弹窗
        try:
            captcha_check = await page.evaluate("""() => {
                const indicators = [];
                // 常见验证码/滑块选择器
                const captchaSelectors = [
                    '[class*="captcha"]', '[class*="Captcha"]', '[class*="CAPTCHA"]',
                    '[class*="slider"]', '[class*="Slider"]',
                    '[class*="verify"]', '[class*="Verify"]',
                    '[class*="geetest"]', '[class*="recaptcha"]',
                    'iframe[src*="captcha"]', 'iframe[src*="recaptcha"]',
                    '[class*="modal"]', '[class*="Modal"]', '[class*="dialog"]', '[class*="Dialog"]',
                    '[class*="popup"]', '[class*="Popup"]', '[class*="toast"]', '[class*="Toast"]',
                    '[class*="message"]', '[class*="Message"]',
                ];
                for (const sel of captchaSelectors) {
                    const els = document.querySelectorAll(sel);
                    for (const el of els) {
                        if (el.offsetHeight > 0 && el.offsetWidth > 0) {
                            const text = el.textContent?.trim()?.substring(0, 80) || '';
                            const cls = el.className?.toString?.()?.substring(0, 60) || '';
                            indicators.push({sel, cls, text, tag: el.tagName});
                        }
                    }
                }
                // 检查是否有新弹出的 overlay / mask
                const overlays = document.querySelectorAll('[class*="overlay"],[class*="mask"],[class*="backdrop"]');
                for (const o of overlays) {
                    if (o.offsetHeight > 100 && o.offsetWidth > 100) {
                        indicators.push({sel: 'overlay/mask', cls: o.className?.toString?.()?.substring(0, 60), text: '', tag: o.tagName});
                    }
                }
                return indicators;
            }""")
            if captcha_check:
                log(f"⚠ 检测到 {len(captcha_check)} 个验证码/弹窗/遮罩元素:")
                for item in captcha_check[:5]:
                    log(f"  {item.get('tag')} class=\"{item.get('cls')}\" text=\"{item.get('text', '')[:50]}\"")
        except Exception as cc_err:
            log(f"验证码检测跳过: {str(cc_err)[:60]}")

        # 4. 等待登录完成
        log(f"等待登录完成 ({request.wait_after_login}ms)...")

        try:
            await page.wait_for_load_state("domcontentloaded", timeout=min(request.wait_after_login, 5000))
        except Exception:
            pass
        await asyncio.sleep(max(request.wait_after_login / 1000 * 0.3, 0.5))

        # 移除监听
        page.remove_listener("response", _on_login_response)

        # 打印捕获到的 API 响应
        if login_api_responses:
            log(f"登录期间捕获到 {len(login_api_responses)} 个 API 响应:")
            for resp_info in login_api_responses:
                log(f"  {resp_info['method']} {resp_info['url']} -> {resp_info['status']}")
                if 'body' in resp_info and resp_info['status'] != 200:
                    log(f"    响应: {resp_info['body'][:200]}")
        else:
            log("⚠ 登录期间未捕获到任何 API 请求！表单提交可能根本没有触发")

        # 打印 JS 控制台错误
        if js_console_errors:
            log(f"JS 控制台错误/警告 ({len(js_console_errors)}):")
            for ce in js_console_errors[:5]:
                log(f"  {ce}")

        url_after = page.url
        log(f"登录后 URL: {url_after}")

        # 检查是否成功
        if request.success_indicator:
            if request.success_indicator.startswith(('http', '/', '#', '?')):
                if request.success_indicator not in url_after:
                    shot = await page.screenshot(type="png")
                    log(f"⚠ URL 中未包含成功标志 '{request.success_indicator}'")
                    return AutoLoginResult(
                        success=False,
                        message=f"登录可能失败: URL 中未包含 '{request.success_indicator}'",
                        screenshot=image_to_base64(shot),
                        logs=logs,
                    )
            else:
                try:
                    await page.wait_for_selector(request.success_indicator, timeout=5000)
                    log(f"✓ 检测到成功标志元素: {request.success_indicator}")
                except Exception:
                    shot = await page.screenshot(type="png")
                    log(f"⚠ 未检测到成功标志元素: {request.success_indicator}")
                    return AutoLoginResult(
                        success=False,
                        message=f"登录可能失败: 未找到元素 '{request.success_indicator}'",
                        screenshot=image_to_base64(shot),
                        logs=logs,
                    )

        # 4.5 自动检测登录是否成功
        login_check = await page.evaluate("""() => {
            const signals = [];
            // 检查 localStorage 中常见的认证标志
            for (let i = 0; i < localStorage.length; i++) {
                const key = localStorage.key(i);
                const val = localStorage.getItem(key) || '';
                const kl = key.toLowerCase();
                if (kl.includes('token') || kl.includes('auth') || kl.includes('access')) {
                    if (val && val !== 'null' && val !== 'undefined' && val.length > 10) {
                        signals.push('ls:' + key);
                    }
                }
                // 检查 persist:root 中的 isAuthenticated
                if (key === 'persist:root' && val.includes('"isAuthenticated"')) {
                    if (val.includes('"isAuthenticated":true') || val.includes('"isAuthenticated\\\\":true')) {
                        signals.push('persist:isAuthenticated=true');
                    } else if (val.includes('"isAuthenticated":false') || val.includes('"isAuthenticated\\\\":false')) {
                        signals.push('persist:isAuthenticated=false');
                    }
                }
            }
            // 检查是否还在登录页面
            const hasLoginForm = !!document.querySelector('input[type="password"]');
            if (hasLoginForm) signals.push('still-has-password-field');
            // 检查 URL 是否变化离开了登录页
            signals.push('url:' + location.pathname);
            return signals;
        }""")
        log(f"登录状态检测: {', '.join(login_check)}")

        is_still_login_page = 'still-has-password-field' in login_check
        is_auth_false = 'persist:isAuthenticated=false' in login_check
        has_auth_true = 'persist:isAuthenticated=true' in login_check

        if is_still_login_page and not has_auth_true:
            shot = await page.screenshot(type="png")
            # 尝试抓取页面上的错误提示
            try:
                error_msg = await page.evaluate("""() => {
                    const selectors = [
                        '.error', '.error-msg', '.error-message', '.err-msg',
                        '.ant-message-error', '.ant-form-item-explain-error',
                        '.el-message--error', '.el-form-item__error',
                        '[class*="error"]', '[class*="Error"]',
                        '.toast', '.alert-danger', '.warning',
                    ];
                    for (const sel of selectors) {
                        const els = document.querySelectorAll(sel);
                        for (const el of els) {
                            const text = el.textContent?.trim();
                            if (text && text.length > 2 && text.length < 200) return text;
                        }
                    }
                    return '';
                }""")
                if error_msg:
                    log(f"⚠ 页面错误提示: {error_msg}")
            except Exception:
                pass
            log("⚠ 登录可能失败：页面仍有密码输入框，可能还在登录页")
            login_likely_failed = True
        elif is_auth_false and not has_auth_true:
            shot = await page.screenshot(type="png")
            log("⚠ 登录可能失败：localStorage 中 isAuthenticated=false")
            login_likely_failed = True
        else:
            login_likely_failed = False
            if has_auth_true:
                log("✓ 检测到 isAuthenticated=true，登录成功!")

        if login_likely_failed:
            return AutoLoginResult(
                success=False,
                message="登录失败：未检测到认证状态。请检查账号密码是否正确、复选框是否已勾选。",
                screenshot=image_to_base64(shot),
                logs=logs,
            )

        # 5. 先关闭弹窗，再抓取登录态
        # 只点击弹窗关闭按钮（X），不暴力隐藏 overlay DOM，避免破坏 SPA 状态
        try:
            dismissed = await page.evaluate("""() => {
                let count = 0;
                const closeSelectors = [
                    '.ant-modal-close',
                    '[class*="modal"] [class*="close"]:not([class*="modal-wrap"])',
                    '[class*="Modal"] [class*="Close"]',
                    '[aria-label="Close"]', '[aria-label="close"]',
                ];
                for (const sel of closeSelectors) {
                    const els = document.querySelectorAll(sel);
                    for (const el of els) {
                        if (el.offsetHeight > 0 && el.offsetWidth > 0) {
                            el.click();
                            count++;
                        }
                    }
                }
                return count;
            }""")
            if dismissed > 0:
                log(f"已点击关闭 {dismissed} 个弹窗，等待 SPA 更新 localStorage...")
                await asyncio.sleep(2)
        except Exception:
            pass

        log("开始抓取登录态...")

        # Cookies
        all_cookies = await context.cookies()
        from urllib.parse import urlparse
        parsed = urlparse(request.login_url)
        target_domain = request.domain or parsed.hostname

        relevant_cookies = []
        target_d = (target_domain or "").lstrip(".")
        for c in all_cookies:
            # 过滤第三方 cookies，只保留与目标域名相关的
            cookie_domain = (c.get('domain') or "").lstrip(".")
            if target_d and cookie_domain:
                if cookie_domain != target_d and not cookie_domain.endswith("." + target_d) and not target_d.endswith("." + cookie_domain):
                    continue
            relevant_cookies.append(CookieItem(
                name=c['name'],
                value=c['value'],
                domain=c.get('domain'),
                path=c.get('path', '/'),
                httpOnly=c.get('httpOnly', False),
                secure=c.get('secure', False),
                sameSite=c.get('sameSite', 'Lax'),
                expires=c.get('expires') if c.get('expires') and c['expires'] > 0 else None,
            ))
        log(f"抓取到 {len(all_cookies)} 个 Cookie，过滤后保留 {len(relevant_cookies)} 个（域名: {target_d}）")
        for rc in relevant_cookies:
            log(f"  {rc.name}: domain={rc.domain}, httpOnly={rc.httpOnly}, secure={rc.secure}")

        # LocalStorage（弹窗关闭后 SPA 已更新，如 marketing_modal_data）
        all_local_storage = await page.evaluate("""() => {
            const data = {};
            for (let i = 0; i < localStorage.length; i++) {
                const key = localStorage.key(i);
                data[key] = localStorage.getItem(key);
            }
            return data;
        }""")

        local_storage = dict(all_local_storage)
        log(f"抓取到 {len(local_storage)} 个 LocalStorage 项")
        if local_storage:
            keys_preview = list(local_storage.keys())[:10]
            log(f"  项: {', '.join(keys_preview)}")

        # 校验关键 localStorage 项是否存在，缺失说明弹窗关闭可能破坏了 SPA 状态
        essential_keys = ['access_token', 'persist:root']
        missing = [k for k in essential_keys if k not in local_storage]
        if missing:
            log(f"⚠ localStorage 缺少关键项: {missing}，可能 SPA 状态被干扰，请检查登录结果")

        # Auth headers from network requests
        auth_headers = []
        for key, val in captured_auth_headers.items():
            auth_headers.append(HeaderItem(key=key, value=val))
            log(f"捕获到认证 Header: {key}={val[:30]}...")
        log(f"抓取到 {len(auth_headers)} 个认证 Header")

        # 登录后截图
        shot = await page.screenshot(type="png")
        log("登录后截图完成")

        # 6. 创建 Token Profile
        profile_data = TokenProfileCreate(
            name=request.name,
            description=request.description or f"自动登录抓取 - {request.login_url}",
            headers=auth_headers,
            cookies=relevant_cookies,
            local_storage=local_storage,
            domain=target_domain,
        )
        token_profile = token_store.create_token(profile_data, user_id=user_id)
        log(f"✓ Token 配置已保存, ID={token_profile.id}")

        # 先关闭浏览器上下文，确保所有数据已刷写到磁盘
        try:
            await context.close()
        except Exception:
            pass
        context = None

        # 将临时 profile 目录复制到以实际 token_id 命名的目录
        actual_profile_dir = _get_profile_dir(token_profile.id)
        if profile_dir != actual_profile_dir:
            import shutil
            if os.path.exists(actual_profile_dir):
                shutil.rmtree(actual_profile_dir)
            shutil.copytree(profile_dir, actual_profile_dir)
            log(f"✓ 浏览器 profile 已保存到 {actual_profile_dir}")

        return AutoLoginResult(
            success=True,
            message=f"登录成功! 已保存 Token 配置 '{request.name}'",
            token_id=token_profile.id,
            screenshot=image_to_base64(shot),
            cookies_count=len(relevant_cookies),
            local_storage_count=len(local_storage),
            headers_count=len(auth_headers),
            logs=logs,
        )

    except Exception as e:
        import traceback
        traceback.print_exc()
        log(f"✗ 登录失败: {str(e)}")
        return AutoLoginResult(
            success=False,
            message=f"登录过程出错: {str(e)}",
            logs=logs,
        )
    finally:
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass
        await p.stop()
        # 仅在临时 profile 与正式 profile 不同时清理，避免删除已保存的浏览器状态
        actual_dir = _get_profile_dir(str(token_profile.id)) if token_profile else None
        if profile_dir and profile_dir != actual_dir and os.path.isdir(profile_dir):
            import shutil
            shutil.rmtree(profile_dir, ignore_errors=True)

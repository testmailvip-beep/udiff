#!/usr/bin/env python3
"""
Open a browser for Feishu OAuth login to udiff.
After the user completes login, extracts the udiff_session cookie
and prints it to stdout.

Usage:
    python3 scripts/udiff-login.py [--base-url http://localhost:8080]
"""
import asyncio
import sys
import os
import time
from urllib.parse import urlparse

UDIFF_BASE_URL = os.environ.get("UDIFF_BASE_URL", "http://localhost:8080")


async def main():
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print("ERROR: playwright not installed. Run: pip3 install playwright && python3 -m playwright install chromium", file=sys.stderr)
        sys.exit(1)

    login_url = f"{UDIFF_BASE_URL}/api/auth/feishu/login"

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        print(f"Opening browser for Feishu login: {login_url}", file=sys.stderr)
        print("Please complete the login in the browser window...", file=sys.stderr)

        try:
            await page.goto(login_url)
        except Exception as e:
            print(f"ERROR: Failed to open login page: {e}", file=sys.stderr)
            await browser.close()
            sys.exit(1)

        # Wait for redirect back to udiff with session cookie (max 120s)
        udiff_host = urlparse(UDIFF_BASE_URL).hostname
        for _ in range(120):
            cookies = await context.cookies(UDIFF_BASE_URL)
            session = next(
                (c for c in cookies if c["name"] == "udiff_session"),
                None,
            )
            if session and urlparse(page.url).hostname == udiff_host:
                cookie_value = session["value"]
                expires = session.get("expires", -1)
                if expires and expires > 0:
                    remaining = int(expires - time.time())
                    if remaining > 0:
                        hours = remaining // 3600
                        print(f"Login successful! Cookie expires in {hours}h", file=sys.stderr)
                    else:
                        print("Login successful! Cookie already expired, may need re-login soon", file=sys.stderr)
                else:
                    print("Login successful! Session cookie (expires on browser close)", file=sys.stderr)
                # Output ONLY the cookie value to stdout
                print(cookie_value)
                await browser.close()
                return

            await asyncio.sleep(1)

        print("ERROR: Login timed out (120s)", file=sys.stderr)
        await browser.close()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

"""抓取李宁商品详情页 API（看 SPU 下有多少 SKU：颜色/尺码）。"""
import asyncio
import json

from playwright.async_api import async_playwright

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DETAIL_URL = "https://store.lining.com/goods/detail?spuId=12268485"


async def main() -> None:
    reqs = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        ctx = await browser.new_context(user_agent=UA, viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = await ctx.new_page()

        def on_req(req):
            if "api.store.lining.com" in req.url:
                reqs.append((req.method, req.url, req.post_data))

        page.on("request", on_req)

        async def on_resp(resp):
            if "api.store.lining.com" in resp.url:
                try:
                    txt = await resp.text()
                    print(f"RESP {resp.status} {resp.url[:110]}")
                    print(f"  {txt[:400]}")
                except Exception as e:
                    print("resp err:", e)

        page.on("response", lambda r: asyncio.create_task(on_resp(r)))
        try:
            await page.goto(DETAIL_URL, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print("goto err:", e)
        await asyncio.sleep(6)
        await page.evaluate("window.scrollBy(0, 1200)")
        await asyncio.sleep(2)
        print("TITLE:", await page.title())
        print("\n=== REQUESTS ===")
        for method, url, post in reqs:
            print(method, url)
            print("  post:", (post or "")[:400])
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

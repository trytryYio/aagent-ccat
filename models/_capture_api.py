"""抓取李宁商品列表页的 API 请求体（用全局 python + Playwright，确认分页参数）。"""
import asyncio
import json

from playwright.async_api import async_playwright

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
LIST_URL = "https://store.lining.com/goods/list?category=%E8%BF%90%E5%8A%A8%E9%9E%8B_%E7%94%B7%E9%9E%8B"


async def main() -> None:
    reqs = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        ctx = await browser.new_context(user_agent=UA, viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = await ctx.new_page()

        def on_req(req):
            if "goods-jh-query" in req.url:
                reqs.append((req.method, req.url, req.post_data))

        page.on("request", on_req)

        async def on_resp(resp):
            if "goods-jh-query" in resp.url:
                try:
                    data = await resp.json()
                    text = json.dumps(data, ensure_ascii=False)
                    print(f"RESP {resp.status} {resp.url[:100]}")
                    print(f"  {text[:500]}")
                except Exception as e:
                    print("resp json err:", e)

        page.on("response", lambda r: asyncio.create_task(on_resp(r)))
        try:
            await page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print("goto err:", e)
        await asyncio.sleep(6)
        for i in range(6):
            await page.evaluate("window.scrollBy(0, 1600)")
            await asyncio.sleep(1.5)
        print("TITLE:", await page.title())
        body = await page.evaluate("document.body.innerText.slice(0,200)")
        print("BODY_TEXT:", body.replace("\n", " | "))
        print("\n=== REQUESTS ===")
        for method, url, post in reqs[-8:]:
            print(method, url)
            print("  post:", (post or "")[:400])
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

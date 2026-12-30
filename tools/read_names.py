"""更新 assets/names.json：官網所有道具的中文名和韓文名（只有維護時才需要跑）。

    py tools\\read_names.py

打開官網的方塊模擬器頁，拿頁面自己載入的道具清單，不另外向官網要資料。
"""
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path(__file__).parent.parent / "assets" / "names.json"


async def main():
    got = {}

    async def keep(r):
        if "rebirth-maple.com" in r.url and ".json" in r.url and "/api/" not in r.url:
            got[r.url.split("?")[0].rsplit("/", 1)[-1]] = await r.json()

    async with async_playwright() as p:
        b = await p.chromium.launch(channel="msedge", headless=True)
        pg = await b.new_page(locale="zh-TW")
        pg.on("response", lambda r: asyncio.ensure_future(keep(r)))
        await pg.goto("https://rebirth-maple.com/zh-tw/cube-simulator", wait_until="networkidle", timeout=30000)
        for _ in range(40):
            if any("items" in (v if isinstance(v, dict) else {}) for v in got.values()):
                break
            await pg.wait_for_timeout(250)
        await b.close()
    print({k: (type(v).__name__, len(v)) for k, v in got.items()})
    data = next(v for v in got.values() if isinstance(v, dict) and "items" in v)
    rows = sorted({(i["loc"]["zhTw"].strip(), i["name"].strip()) for i in data["items"] if (i.get("loc") or {}).get("zhTw")})
    same = Counter(zh for zh, _ in rows)
    print(len(rows), "樣道具，資料日期", data.get("generatedAt"), "；中文同名的有", sum(1 for n in same.values() if n > 1), "組")
    print("同名的例子：", [(k, [ko for z, ko in rows if z == k]) for k, n in same.most_common(6)])
    print("分類：", Counter(i.get("mainType") for i in data["items"]).most_common())
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"date": data.get("generatedAt", "")[:10], "names": rows}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print("已存到", OUT, OUT.stat().st_size, "bytes")


asyncio.run(main())

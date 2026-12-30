"""把官網公布的潛能機率表整份讀下來，存成 assets/cube.json（只有維護時才需要跑）。

    py tools\\read_cube_table.py            讀全部，約 2 分鐘
    py tools\\read_cube_table.py --quick    每種方塊只讀幾張，確認網頁沒改版

只是打開 https://rebirth-maple.com/zh-tw/probability 、把選單一個一個選過去，機率是網頁自己算的，
不會另外向官網要資料。
"""
import asyncio
import hashlib
import json
import re
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding="utf-8")
URL = "https://rebirth-maple.com/zh-tw/probability"
OUT = Path(__file__).parent.parent / "assets" / "cube.json"
CUBES = ["奇幻方塊", "可疑的方塊"]
GRADES = ["特殊", "稀有", "罕見"]
QUICK = "--quick" in sys.argv

# 選單所在的那一塊：從「方塊種類」這個標題往上找，直到裡面有三個潛能等級的按鈕
FIND = """() => {
  let e = [...document.querySelectorAll('*')].find(e => !e.children.length && e.textContent.trim() === '方塊種類');
  while (e && ![...e.querySelectorAll('button')].some(b => b.innerText.trim() === '罕見')) e = e.parentElement;
  window.box = e; return !!e; }"""
CLICK = """([text, last]) => {
  const all = [...(last ? document : window.box).querySelectorAll('button,[role=option],li')].filter(b => b.innerText.trim() === text && b.offsetParent);
  const b = last ? all[all.length - 1] : all[0];
  if (!b) return false; b.click(); return true; }"""
# 現在選著哪一種方塊。有些部位不能用可疑的方塊，網頁會自己換回奇幻方塊，不檢查就會記錯
CUBE_ON = """() => [...window.box.querySelectorAll('button')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.innerText.trim())"""
READ = """() => {
  let e = window.box;
  while (e && !/第 3 行/.test(e.innerText)) e = e.parentElement;
  return e ? e.innerText : ''; }"""


def parse(text):
    """三行各自的 [(潛能, 機率)]。"""
    lines = []
    for part in re.split(r"第 \d 行\n", text)[1:4]:
        part = part.split("※")[0]
        rows = re.findall(r"([^\n]+)\n([\d.]+)%", re.sub(r"^\s*100%\s*\n", "", part))
        lines.append([(re.sub(r"\s+", " ", n).strip(), float(p)) for n, p in rows])
    return lines


async def options(pg, shown):
    """按開現在顯示 shown 的那個選單，回傳裡面的選項，然後關起來。"""
    before = await pg.evaluate("() => [...document.querySelectorAll('button,[role=option],li')].map(e => e.innerText.trim())")
    await pg.evaluate(CLICK, [shown, False])
    await pg.wait_for_timeout(400)
    after = await pg.evaluate("() => [...document.querySelectorAll('button,[role=option],li')].map(e => e.innerText.trim())")
    for t in before:
        if t in after:
            after.remove(t)
    await pg.evaluate(CLICK, [shown, False])
    await pg.wait_for_timeout(300)
    return list(dict.fromkeys(after))


async def pick(pg, now, want):
    if now != want:
        assert await pg.evaluate(CLICK, [now, False]), f"找不到選單 {now}"
        for _ in range(40):
            await pg.wait_for_timeout(25)
            if await pg.evaluate(CLICK, [want, True]):
                break
        else:
            raise RuntimeError(f"選單裡沒有 {want}")


async def read(pg, old):
    """等內容換成新的（跟上一張不同，或過了半秒都一樣就當作本來就相同），而且三行都有字。"""
    end = time.monotonic() + 0.5
    while True:
        await pg.wait_for_timeout(25)
        text = await pg.evaluate(READ)
        if text and (text != old or time.monotonic() > end):
            await pg.wait_for_timeout(25)  # 確定不是畫到一半
            if await pg.evaluate(READ) == text:
                return text


async def one_cube(browser, cube, table, menus):
    pg = await browser.new_page(viewport={"width": 1400, "height": 1600}, locale="zh-TW")
    await pg.goto(URL, wait_until="domcontentloaded", timeout=20000)
    await pg.get_by_text("各潛能詳細機率").first.wait_for(timeout=15000)
    await pg.wait_for_timeout(1000)
    assert await pg.evaluate(FIND), "網頁改版了，找不到選單"
    head = re.search(r"PROBABILITY DISCLOSURE · ([\d.]+)", await pg.inner_text("body"))
    menus["date"] = head.group(1) if head else ""
    parts, levels = await options(pg, "武器"), await options(pg, "120")
    menus["parts"], menus["levels"] = parts, [int(n) for n in levels]
    if QUICK:
        parts, levels = parts[:2], levels[-2:]
    await pg.evaluate(CLICK, [cube, False])
    part, level, text = "武器", "120", ""
    for p in parts:
        await pick(pg, part, p)
        await pg.evaluate(CLICK, [cube, False])  # 上一個部位不能用時會被換掉，換回來（不能用時按了也沒反應）
        part = p
        await pg.wait_for_timeout(150)
        if cube not in await pg.evaluate(CUBE_ON):
            print(f"{cube}不能用在{p}")
            await pg.evaluate(FIND)
            continue
        for g in GRADES:
            await pg.evaluate(CLICK, [g, False])
            for n in levels:
                await pick(pg, level, n)
                level = n
                text = await read(pg, text)
                lines = parse(text)
                sums = [round(sum(v for _, v in x), 1) for x in lines]
                if len(lines) != 3 or any(abs(s - 100) > 0.3 for s in sums):
                    raise RuntimeError(f"{cube} {p} {n} {g} 讀到的機率加起來不是 100%：{sums}")
                table[(cube, p, int(n), g)] = lines
    await pg.close()


async def main():
    t0 = time.monotonic()
    table, menus = {}, {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        await asyncio.gather(*(one_cube(browser, c, table, menus) for c in CUBES))
        await browser.close()
    names = sorted({n for lines in table.values() for line in lines for n, _ in line})
    where = {n: i for i, n in enumerate(names)}
    pools, index = {}, {}
    for key, lines in table.items():
        packed = [[[where[n], v] for n, v in line] for line in lines]
        h = hashlib.md5(json.dumps(packed).encode()).hexdigest()
        pools.setdefault(h, (len(pools), packed))
        index["|".join(map(str, key))] = pools[h][0]
    print(f"{len(table)} 張表，{len(pools)} 種不同內容，{len(names)} 種潛能，{time.monotonic() - t0:.0f} 秒")
    if QUICK:
        for key, lines in list(table.items())[:3]:
            print(key, [len(x) for x in lines], lines[0][:3])
        return
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"source": URL, "date": menus["date"], "cubes": CUBES, "parts": menus["parts"],
                               "levels": menus["levels"], "grades": GRADES, "names": names,
                               "pools": [x for _, x in sorted(pools.values(), key=lambda v: v[0])], "index": index},
                              ensure_ascii=False, separators=(",", ":")), "utf-8")
    print("已存到", OUT, OUT.stat().st_size, "bytes")


asyncio.run(main())

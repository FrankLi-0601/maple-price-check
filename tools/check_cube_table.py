"""用另一種讀法再讀一次官網的潛能機率表，跟 assets/cube.json 比對（維護時用，約半分鐘）。

    py tools\\check_cube_table.py            每個部位抽 4 個等級，兩種方塊、三種潛能等級
    py tools\\check_cube_table.py 10 85 ...  自己指定等級

和 read_cube_table.py 不同的地方：每換一張都先確認網頁選單上顯示的就是要的那一張，才拿內容來比。
"""
import json
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from browser import Browser  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
SAVED = json.loads((Path(__file__).parent.parent / "assets" / "cube.json").read_text("utf-8"))
LEVELS = [int(x) for x in sys.argv[1:]] or [30, 60, 90, 120]

# 選單現在顯示什麼，和三行機率的文字
LOOK = """() => {
  const main = document.querySelector('main'); if (!main) return null;
  const seen = [...main.querySelectorAll('button')].filter(b => b.offsetParent);
  const at = seen.findIndex(b => b.innerText.trim() === '奇幻方塊');
  if (at < 0) return null;
  const mine = seen.slice(at, at + 7);
  const on = b => b.getAttribute('aria-pressed') === 'true' || b.getAttribute('aria-checked') === 'true' || b.getAttribute('aria-selected') === 'true';
  return {labels: mine.map(b => b.innerText.trim()), on: mine.map(on), off: mine.filter(b => b.matches(':disabled') || b.getAttribute('aria-disabled') === 'true').map(b => b.innerText.trim()),
          text: main.innerText};
}"""
# 按選單第 n 個按鈕
PRESS = """(n) => { const seen = [...document.querySelectorAll('main button')].filter(b => b.offsetParent);
  const at = seen.findIndex(b => b.innerText.trim() === '奇幻方塊'); seen[at + n].click(); }"""
# 選展開的清單裡的一項
CHOOSE = """(want) => { const all = [...document.querySelectorAll('[role=option],li')].filter(e => e.offsetParent && e.innerText.trim() === want);
  if (!all.length) return false; (all[all.length - 1].querySelector('button') || all[all.length - 1]).click(); return true; }"""


def table(text):
    out = []
    for part in re.split(r"第 \d 行\n", text)[1:4]:
        rows = re.findall(r"([^\n]+)\n([\d.]+)%", re.sub(r"^\s*100%\s*\n", "", part.split("※")[0]))
        out.append([[re.sub(r"\s+", " ", n).strip(), float(p)] for n, p in rows])
    return out


def wait(look, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = look()
        if got:
            return got
        time.sleep(0.02)
    return None


def change(b, place, value):
    """把部位（1）或等級（2）的選單換成 value。"""
    label = lambda: b.run(LOOK)["labels"][place + 1]  # noqa: E731
    if label() != value:
        b.run(PRESS, place + 1)
        assert wait(lambda: b.run(CHOOSE, value)), f"選單裡找不到 {value}"
        assert wait(lambda: label() == value), f"選單沒有換成 {value}"


def check(cube, report):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        b = Browser(Path(folder), size=(1300, 2600))
        try:
            b.open(SAVED["source"])
            assert wait(lambda: (b.run(LOOK) or {}).get("labels") and "第 3 行" in b.run(LOOK)["text"], 15), "網頁打不開"
            time.sleep(1)
            grades = SAVED["grades"]
            for part in SAVED["parts"]:
                if f"{cube}|{part}|{SAVED['levels'][0]}|{grades[0]}" not in SAVED["index"]:  # 存檔說這種方塊不能用在這裡
                    change(b, 1, part)
                    time.sleep(0.2)
                    s = b.run(LOOK)
                    report["blocked" if cube in s["off"] else "diff"].append([cube, part])
                    continue
                for level in LEVELS:
                    for grade in grades:
                        want = [cube, part, str(level), grade]

                        def shown():
                            s = b.run(LOOK)
                            if not s:
                                return None
                            now = [next((x for x, y in zip(s["labels"][:2], s["on"][:2]) if y), None), s["labels"][2], s["labels"][3],
                                   next((x for x, y in zip(s["labels"][4:], s["on"][4:]) if y), None)]
                            return s, now

                        now = shown()[1]
                        change(b, 1, part)
                        change(b, 2, str(level))
                        if shown()[1][0] != cube:
                            b.run(PRESS, ("奇幻方塊", "可疑的方塊").index(cube))
                        if now[3] != grade:
                            b.run(PRESS, 4 + grades.index(grade))
                        got = wait(lambda: (lambda x: x[0] if x and x[1] == want else None)(shown()))
                        if not got:
                            report["stuck"].append((want, shown()[1]))
                            continue
                        time.sleep(0.05)  # 選單和表格是同一次更新，保險起見再讀一次
                        page = table(b.run(LOOK)["text"])
                        mine = [[[SAVED["names"][n], p] for n, p in line] for line in SAVED["pools"][SAVED["index"]["|".join(want)]]]
                        report["same" if page == mine else "diff"].append(want)
        except Exception as e:
            report["error"].append(f"{cube}: {type(e).__name__} {e}")
        finally:
            b.close()


if __name__ == "__main__":
    began = time.monotonic()
    report = {"same": [], "diff": [], "stuck": [], "blocked": [], "error": []}
    work = [threading.Thread(target=check, args=(c, report)) for c in SAVED["cubes"]]
    for w in work:
        w.start()
    for w in work:
        w.join()
    print(f"一樣 {len(report['same'])} 張，不一樣 {len(report['diff'])} 張，沒選到 {len(report['stuck'])} 張，{time.monotonic() - began:.0f} 秒")
    for key in ("diff", "stuck", "error"):
        for x in report[key][:8]:
            print("  ", key, x)
    print("   不能用的組合：", report["blocked"])
    sys.exit(bool(report["diff"] or report["stuck"] or report["error"]))

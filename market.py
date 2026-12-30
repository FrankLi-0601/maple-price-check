"""查官網交易所的價格。

一次只查使用者指定的一樣道具：用背景的瀏覽器打開官網的交易所頁面，讀畫面上的字。
官網不讓程式直接問它的資料介面（/api/），所以這裡只開一般的網頁，也不會自己一直查。
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

from browser import Browser, BrowserError
from game_eyes import Item

SITE = "https://rebirth-maple.com/zh-tw/market"
KEEP = 120  # 秒。同一樣東西剛查過就直接拿出來，不再問官網
IDLE = 180  # 秒。這麼久沒查東西就把背景的瀏覽器關掉，省記憶體
PAUSES = (1.5, 4)  # 秒。官網說載入失敗時，隔這麼久再試；都不行就告訴使用者


class Offer(NamedTuple):
    """一個賣家。price 是每個的價格。"""
    seller: str
    left: str
    count: int
    price: int


class Past(NamedTuple):
    """最近幾天的成交行情。沒有成交時 trades 是 0，其他是 None。"""
    days: int
    trades: int
    pieces: int | None = None
    median: int | None = None
    mean: int | None = None
    low: int | None = None
    high: int | None = None
    change: str = ""


class Variant(NamedTuple):
    """裝備：數值完全一樣的算同一種。"""
    slots: int | None  # 可升級次數
    stats: tuple
    grade: str  # 潛能等級，沒有潛能是空的
    potential: tuple
    count: int
    low: int
    high: int
    raw: str  # 官網按鈕上的字，之後點它要用


class Result(NamedTuple):
    """查到的東西。查的過程中會一直補上新的內容，done 是全部查完了。"""
    item: Item
    when: float = 0.0
    listed: int | None = None  # 上架幾件，None 是還不知道
    low: int | None = None
    high: int | None = None
    offers: tuple = ()
    past: tuple = ()
    variants: tuple = ()
    partial: bool = False  # 官網只給前 100 種
    variant: Variant | None = None  # 正在看裝備的哪一種
    note: str = ""
    error: str = ""
    done: bool = False

    def days(self, n):
        return next((p for p in self.past if p.days == n), None)


# ---------------------------------------------------------------- 把網頁上的字變成資料

def number(s):
    return int(s.replace(",", ""))


def read_row(text):
    """清單上的一列：(上架幾件, 最低價, 最高價)。還沒載入完回傳 None。"""
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    prices = [k for k, x in enumerate(lines) if k and "楓幣" in x and re.fullmatch(r"[\d,]+", lines[k - 1])]
    if not prices:
        return None
    first = prices[0]
    if first < 2 or not re.fullmatch(r"[\d,]+", lines[first - 2]):
        return None
    return number(lines[first - 2]), number(lines[first - 1]), number(lines[prices[-1] - 1])


def read_unlisted(text, zh, ko):
    """沒有上架的道具，官網會列出最近的成交：(給使用者看的說明, 有沒有成交過)。"""
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    mine = next((k for k, x in enumerate(lines) if ko in x), None)  # 中文同名的道具，名稱後面才會寫韓文
    if mine is None:
        mine = next((k for k, x in enumerate(lines) if " ".join(x.split()) == zh), -1)
    for k, x in enumerate(lines[mine + 1:], mine + 1):
        if "無成交" in x:
            return x, False
        if m := re.match(r"(\d{1,3}(?:,\d{3})*)\D*.*楓幣", x):
            day = lines[k + 1].replace(" 成交", "") if k + 1 < len(lines) and "成交" in lines[k + 1] else ""
            return f"上次成交 {m[1]}" + (f"（{day}）" if day else ""), True
    return "", False


def read_offers(text):
    """視窗裡的賣家清單：(總共幾件, [Offer])。還在載入時件數是 None。"""
    part = text.partition("目前商品")[2]
    total = re.match(r"\s*([\d,]+) 件", part)
    offers = [Offer(m[1].strip(), m[2].strip(), number(m[3]), number(m[4]))
              for m in re.finditer(r"([^\n]*)\n剩餘 ([^\n]+)\n([\d,]+) 個\n([\d,]+)(?=\n|$)", part)]
    return (number(total[1]) if total else None), offers


def read_past(text, days):
    """幾天內的成交行情。還在載入時回傳 None；確定沒有成交時 trades 是 0。"""
    def value(name):
        m = re.search(rf"(?:^|\n){days} 天{name}\n([\d,]+)(?=\n|$)", text)
        return number(m[1]) if m else None

    if value("中位數") is None:
        return Past(days, 0) if f"{days} 天內無交易資料" in text else None
    change = re.search(rf"{days} 天漲跌幅\n([^\n]+)", text)
    return Past(days, value("交易量") or 0, value("交易數量"), value("中位數"), value("平均值"), value("最低"), value("最高"),
                change[1].strip() if change and "%" in change[1] else "")


def read_variant(raw):
    """裝備清單的一個按鈕。看不懂就回傳 None。"""
    lines = [x.strip() for x in raw.split("\n") if x.strip()]
    at = next((k for k, x in enumerate(lines) if re.fullmatch(r"上架 [\d,]+ 件", x)), None)
    if at is None:
        return None
    prices = [number(x.lstrip("~ ").strip()) for x in lines[at + 1:] if re.fullmatch(r"(~ *)?[\d,]+", x)]
    if not prices:
        return None
    slots, stats, grade, potential = None, [], "", []
    for x in lines[:at]:
        if m := re.fullmatch(r"可升級次數 (\d+)", x):
            slots = int(m[1])
        elif m := re.fullmatch(r"潛能 (.+)", x):
            grade = m[1]
        else:
            (potential if grade else stats).append(x)
    return Variant(slots, tuple(stats), grade, tuple(potential), number(re.findall(r"[\d,]+", lines[at])[0]), prices[0], prices[-1], raw)


# ---------------------------------------------------------------- 在網頁裡執行的小程式

# 清單上有這個道具：回傳 {row: 那一列的字}；沒有上架：回傳 {none: 網頁上的說明}；載入失敗：{fail: 1}；還在載入：null
FIND = """(name) => {
  const same = s => s.replace(/\\s+/g, ' ').trim() === name;
  const seen = [...document.querySelectorAll('button')].filter(e => e.offsetParent && same(e.innerText));
  if (seen.length) {
    let row = seen[0];
    while (row.parentElement && !/楓幣/.test(row.innerText) && !/上架數/.test(row.parentElement.innerText)) row = row.parentElement;
    return {row: row.innerText};
  }
  const all = document.body ? document.body.innerText : '';
  if (all.includes('無法載入資料')) return {fail: 1};
  if (all.includes('目前沒有上架商品') && all.includes('最近 90 天的成交行情')) {
    const rest = all.slice(all.indexOf('最近 90 天的成交行情')).split('\\n').slice(1).join('\\n').split('《')[0];
    // 道具名稱底下那行（最近 90 天無成交、或是成交的數字）出現了才算載入完
    return /無成交|\\d/.test(rest.replaceAll(name, '')) ? {none: rest} : null;
  }
  return null;
}"""

CLICK_ROW = """(name) => {
  const same = s => s.replace(/\\s+/g, ' ').trim() === name;
  const seen = [...document.querySelectorAll('button')].filter(e => e.offsetParent && same(e.innerText));
  if (seen.length) seen[0].click();
  return seen.length > 0;
}"""

# 沒有上架的道具，底下那份「最近 90 天成交」的清單也可以點開
CLICK_PAST = """(name, korean) => {
  const seen = [...document.querySelectorAll('button')].filter(e => e.offsetParent && e.innerText.replace(/\\s+/g, ' ').includes(name));
  const mine = seen.find(e => e.innerText.includes(korean)) || seen[0];  // 中文同名時才會寫韓文
  if (mine) mine.click();
  return !!mine;
}"""

WINDOW = """() => {
  const d = [...document.querySelectorAll('[role=dialog]')].pop();
  if (!d) return null;
  const buttons = [...d.querySelectorAll('button')];
  return {text: d.innerText, days: buttons.some(b => b.innerText.trim() === '30 天'),
          variants: buttons.map(b => b.innerText.trim()).filter(s => /上架 [\\d,]+ 件/.test(s)),
          more: buttons.some(b => /顯示更多/.test(b.innerText)), back: buttons.some(b => b.innerText.trim() === '上一步')};
}"""

# 按視窗裡的按鈕：exact 是整個一樣，不然是開頭一樣
PRESS = """(label, exact) => {
  const d = [...document.querySelectorAll('[role=dialog]')].pop();
  const b = d && [...d.querySelectorAll('button')].find(b => { const s = b.innerText.trim(); return exact ? s === label : s.startsWith(label); });
  if (b) b.click();
  return !!b;
}"""


class Stopped(Exception):
    """使用者已經改查別的東西了。"""


class Market(threading.Thread):
    """在背景查價。查到一點就呼叫一次 tell(Result)，畫面可以先顯示最低價，其他慢慢補上。"""

    def __init__(self, folder: Path, tell):
        super().__init__(daemon=True, name="market")
        self.folder, self.tell = folder, tell
        self.wake = threading.Condition()
        self.want, self.ticket, self.quit = None, 0, False
        self.browser = None
        self.shown = None  # 瀏覽器現在開著哪個裝備的清單（Item）
        self.kept = {}
        self.start()

    # ------------------------------------------------------------ 給畫面呼叫

    def ask(self, item, fresh=False):
        """查一樣道具。前一個還沒查完就不管它了。"""
        self._put(("item", item, fresh))

    def ask_variant(self, result, variant):
        """看裝備其中一種數值的行情和賣家。"""
        self._put(("variant", result, variant))

    def _put(self, want):
        with self.wake:
            self.ticket += 1
            self.want = want
            self.wake.notify()

    def close(self):
        with self.wake:
            self.quit = True
            self.ticket += 1
            self.wake.notify()
        self.join(6)

    # ------------------------------------------------------------ 背景的工作

    def run(self):
        while True:
            with self.wake:
                if not self.wake.wait_for(lambda: self.want or self.quit, IDLE if self.browser else None):
                    self._drop()  # 很久沒用了
                    continue
                if self.quit:
                    self._drop()
                    return
                want, self.want, self.mine = self.want, None, self.ticket
            try:
                if want[0] == "item":
                    self._item(*want[1:])
                else:
                    self._variant(*want[1:])
            except Stopped:
                pass
            except BrowserError as e:
                self._drop()
                self._say(self.now._replace(error=str(e), done=True))
            except Exception as e:  # 官網改版之類的，不能讓背景工作停掉
                self._drop()
                self._say(self.now._replace(error=f"讀不懂官網的頁面，可能是官網改版了。（{type(e).__name__}）", done=True))

    def _say(self, result):
        self.now = result
        if self.mine == self.ticket:
            self.tell(result)

    def _drop(self):
        if self.browser:
            self.browser.close()
        self.browser, self.shown = None, None

    def _until(self, look, seconds):
        """一直看，直到 look() 有結果。時間到了回傳 None；使用者改查別的就丟出 Stopped。"""
        end = time.monotonic() + seconds
        while True:
            if self.mine != self.ticket:
                raise Stopped
            got = look()
            if got is not None:
                return got
            if time.monotonic() > end:
                return None
            time.sleep(0.05)

    def _run(self, script, *args):
        return self.browser.run(script, *args)

    def _item(self, item, fresh):
        kept = self.kept.get(item)
        if kept and not fresh and time.time() - kept.when < KEEP:
            self._say(kept)
            return
        self._say(Result(item, time.time()))
        for pause in (*PAUSES, None):
            if self._open(item, last=pause is None):
                break
            if pause:
                self._rest(pause)
        if self.now.done and not self.now.error:
            self.kept = {k: v for k, v in self.kept.items() if time.time() - v.when < KEEP}
            self.kept[item] = self.now

    def _rest(self, seconds):
        """官網忙線中：等一下再試。官網有說要等多久就照它的。"""
        status, wait, _ = (self.browser and self.browser.refused) or (0, "", "")
        if wait.isdigit():
            seconds = max(seconds, min(int(wait), 30))
        self._say(self.now._replace(note=f"官網忙線中，{seconds:.0f} 秒後再試…" + (f"（{status}）" if status else "")))
        self._until(lambda: None, seconds)
        self._say(self.now._replace(note=""))

    def _open(self, item, last):
        """打開官網查一次。載入失敗回傳 False（last 時改成告訴使用者）。"""
        name = " ".join(item.zh.split())
        if not (self.browser and self.browser.alive()):
            self._drop()
            self.browser = Browser(self.folder)
        self.shown = None
        self.browser.open(f"{SITE}?q={quote(item.zh)}&pick={quote(item.ko)}")

        def look():
            got = self._run(FIND, name)
            if got and "row" in got and read_row(got["row"]) is None:
                return None  # 那一列還沒填好
            return got

        got = self._until(look, 12)
        if got is None or "fail" in got:
            if last:
                self._say(self.now._replace(error="官網沒有回應，請等一下再試。", done=True))
            return False
        if "none" in got:
            self._nothing_listed(item, name, got["none"])
            return True

        listed, low, high = read_row(got["row"])
        self._say(self.now._replace(listed=listed, low=low, high=high))
        self._run(CLICK_ROW, name)
        window = self._until(self._window, 8)
        if window is None:
            if last:
                self._say(self.now._replace(error="官網的明細打不開，請等一下再試。", done=True))
            return False
        if window["variants"]:
            self._read_variants()
            self.shown = item
            self._say(self.now._replace(done=True))
            return True
        return self._read_details(last)

    def _window(self):
        w = self._run(WINDOW)
        return w if w and (w["days"] or w["variants"]) else None

    def _nothing_listed(self, item, name, rows):
        """沒有人在賣：看看最近有沒有成交過。"""
        note, sold = read_unlisted(rows, name, item.ko)
        self._say(self.now._replace(listed=0, note=note))
        if sold and self._run(CLICK_PAST, name, item.ko) and self._until(self._window, 5):
            self._read_history((90, 30))  # 沒人賣的東西成交很少，看久一點
        self._say(self.now._replace(done=True))

    def _read_variants(self):
        """把裝備的每一種數值都列出來（官網最多給 100 種，便宜的在前面）。"""
        for _ in range(12):
            w = self._run(WINDOW)
            variants = tuple(v for v in map(read_variant, w["variants"]) if v)
            self._say(self.now._replace(variants=variants, partial="僅顯示部分" in w["text"]))
            if not w["more"]:
                break
            before = len(w["variants"])
            self._run(PRESS, "顯示更多", False)
            if self._until(lambda: True if len(self._run(WINDOW)["variants"]) > before else None, 3) is None:
                break

    def _read_details(self, last):
        """視窗裡的賣家和行情。"""
        expect = self.now.variant.count if self.now.variant else self.now.listed
        started = time.monotonic()

        def both():  # 行情和賣家哪個先到就先顯示
            text = self._run(WINDOW)["text"]
            past, (total, offers) = read_past(text, 30), read_offers(text)
            new = self.now
            if past and past.trades and not new.past:
                new = new._replace(past=(past,))
            if offers and not new.offers:
                new = new._replace(offers=tuple(offers), listed=total if not new.variant else new.listed)
            deeper = "請繼續載入" in text  # 要一直按「載入更多」才找得到這種數值的賣家，不值得為它一直問官網
            if deeper and not new.note:
                new = new._replace(note="這種數值的賣家排在很後面，要看是誰賣的請開官網。")
            if new is not self.now:
                self._say(new)
            sellers = new.offers or deeper or not expect
            # 賣家有時會先說「沒有上架」，等一下才出現，所以多等一下；行情留給後面處理
            return True if sellers and (new.past or time.monotonic() - started > 3) else None

        if self._until(both, 6) is None and not last:
            return False
        self._read_history()
        self._say(self.now._replace(done=True))
        return True

    def _read_history(self, order=(30, 7)):
        """這幾種天數的行情，第一種是視窗打開時就在看的。偶爾官網會說沒有資料，換一下天數再換回來就有了。"""
        for days in order:
            if self.now.days(days):
                continue
            got = None
            for turn in range(2):
                if turn:
                    other = 90 if days == 30 else 30
                    self._run(PRESS, f"{other} 天", True)
                    self._until(lambda: read_past(self._run(WINDOW)["text"], other), 2)
                if turn or days != order[0]:
                    self._run(PRESS, f"{days} 天", True)

                empty = []  # 「沒有資料」是什麼時候開始出現的

                def look():
                    p = read_past(self._run(WINDOW)["text"], days)
                    if p and not p.trades:
                        empty.append(time.monotonic())
                        return p if empty[-1] - empty[0] > 1 else None
                    empty.clear()
                    return p

                got = self._until(look, 2.5)
                if got and got.trades:
                    break
            self._say(self.now._replace(past=(*self.now.past, got or Past(days, 0))))

    def _variant(self, result, variant):
        item = result.item
        self._say(result._replace(variant=variant, offers=(), past=(), done=False, error="", when=time.time()))
        kept = self.kept.get((item, variant.raw))
        if kept and time.time() - kept.when < KEEP:
            self._say(kept)
            return
        problem = "官網沒有回應，請等一下再試。"
        for pause in (*PAUSES, None):
            ready = self.shown == item and self.browser and self.browser.alive()
            if ready and self._run(WINDOW)["back"]:
                self._run(PRESS, "上一步", True)
            if ready or self._reopen(item):
                if not self._press_variant(variant):
                    problem = "這一種已經不在官網的清單上了，按重新整理再看一次。"
                    break
                if self._read_details(last=pause is None):
                    self.kept[(item, variant.raw)] = self.now
                    return
            self.shown = None
            if pause:
                self._rest(pause)
        self._say(self.now._replace(error=problem, done=True))

    def _reopen(self, item):
        """瀏覽器已經換頁或關掉了：重新打開這個裝備的清單。"""
        keep, tell = self.now, self.tell
        self.tell = lambda r: None  # 這段只是準備工作，不用更新畫面
        try:
            return self._open(item, last=False)
        finally:
            self.tell, self.now = tell, keep

    def _press_variant(self, variant):
        """在清單裡找到那一種，點下去，等明細出來。"""
        first = variant.raw.split("\n上架 ")[0]  # 件數和價格可能剛好有變，只比對數值

        def find():
            w = self._run(WINDOW)
            if not w or not w["variants"]:
                return None
            if any(v.split("\n上架 ")[0] == first for v in w["variants"]):
                return True
            if w["more"]:
                self._run(PRESS, "顯示更多", False)
                return None
            return False

        if not self._until(find, 5):
            return False
        self._run(PRESS, first + "\n上架 ", False)
        return self._until(lambda: True if (self._run(WINDOW) or {}).get("days") else None, 6) is not None


if __name__ == "__main__":  # python market.py 道具名稱 …：在終端機查價，開發時用
    import os
    import sys

    from game_eyes import ASSETS, Names

    sys.stdout.reconfigure(encoding="utf-8")
    names = Names.load(ASSETS / "names.json")
    finished = threading.Event()
    began = time.perf_counter()

    def show(r):
        bits = [f"上架 {r.listed}", f"最低 {r.low:,}" if r.low else "", f"賣家 {len(r.offers)}", f"種類 {len(r.variants)}{'+' if r.partial else ''}"]
        bits += [f"{p.days}天 中位 {p.median} 共 {p.trades} 筆" for p in r.past] + [r.note, r.error, "完成" if r.done else ""]
        print(f"{time.perf_counter() - began:5.1f}s ", " | ".join(b for b in bits if b))
        if r.done:
            finished.last = r
            finished.set()

    market = Market(Path(os.environ["LOCALAPPDATA"]) / "maple-price-check" / "browser", show)
    for word in sys.argv[1:]:
        found = [i for i in names.items if i.zh == word] or names.search(word)
        if not found:
            print("找不到", word)
            continue
        print("\n###", found[0].zh, found[0].ko)
        began = time.perf_counter()
        finished.clear()
        market.ask(found[0])
        finished.wait(60)
        for o in finished.last.offers[:4]:
            print("      ", o)
        for v in finished.last.variants[:3]:
            print("      ", v._replace(raw="…"))
        if finished.last.variants:
            finished.clear()
            began = time.perf_counter()
            market.ask_variant(finished.last, finished.last.variants[-1])
            finished.wait(60)
            print("       最貴的那種：", finished.last.variant and finished.last.variant._replace(raw="…"), finished.last.offers[:2], finished.last.past)
    market.close()

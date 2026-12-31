"""查官網交易所的價格。

只查使用者當下要看的：一樣道具，或一類裝備裡符合條件的。用背景的瀏覽器打開官網的交易所頁面，讀畫面上的字。
官網不讓程式直接問它的資料介面（/api/），所以這裡只開一般的網頁，也不會自己一直查。
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlencode

from browser import Browser, BrowserError
from game_eyes import Item
from gear import ANY, CATS, WHOLE, Filter

SITE = "https://rebirth-maple.com/zh-tw/market"
KEEP = 120  # 秒。同一樣東西剛查過就直接拿出來，不再問官網
IDLE = 180  # 秒。這麼久沒查東西就把背景的瀏覽器關掉，省記憶體
PAUSES = (1.5, 4)  # 秒。官網說載入失敗時，隔這麼久再試；都不行就告訴使用者
PAGES = 5  # 找裝備時最多翻幾頁，一頁 20 樣
LAST_DAYS = {"今日到期": "今天", "明日到期": "明天", "已過期": "過期"}  # 快到期的賣家，官網不寫「剩餘 N 天」
JOBS = ("劍士", "法師", "弓箭手", "盜賊", "海盜", "精靈遊俠", "龍魔導士", "隱月", "幻影俠盜")


class Offer(NamedTuple):
    """一個賣家。price 是每個的價格。"""
    seller: str
    left: str  # 還會上架多久，例如「5 天」「今天」
    count: int
    price: int


class Past(NamedTuple):
    """最近幾天的成交行情。沒有成交時 trades 是 0，官網沒給時是 None，這兩種其他欄都是 None。"""
    days: int
    trades: int | None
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
    part: str = ""  # 哪一類裝備，例如「耳環」。不是裝備就是空的
    only: Filter = ANY  # 這份清單是照什麼條件跟官網要的

    def days(self, n):
        return next((p for p in self.past if p.days == n), None)


class Gear(NamedTuple):
    """找裝備時的一列。job 是空的代表誰都能穿。"""
    item: Item
    level: int
    job: str
    count: int  # 符合條件的有幾件
    low: int
    high: int


class Found(NamedTuple):
    """不指定名稱、照條件找到的裝備。"""
    part: str  # 分類的中文
    only: Filter
    when: float = 0.0
    gears: tuple = ()
    more: bool = False  # 後面還有，沒有全部看
    note: str = ""
    error: str = ""
    done: bool = False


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


def read_part(text):
    """清單上的一列是哪一類裝備，例如「耳環」。不是裝備就是空的。"""
    kinds = [x.strip() for x in text.split("\n") if x.strip()][1:3]
    if not kinds or kinds[0] not in WHOLE:  # 商城的造型也有「手套」「披風」，要看前面那個
        return ""
    return kinds[-1] if kinds[-1] in CATS else kinds[0]


def read_gear(ko, text):
    """找裝備時清單上的一列。看不懂就回傳 None。"""
    row = read_row(text)
    if not row:
        return None
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    level = re.search(r"REQ LEV (\d+)", text)
    job = next((x for x in lines[1:] if x.split("·")[0] in JOBS), "")
    return Gear(Item(lines[0], ko), int(level[1]) if level else 0, job, *row)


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
    offers = [Offer(m[1].strip(), LAST_DAYS.get(m[2]) or m[2].removeprefix("剩餘 "), number(m[3]), number(m[4]))
              for m in re.finditer(rf"([^\n]*)\n(剩餘 [^\n]+|{'|'.join(LAST_DAYS)})\n([\d,]+) 個\n([\d,]+)(?=\n|$)", part)]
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


def read_single(text, count, low, high):
    """只有一種數值時，官網直接打開明細，數值寫在最上面。不是裝備就回傳 None。"""
    head = re.split(r"\n\d+ 天\n", text.partition("查看圖鑑資訊\n")[2], maxsplit=1)[0].split("\n")
    if not read_part("\n".join(["名稱", *head])):
        return None
    skip = {*CATS, *WHOLE, "男", "女"}
    options = [x.strip() for x in head if x.strip() and x.strip() not in skip and not x.startswith("REQ ") and x.strip().split("·")[0] not in JOBS]
    return read_variant("\n".join([*options, f"上架 {count:,} 件", f"{low:,}", f"~ {high:,}"])) if options else None


# ---------------------------------------------------------------- 在網頁裡執行的小程式

# 官網會在分男女的裝備名稱後面加上（男）或（女），名單上沒有
SAME = """(s, name) => { s = s.replace(/\\s+/g, ' ').trim(); return s === name || s.replace(/\\((男|女)\\)$/, '') === name; }"""

# 清單上有這個道具：回傳 {row: 那一列的字}；沒有上架：回傳 {none: 網頁上的說明}；沒有符合條件的：{empty: 1}；載入失敗：{fail: 1}；還在載入：null
FIND = """(name) => {
  const same = """ + SAME + """;
  const seen = [...document.querySelectorAll('button')].filter(e => e.offsetParent && same(e.innerText, name));
  if (seen.length) {
    let row = seen[0];
    while (row.parentElement && !/楓幣/.test(row.innerText) && !/上架數|符合條件/.test(row.parentElement.innerText)) row = row.parentElement;
    return {row: row.innerText};
  }
  const all = document.body ? document.body.innerText : '';
  if (all.includes('無法載入資料')) return {fail: 1};
  if (all.includes('沒有符合條件的道具')) return {empty: 1};
  if (all.includes('目前沒有上架商品') && all.includes('最近 90 天的成交行情')) {
    const rest = all.slice(all.indexOf('最近 90 天的成交行情')).split('\\n').slice(1).join('\\n').split('《')[0];
    // 道具名稱底下那行（最近 90 天無成交、或是成交的數字）出現了才算載入完
    return /無成交|\\d/.test(rest.replaceAll(name, '')) ? {none: rest} : null;
  }
  return null;
}"""

# 找裝備的清單：{rows: [[韓文名, 那一列的字], …], page: 第幾頁, more: 有沒有下一頁}。同名的裝備只有圖片上的韓文名分得出來
ROWS = """() => {
  const all = document.body ? document.body.innerText : '';
  if (all.includes('無法載入資料')) return {fail: 1};
  if (all.includes('查詢道具中')) return null;
  const rows = [...document.querySelectorAll('button[aria-label="切換收藏"]')].filter(e => e.offsetParent).map(e => e.parentElement)
    .map(r => [(r.querySelector('img') || {}).alt || '', r.innerText]);
  if (!rows.length) return all.includes('沒有符合條件的道具') ? {rows, page: 1, more: false} : null;
  const next = [...document.querySelectorAll('button[aria-label="下一頁"]')].find(e => e.offsetParent), page = /第 (\\d+) 頁/.exec(all);
  return {rows, page: page ? +page[1] : 1, more: !!next && !next.disabled};
}"""

NEXT_PAGE = """() => {
  const next = [...document.querySelectorAll('button[aria-label="下一頁"]')].find(e => e.offsetParent && !e.disabled);
  if (next) next.click();
  return !!next;
}"""

CLICK_ROW = """(name) => {
  const same = """ + SAME + """;
  const seen = [...document.querySelectorAll('button')].filter(e => e.offsetParent && same(e.innerText, name));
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


def address(item=None, part="", only=ANY):
    """官網交易所的網址。條件要跟分類一起給才有用。"""
    words = {"cat": CATS.get(part) or WHOLE.get(part, ""), "opt": only.opt()} if only != ANY else {}
    if item:
        words.update(q=item.zh, pick=item.ko)
    return f"{SITE}?{urlencode({k: v for k, v in words.items() if v}, quote_via=quote)}"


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
        self.shown = None  # 瀏覽器現在開著哪個裝備、照什麼條件的清單（Item, Filter）
        self.kept = {}
        self.start()

    # ------------------------------------------------------------ 給畫面呼叫

    def ask(self, item, fresh=False):
        """查一樣道具。前一個還沒查完就不管它了。"""
        self._put(("item", item, fresh))

    def narrow(self, item, part, only, fresh=False):
        """同一樣裝備，請官網只列出符合條件的。官網一次最多給 100 種，加了條件才找得齊。"""
        self._put(("item", item, fresh, part, only))

    def find(self, part, only, fresh=False):
        """不指定名稱，找某一類裡符合條件的裝備。"""
        self._put(("find", part, only, fresh))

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
                {"item": self._item, "variant": self._variant, "find": self._find}[want[0]](*want[1:])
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

    def _ready(self):
        """要開新的一頁之前：確定瀏覽器還在。"""
        if not (self.browser and self.browser.alive()):
            self._drop()
            self.browser = Browser(self.folder)
        self.shown = None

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

    def _item(self, item, fresh, part="", only=ANY):
        self._keep((item, only), fresh, Result(item, time.time(), part=part, only=only), self._open)

    def _keep(self, key, fresh, blank, work):
        """剛查過的直接拿出來；不然就查，忙線中就等一下再試，查到了留著。"""
        kept = self.kept.get(key)
        if kept and not fresh and time.time() - kept.when < KEEP:
            self._say(kept)
            return
        self._say(blank)
        for pause in (*PAUSES, None):
            self._ready()
            if work(last=pause is None):
                break
            if pause:
                self._rest(pause)
        self._remember(key)

    def _remember(self, key):
        """查完整的才留著，下次直接拿出來。"""
        if self.now.done and not self.now.error and all(p.trades is not None for p in getattr(self.now, "past", ())):
            self.kept = {k: v for k, v in self.kept.items() if time.time() - v.when < KEEP}
            self.kept[key] = self.now

    def _find(self, part, only, fresh):
        self._keep((part, only), fresh, Found(part, only, time.time()), self._open_list)

    def _open_list(self, last):
        """打開官網的分類清單，一頁一頁讀。載入失敗回傳 False（last 時改成告訴使用者）。"""
        self.browser.open(address(None, self.now.part, self.now.only))
        gears, page, before, korean = [], 1, None, []
        while True:
            def look():
                got = self._run(ROWS)
                if not got or "fail" in got:
                    return got
                if got["page"] != page or got["rows"] == before:
                    return None  # 還是上一頁
                if any(text.split("\n")[0] == ko for ko, text in got["rows"]):  # 名稱先是韓文，馬上會換成中文
                    korean.append(time.monotonic())
                    return got if korean[-1] - korean[0] > 1 else None
                return got

            got = self._until(look, 12)
            if got is None or "fail" in got:
                if gears:  # 前面幾頁已經有了，就先給這些
                    self._say(self.now._replace(more=True, done=True))
                    return True
                if last:
                    self._say(self.now._replace(error="官網沒有回應，請等一下再試。", done=True))
                return False
            gears += [g for g in (read_gear(*row) for row in got["rows"]) if g]
            going = got["more"] and page < PAGES
            self._say(self.now._replace(gears=tuple(sorted(gears, key=lambda g: g.low)), more=got["more"], done=not going))
            if not going:
                return True
            page, before = page + 1, got["rows"]
            self._until(lambda: None, 0.5)  # 不要翻太快
            self._run(NEXT_PAGE)

    def _rest(self, seconds):
        """官網忙線中：等一下再試。官網有說要等多久就照它的。"""
        status, wait, _ = (self.browser and self.browser.refused) or (0, "", "")
        if wait.isdigit():
            seconds = max(seconds, min(int(wait), 30))
        note = self.now.note
        self._say(self.now._replace(note=f"官網忙線中，{seconds:.0f} 秒後再試…" + (f"（{status}）" if status else "")))
        self._until(lambda: None, seconds)
        self._say(self.now._replace(note=note))

    def _open(self, last):
        """打開官網查一次。載入失敗回傳 False（last 時改成告訴使用者）。"""
        item, only = self.now.item, self.now.only
        name = " ".join(item.zh.split())
        self.browser.open(address(item, self.now.part, only))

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
        if "empty" in got:
            self._say(self.now._replace(listed=0, done=True))
            return True
        if "none" in got:
            self._nothing_listed(item, name, got["none"])
            return True

        listed, low, high = read_row(got["row"])
        part = read_part(got["row"])
        self._say(self.now._replace(listed=listed, low=low, high=high, part=part))
        self._run(CLICK_ROW, name)
        window = self._until(self._window, 8)
        if window is None:
            if last:
                self._say(self.now._replace(error="官網的明細打不開，請等一下再試。", done=True))
            return False
        self.shown = item, only
        if window["variants"]:
            self._read_variants()
            self._say(self.now._replace(done=True))
            return True
        single = part and read_single(window["text"], listed, low, high)
        if single:
            self._say(self.now._replace(variants=(single,)))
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
        """這幾種天數的行情，第一種是視窗打開時就在看的。

        官網說「無交易資料」不一定是沒有成交：偶爾會漏掉，換一下天數再換回來就有了；嫌查太快而拒絕時也這樣寫，要等一下再換。
        """
        for days in order:
            if self.now.days(days):
                continue
            for turn in range(3):
                if turn:
                    if self.browser.refused:
                        self._rest(PAUSES[0])
                        self.browser.refused = None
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
                if got and got.trades or turn and not self.browser.refused:
                    break
            if got is None or not got.trades and self.browser.refused:
                got = Past(days, None)
            self._say(self.now._replace(past=(*self.now.past, got)))

    def _variant(self, result, variant):
        item, only = result.item, result.only
        self._say(result._replace(variant=variant, offers=(), past=(), done=False, error="", note="", when=time.time()))
        kept = self.kept.get((item, variant.raw))
        if kept and time.time() - kept.when < KEEP:
            self._say(kept)
            return
        problem = "官網沒有回應，請等一下再試。"
        for pause in (*PAUSES, None):
            ready = self.shown == (item, only) and self.browser and self.browser.alive()
            if ready and self._run(WINDOW)["back"]:
                self._run(PRESS, "上一步", True)
            if ready or self._reopen(result):
                if not self._press_variant(variant):
                    problem = "這一種已經不在官網的清單上了，按重新整理再看一次。"
                    break
                if self._read_details(last=pause is None):
                    self._remember((item, variant.raw))
                    return
            self.shown = None
            if pause:
                self._rest(pause)
        self._say(self.now._replace(error=problem, done=True))

    def _reopen(self, result):
        """瀏覽器已經換頁或關掉了：重新打開這個裝備的清單。"""
        keep, tell = self.now, self.tell
        self.tell = lambda r: None  # 這段只是準備工作，不用更新畫面
        self._ready()
        self.now = Result(result.item, part=result.part, only=result.only)
        try:
            return self._open(last=False)
        finally:
            self.tell, self.now = tell, keep

    def _press_variant(self, variant):
        """在清單裡找到那一種，點下去，等明細出來。"""
        first = variant.raw.split("\n上架 ")[0]  # 件數和價格可能剛好有變，只比對數值

        def find():
            w = self._run(WINDOW)
            if w and w["days"] and not w["variants"] and not w["back"]:  # 賣到只剩一種，官網直接打開它的明細
                one = read_single(w["text"], 1, 1, 1)
                return bool(one) and one[:4] == variant[:4]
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
        if self._until(lambda: True if (self._run(WINDOW) or {}).get("days") else None, 6) is None:
            return False
        self._run(PRESS, "30 天", True)  # 官網會停在上一種最後看的天數
        return True


if __name__ == "__main__":  # 在終端機查價，自己用的
    # python market.py 道具名稱 …          每一樣都查
    # python market.py 刀劍耳環 DEX%=9 罕見  這一樣裡符合條件的
    # python market.py 鞋子 DEX%=9          這一類裡符合條件的（分類名稱見 gear.CATS）
    import os
    import sys

    from game_eyes import ASSETS, Names
    from gear import CODES, GRADES, POTENTIAL, STAT

    sys.stdout.reconfigure(encoding="utf-8")
    names, finished = Names.load(ASSETS / "names.json"), threading.Event()

    def show(r):
        if r.done:
            finished.last = r
            finished.set()

    def wait(ask, *args):
        finished.clear()
        began = time.perf_counter()
        ask(*args)
        if not finished.wait(90):
            sys.exit("太久沒有回應")
        r = finished.last
        print(f"（{time.perf_counter() - began:.1f} 秒）{r.note}{r.error}")
        return r

    def show_variants(r):
        print(f"{r.item.zh} 上架 {r.listed} 件，最低 {r.low or 0:,}" + (f"　條件：{r.only.say()}" if r.only != ANY else "") + ("　（只有最新的 100 種）" if r.partial else ""))
        for v in r.variants:
            print(f"  {v.low:>15,} ×{v.count}  可升級 {v.slots}  {' '.join(v.stats)}  {v.grade} {' '.join(v.potential)}")
        for p in r.past:
            print(f"  {p.days} 天中位數 {p.median or 0:,}，{p.trades} 筆" if p.trades is not None else f"  {p.days} 天的行情官網沒給")
        for o in r.offers[:8]:
            print(f"  {o.price:>15,} ×{o.count}  {o.seller}  {o.left}")

    only, words = ANY, []
    for word in sys.argv[1:]:
        kind, _, n = word.partition("=")
        if word in GRADES:
            only = only._replace(grade=word)
        elif n:
            where = STAT if kind.startswith(STAT) else POTENTIAL  # 「能力DEX=20」是裝備本身的
            kind = kind.removeprefix(STAT)
            if kind not in CODES[where]:
                sys.exit(f"沒有「{kind}」，可以用的：{'、'.join(CODES[where])}")
            only = only.put((where, kind), int(n))
        else:
            words.append(word)

    market = Market(Path(os.environ["LOCALAPPDATA"]) / "maple-price-check" / "terminal", show)
    for word in words:
        if word in CATS:
            found = wait(market.find, word, only)
            print(f"{word}　條件：{only.say()}　{len(found.gears)} 樣" + ("（後面還有）" if found.more else ""))
            for g in found.gears:
                print(f"  {g.low:>15,} ×{g.count:<3} {g.item.zh}  Lv {g.level} {g.job}")
            continue
        item = next((i for i in names.items if i.zh == word), None) or next(iter(names.search(word)), None)
        if not item:
            print("找不到", word)
            continue
        r = wait(market.ask, item)
        show_variants(wait(market.narrow, item, r.part, only) if only != ANY and r.part else r)
    market.close()

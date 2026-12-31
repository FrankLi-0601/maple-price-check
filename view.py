"""價格的畫面：跳出來的小視窗、查價和找裝備的分頁共用。"""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from gear import ANY, GRADES, MAIN, POTENTIAL, STAT, amount, counts, kinds, ladder, lines, short, total
import cute
from look import C

HARD = "\u00a0"  # 不會在這裡換行的空格
GAP = HARD + " "  # 兩項能力中間，放不下時從這裡換行
STOPPED = "這裡還沒查完就改查別的了，按「重新整理」再查一次。"


def money(n):
    """4500000 →「450 萬」，655555555 →「6.56 億」，一萬以下不用縮寫。"""
    if n < 10_000:
        return ""
    unit, name = (1e8, "億") if n >= 99_995_000 else (1e4, "萬")  # 99,999,999 要寫 1 億，不是 10,000 萬
    x = n / unit
    text = f"{x:,.0f}" if x >= 100 else f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{text} {name}"


def stop(r):
    """一次只能查一樣，還沒查完的就停在這裡。"""
    return r if r is None or r.done else r._replace(done=True, error=STOPPED)


def odd_ones(offers):
    """前面幾個明顯比後面便宜太多的，通常是標錯或只剩零頭，回傳有幾個。"""
    prices = [o.price for o in offers]
    for k in range(min(3, len(prices) - 1)):
        if prices[k] * 2 < prices[k + 1]:
            return k + 1
    return 0


class PriceView(ttk.Frame):
    """顯示一個 market.Result、一份 market.Found，或一段說明加上幾個可以點的道具名稱。

    act 是按下連結時要做的事：{"variant", "back", "again", "site", "pick", "type", "narrow", "find", "gear"}，
    還有 "drawn"：自己重畫之後，高度可能變了。
    """

    def __init__(self, master, act, width=430, lines=24):
        super().__init__(master)
        self.act, self.most = act, lines and lines + 3 * C.cute  # 圓片比較高，多給一點
        k = self.scale = self.winfo_fpixels("1i") / 96
        base = tkfont.Font(family=C.font, size=10)
        self.text = t = tk.Text(self, font=base, wrap="word", bd=0, highlightthickness=0, padx=round(16 * k) if lines else 0, pady=round(12 * k), cursor="arrow",
                                bg=C.card, fg=C.ink, width=round(width * k / base.measure("0")), height=3, spacing1=round(2 * k), spacing3=round(2 * k))
        self.bar = ttk.Scrollbar(self, command=t.yview)
        t.configure(yscrollcommand=self._scrolled)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        t.grid(row=0, column=0, sticky="nsew")
        t.bindtags((str(t), str(self), "all"))  # 只拿來顯示，不用能打字和反白
        t.bind("<MouseWheel>", lambda e: t.yview_scroll(-e.delta // 40, "units"))
        t.tag_configure("title", font=(C.font, 13, "bold"), rmargin=round((92 if C.cute and lines else 24) * k))  # 不要壓到右上角的 ✕ 和小貓
        t.tag_configure("big", font=(C.font, 19, "bold"), foreground=C.price)
        t.tag_configure("aside", rmargin=round((92 if C.cute and lines else 24) * k))
        t.tag_configure("price", foreground=C.price)
        t.tag_configure("up", foreground=C.up)
        t.tag_configure("down", foreground=C.down)
        t.tag_configure("bold", font=(C.font, 10, "bold"))
        t.tag_configure("gray", foreground=C.soft)
        t.tag_configure("red", foreground=C.bad)
        t.tag_configure("small", font=(C.font, 9), foreground=C.soft)
        t.tag_configure("link", foreground=C.link)
        t.tag_configure("hot", foreground=C.accent, font=(C.font, 10, "bold"))
        t.tag_configure("space", font=(C.font, -round(5 * k)), spacing1=0, spacing3=0)
        t.tag_configure("rule", font=(C.font, -1), background=C.line, spacing1=0, spacing3=0)
        for grade, colour in C.grades.items():
            t.tag_configure(f"grade-{grade}", foreground=colour, font=(C.font, 10, "bold"))
        px = lambda *stops: [x if isinstance(x, str) else round(x * k) for x in stops]  # noqa: E731
        t.tag_configure("offers", tabs=px(100, "right", 112, 212, "right", 226, 400, "right"))
        t.tag_configure("variants", tabs=px(100, "right", 110, 198, "right", 208), lmargin2=round(34 * k))
        t.tag_configure("indent", lmargin1=round(34 * k), lmargin2=round(34 * k))
        t.tag_configure("gears", tabs=px(100, "right", 110, 176, 420, "right"))
        t.tag_configure("past", tabs=px(56, 236))
        t.tag_configure("chips", tabs=px(36), lmargin2=round(36 * k), spacing1=round(3 * k), spacing2=round(5 * k), spacing3=round(3 * k))
        for name, back, front in (("chip", C.chip, C.ink), ("chip-on", C.accent, C.on), ("chip-off", C.card, C.off)):
            t.tag_configure(name, background=back, foreground=front, lmargincolor=C.card)  # 換行時左邊的空白不要跟著上色
        self.base, self.room = base, round((width - 208 - 22) * k)  # 第一行後面還放得下多寬的字
        # 所有連結共用一個處理，不要每次重畫都新增一批，開久了才不會越來越占記憶體
        t.bind("<Button-1>", lambda e: self._press(e.x, e.y))
        t.bind("<Motion>", lambda e: self._hover(self._link_at(e.x, e.y)))
        t.bind("<Leave>", lambda e: self._hover(None))
        self.moved = None  # 捲動時要告訴誰
        self.does, self.over = {}, None  # 連結的名字 → 要做的事；滑鼠現在在哪個連結上
        self.pills = {}  # 可愛外觀的圓片，畫過的留著重用
        self.wide = False  # 要不要列出比較少用的條件
        self.job = ""  # 找裝備時只看哪個職業能穿的
        self.start(None)

    def start(self, r, others=(), hint="", came=None):
        """開始看一樣新的東西，先清掉上一樣的價格。

        r 是還沒有內容的 Result 或 Found；others 是「不是這個？」要列的道具；came 是從哪一份找裝備的清單點進來的。
        """
        self.pills.clear()  # 上一樣東西的圓片不留，開久了才不會越來越占記憶體
        self.now = r if r is not None and hasattr(r, "item") else None
        self.list = r if r is not None and self.now is None else stop(came)  # 找裝備的清單
        self.sets = {}  # 跟官網要過的每一份裝備清單：條件 → Result
        self.picks = self.now.only if self.now else ANY  # 使用者選的條件
        self.waiting = self.now.only if self.now else None  # 正在跟官網要哪一份
        self.detail = self.looking = None  # 正在看哪一種數值的賣家：（查到的東西, 點了哪一種）
        self.others, self.hint = others, hint
        self.shown, self.places = None, {}  # 現在這份內容是什麼；每一份看到哪裡了
        if r is not None:
            self.draw()

    @property
    def good(self):
        """現在畫面上是不是價格（不是說明或錯誤）。"""
        r = self.now or self.list
        return r is not None and not r.error

    def show(self, r):
        """market 查到一點就會傳來一次。"""
        if self.now is None or self.now.item != r.item:
            return  # 已經在看別的了
        if r.variant:
            if r.variant != self.looking:
                return  # 已經回到清單了
            self.detail = r
        else:
            self.sets[r.only] = r
            if r.done and self.waiting == r.only:
                self.waiting = None
            if r.only == ANY or self.now.only != ANY:  # 整樣裝備的價格寫在最上面，不要被篩過的蓋掉
                self.now = r
        self.draw()

    def found(self, f):
        """找裝備的清單又多了一點。"""
        if self.now is None and self.list and (self.list.part, self.list.only) == (f.part, f.only):
            self.list = f
            self.draw()

    def back(self):
        """從賣家回到清單，或從一樣裝備回到找到的那些。不用再問官網。"""
        self.waiting = None  # 還沒查完的已經不查了
        if self.detail:
            self.detail = self.looking = None
        else:
            self.now = None
        self.draw(back=True)
        if self.now:
            self._ensure()

    def stopped(self):
        """別的畫面開始查東西，這裡就不會再收到消息了。"""
        self.now, self.list, self.detail, self.waiting = stop(self.now), stop(self.list), stop(self.detail), None
        self.sets = {only: stop(s) for only, s in self.sets.items()}
        if self.now or self.list:
            self.draw()

    def _look(self, r, v):
        """看一種數值的賣家。"""
        self.looking = v
        self.act["variant"](r, v)

    def again(self, r):
        """重新整理現在這一份。條件留著，其他份也不用重問。"""
        if not r.variant:
            blank = r._replace(when=time.time(), listed=None, low=None, high=None, offers=(), past=(), variants=(), partial=False, note="", error="", done=False)
            if r.only == ANY:
                self.sets.clear()
            self.sets.pop(r.only, None)
            if r.only == self.now.only:
                self.now = blank
            self.waiting = r.only
            self.redraw()
        self.act["again"](r)

    def redraw(self):
        self.draw()
        self.act["drawn"]()

    # ------------------------------------------------------------ 寫字

    def _put(self, *parts):
        """一段一段寫：字串，或（字串, 樣式...）。"""
        for p in parts:
            s, *tags = (p,) if isinstance(p, str) else p
            self.text.insert("end", s, tuple(tags))

    def _link(self, label, do, *tags):
        name = f"link{len(self.does)}"
        self.does[name] = do
        self.text.insert("end", label, ("link", name, *tags))

    def _chip(self, label, do, on=False, off=False):
        """一顆可以點的條件。on 是選了，off 是選了也不會有東西。"""
        name = f"chip{len(self.does)}"
        if not off:
            self.does[name] = do
        if C.cute:
            if (label, on, off) not in self.pills:
                fill, ink, edge = (C.accent, C.on, C.accent) if on else (C.card, C.off, C.line) if off else (C.chip, C.ink, C.edge)
                self.pills[label, on, off] = cute.photo(self, cute.pill(label, round(12.5 * self.scale), fill, ink, edge, self.scale))
            at = self.text.index("end-1c")
            self.text.image_create("end", image=self.pills[label, on, off], padx=round(2 * self.scale), pady=round(1 * self.scale), name=label)
            for tag in ("chips", *(() if off else (name,))):
                self.text.tag_add(tag, at)
            return
        text = f"{HARD}{label}{HARD}".replace(" ", HARD)
        self.text.insert("end", text, ("chips", "chip-on" if on else "chip-off" if off else "chip", *(() if off else (name,))))
        self.text.insert("end", " ", ("chips",))

    def _link_at(self, x, y):
        return next((n for n in self.text.tag_names(f"@{x},{y}") if n in self.does), None)

    def _press(self, x, y):
        name = self._link_at(x, y)
        if name:
            self.does[name]()

    def _hover(self, name):
        if name == self.over:
            return
        if self.over in self.does and self.over.startswith("row"):
            self.text.tag_configure(self.over, background="")
        if name and name.startswith("row"):  # 清單的整列都可以點，標出來
            self.text.tag_configure(name, background=C.hover)
        self.text.configure(cursor="hand2" if name else "arrow")
        self.over = name

    def _rule(self):
        self._put(("\n", "space"), ("\n", "rule"), ("\n", "space"))

    def _start(self, key, back=False):
        if self.shown is not None:
            self.places[self.shown] = self.text.yview()[0]
        at = self.places.get(key, 0) if back or key == self.shown else 0
        self.shown = key
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        if self.does:
            self.text.tag_delete(*self.does)
        self.does, self.over = {}, None
        self.text.configure(cursor="arrow")
        return at

    def _finish(self, at=0):
        t = self.text
        if t.get("end-2c") == "\n":
            t.delete("end-2c")
        t.configure(state="disabled")
        self.fit()
        t.yview_moveto(at)

    def fit(self):
        """高度跟著內容走，最多 most 行。要在視窗排好之後才量得準。"""
        t = self.text
        if not self.most:
            return
        t.update_idletasks()
        size = t.count("1.0", "end", "update", "ypixels")
        size = size[0] if isinstance(size, tuple) else size or 0
        line = self.base.metrics("linespace") + 2 * round(2 * self.scale)
        t.configure(height=max(2, min(self.most, -(-size // line))))

    def _scrolled(self, first, last):
        """內容放得下就不用捲軸。"""
        self.bar.set(first, last)
        if self.moved:
            self.moved(float(first))
        if float(first) <= 0 and float(last) >= 1:
            self.bar.grid_remove()
        else:
            self.bar.grid(row=0, column=1, sticky="ns")

    # ------------------------------------------------------------ 說明和選項

    def message(self, title, body="", choices=(), typed=""):
        """一段話，下面列出可以點的道具。"""
        self.start(None)
        self._start(("message", title, body))
        self._put((title + "\n", "bold", "aside"))
        if body:
            self._put((body + "\n", "gray", "aside"))
        self._choices(choices)
        if typed is not None:
            self._link("自己打字找", lambda: self.act["type"](typed))
        self._finish()

    def _choices(self, items):
        names = [i.zh for i in items]
        for item in items:
            label = item.zh + (f"（{item.ko}）" if names.count(item.zh) > 1 else "")  # 中文同名的要看韓文才分得出來
            self._link(label + "\n", lambda i=item: self.act["pick"](i))

    # ------------------------------------------------------------ 價格

    def draw(self, back=False):
        if self.now is None:
            self._draw_list(back)
        elif self.detail:
            self._draw_detail()
        else:
            self._draw_item(back)

    def _title(self, r):
        if self.list and not r.variant:
            self._link("← 回到找到的裝備\n", self.act["back"])
        self._put((r.item.zh, "title"), "  ")
        self._link("官網", lambda: self.act["site"](r.item, r.part, self.picks), "small")
        self._put("\n")
        if self.hint:
            self._put((self.hint + "\n", "small"))

    def _draw_item(self, back):
        r, (source, _) = self.now, self._source()
        at = self._start((r.item, self.picks), back)
        self._title(r)
        self._head(r)
        if r.error:
            self._put((r.error + "\n", "red"))
        elif r.note:
            self._put((r.note + "\n", "gray"))
        if source:
            self._gear(source)
        else:
            self._past(r)
            self._offers(r)
        if self.waiting is not None and (source is None or self.picks == self.waiting == ANY):
            self._put(("查詢中…\n", "gray"))
        self._foot(source or r)
        self._finish(at)

    def _draw_detail(self):
        r = self.detail
        at = self._start((r.item, r.variant.raw))
        self._title(r)
        self._link("← 回到清單\n", self.act["back"])
        self._one(r.variant)
        self._put(("最低 ", "gray", "aside"), (f"{r.variant.low:,}", "big"), (f"  {money(r.variant.low)}" if money(r.variant.low) else "", "price"),
                  (f"　上架 {r.variant.count:,} 件\n", "gray"))
        if r.error:
            self._put((r.error + "\n", "red"))
        elif r.note:
            self._put((r.note + "\n", "gray"))
        self._past(r, r.variant)
        self._offers(r, r.variant.count)
        if not r.done:
            self._put(("查詢中…\n", "gray"))
        self._foot(r)
        self._finish(at)

    def _head(self, r):
        if r.listed == 0:
            self._put(("沒有符合條件的\n" if r.only != ANY else "現在沒有人在賣\n", "bold"))
        elif r.low is not None:
            odd = odd_ones(r.offers)
            low = r.offers[odd].price if odd else r.low  # 有人標錯價時，寫行情用得上的那個
            self._put(("最低 ", "gray", "aside"), (f"{low:,}", "big"), (f"  {money(low)}" if money(low) else "", "price"),
                      (f"　{'符合條件的' if r.only != ANY else '上架'} {r.listed:,} 件\n", "gray"))
            if odd:
                self._put((f"另外有 {odd} 個特別便宜的（{r.low:,} 起），通常是標錯或只剩零頭。\n", "small"))

    def _past(self, r, variant=None):
        rows = sorted(r.past, key=lambda p: p.days)
        if not rows:
            return
        self._rule()
        if variant:  # 官網的行情是照潛能等級分的，不是照數值
            what = f"潛能同樣是「{variant.grade}」" if variant.grade else "同樣沒有潛能"
            self._put((f"成交行情（{what}的都算，數值不一定一樣）\n", "small"))
        for p in rows:
            self._put((f"{p.days} 天\t", "past", "bold"))
            if p.trades:
                self._put((f"中位數 {p.median:,}", "past"), (f" {money(p.median)}" if money(p.median) else "", "past", "gray"),
                          (f"　{p.trades:,} 筆", "past", "gray"))
                if p.change:
                    up = not p.change.startswith("-")
                    self._put((f"　{'▲' if up else '▼'}{p.change.lstrip('+-')}", "past", "up" if up else "down"))
                self._put("\n")
            else:
                self._put(("沒有成交\n" if p.trades == 0 else "官網太忙，沒有拿到，等一下再重新整理\n", "past", "gray"))

    def _offers(self, r, count=None):
        if not r.offers:
            return
        self._rule()
        self._put(("\t每個\t\t數量\t賣家\t剩下\n", "offers", "small"))
        odd = odd_ones(r.offers)
        for k, o in enumerate(r.offers):
            tone = ("gray",) if k < odd else ()
            self._put((f"\t{o.price:,}\t", "offers", *(tone or ("bold",))), (f"{money(o.price)}\t{o.count:,}\t", "offers", "gray"),
                      (f"{o.seller[:9]}\t", "offers", *tone), (f"{o.left}\n", "offers", "gray"))
        if (r.listed or 0 if count is None else count) > len(r.offers):
            self._put((f"只列最便宜的 {len(r.offers)} 筆，全部的在官網。\n", "small"))

    # ------------------------------------------------------------ 裝備

    def _known(self, picks):
        """這些條件要的裝備全部都在裡面的清單。官網還沒給過，或只給了一部分，就是 None。"""
        whole = [s for only, s in self.sets.items() if picks.within(only) and s.done and not s.partial and not s.error
                 and (s.variants or only != ANY and s.listed == 0)]
        return min(whole, key=lambda s: len(s.variants), default=None)

    def _source(self):
        """現在的條件該用哪一份清單：(Result, 是不是齊全)。沒有就是 (None, False)。"""
        if whole := self._known(self.picks):
            return whole, True
        some = [s for only, s in self.sets.items() if s.variants and self.picks.within(only)]
        return max(reversed(some), key=lambda s: sum(map(self.picks.fits, s.variants)), default=None), False

    def _choose(self, picks):
        """換條件。"""
        self.picks = picks
        self._ensure()
        self.redraw()

    def _ensure(self):
        """手上的清單不齊，就請官網照現在的條件找。"""
        ask = self.picks.askable()
        if self._known(self.picks) or self.waiting == ask:
            return
        known = self.sets.get(ask)
        if known and known.done and not known.error or ask != ANY and not self.now.part:
            return  # 已經問過了（符合的超過 100 種），或官網沒辦法照條件找
        self.waiting = ask
        self.act["narrow"](self.now, ask)

    def _gear(self, r):
        """裝備的清單：上面是條件，下面是符合的每一種。"""
        fits = [v for v in r.variants if self.picks.fits(v)]
        whole = self._source()[1]
        everything = self.sets.get(ANY)
        if self.picks != ANY or everything is None or len(everything.variants) > 1:
            self._rule()
            self._filters(r, everything or r, whole)
        single = len(r.variants) == 1 and fits  # 只有一種時官網直接給賣家和行情，不用再點
        if not single or self.picks != ANY:
            self._rule()
            self._summary(r, fits, whole)
        if single:
            self._one(fits[0])
            self._past(r, fits[0])
            self._offers(r)
            return
        if fits:
            self._put(("點一種看賣家和成交行情\n", "small"))
        for v in fits:
            self._variant_row(r, v)

    def _summary(self, r, fits, whole):
        """符合幾種、最便宜多少。"""
        ask = self.picks.askable()
        if self.picks == ANY:
            if r.partial:
                self._put(("官網一次只給最新上架的 100 種。點上面的條件，就會到官網找出全部符合的。\n", "small"))
        elif not whole and self.waiting is not None:
            self._put(("正在官網找全部符合的…" + ("先列出已經看到的" if fits else "") + "\n", "gray"))
        else:
            low = min((v.low for v in fits), default=0)
            self._put((f"{self.picks.say()}：{len(fits)} 種" + (f"，最低 {money(low) or f'{low:,}'}" if fits else "") + "　", "bold"))
            self._link("清除條件", lambda: self._choose(ANY), "small")
            self._put("\n")
            if (asked := self.sets.get(ask)) and asked.error:
                self._put((f"{asked.error}下面只有最新上架的 100 種裡符合的。\n", "red"))
            elif not whole and (ask == ANY or not r.part):
                self._put(("官網沒辦法照這個條件找，這裡只看了最新上架的 100 種。\n", "small"))
            elif not whole:
                self._put(("符合的太多，官網只給最新上架的 100 種。再加條件就找得齊。\n", "small"))

    def _filters(self, r, everything, whole):
        """一排一排的條件。everything 是用來列出有哪些種類的，r 是現在正在看的。"""
        picks, pool = self.picks, (*everything.variants, *(r.variants if r is not everything else ()))

        def chip(label, new, on):
            known = not on and self._known(new)  # 確定選了也不會有東西的，變灰
            self._chip(label, lambda: self._choose(new), on, bool(known) and not any(map(new.fits, known.variants)))

        grades = [g for g in GRADES if any((v.grade or GRADES[0]) == g for v in pool)]
        if len(grades) > 1 or picks.grade:
            self._put(("等級\t", "chips", "small"))
            for g in grades:
                chip(g, picks._replace(grade="" if g == picks.grade else g), g == picks.grade)
            self._put("\n")
        found = kinds(pool, POTENTIAL)
        usual = [k for k in found if k[1] in MAIN] or found
        rest = [k for k in found if k not in usual]
        shown = usual + [k for k in rest if self.wide or picks.has(k)]
        if shown:
            self._put(("潛能\t", "chips", "small"))
            for k in shown:
                chip(k[1], picks.put(k, 0 if picks.has(k) else 1), picks.has(k))
            self._put("\n")
        stats = kinds(everything.variants, STAT)
        slots = sorted({v.slots for v in pool if v.slots is not None}, reverse=True)
        if self.wide or any(picks.has(k) for k in stats):
            self._put(("能力\t", "chips", "small"))
            for k in stats:
                if self.wide or picks.has(k):
                    chip(k[1], picks.put(k, 0 if picks.has(k) else 1), picks.has(k))
            self._put("\n")
        if len(slots) > 1 and self.wide or picks.slots is not None:
            self._put(("升級\t", "chips", "small"))
            for n in slots:
                chip(f"還能 {n} 次", picks._replace(slots=None if n == picks.slots else n), n == picks.slots)
            self._put("\n")
        for kind, least in picks.least:
            self._steps(r, kind, least, whole)
        if rest or stats or len(slots) > 1:
            self._put(("\t", "chips"))
            self._link("收起來" if self.wide else "更多條件（裝備能力、可升級次數…）", self._widen, "small")
            self._put("\n")

    def _steps(self, r, kind, least, whole):
        """這個條件要「至少多少」，每一階寫出最低價。"""
        known = self._known(self.picks.put(kind, 1))  # 有這一條的全部都在手上，才知道最少的是多少
        steps = ladder((known or r).variants, kind, self.picks)
        if not known and self.waiting is not None or known and len(steps) < 2:
            return
        now = max((n for n, _ in steps if n <= least), default=steps[0][0] if known else 1)
        priced = known or whole
        self._put((f"{kind[1]} {'加起來' if kind[0] == POTENTIAL else ''}至少" + ("　（後面是最低價）" if priced else "") + "\n", "chips", "small"), ("\t", "chips"))
        if not known:
            self._chip("有就好", lambda: self._choose(self.picks.put(kind, 1)), now == 1)
        for n, low in steps:
            label = f"{n}{'%' if kind[1].endswith('%') else ''}" + (f"  {money(low) or f'{low:,}'}" if priced else "")
            self._chip(label, lambda n=n: self._choose(self.picks.put(kind, n)), n == now)
        self._put("\n")

    def _widen(self):
        self.wide = not self.wide
        self.redraw()

    @staticmethod
    def _slots(v):
        return "" if v.slots is None else f"可升級{HARD}{v.slots}{HARD}次{GAP}"

    def _words(self, v, where, *tags):
        """能力或潛能的每一行，符合條件的標出來。"""
        for k, line in enumerate(lines(v, where)):
            hot = any(kind[0] == where and counts(line, kind) for kind, _ in self.picks.least)
            self._put((GAP if k else "", *tags), (short(line).replace(" ", HARD), *tags, *(("hot",) if hot else ())))

    def _one(self, v):
        """一種數值，寫在最上面的樣子。"""
        self._put(self._slots(v))
        self._words(v, STAT)
        self._put("\n")
        if v.grade:
            self._put((f"潛能 {v.grade}{GAP}", f"grade-{v.grade}"))
            self._words(v, POTENTIAL)
            self._put("\n")

    def _variant_row(self, r, v):
        name = f"row{len(self.does)}"
        self.does[name] = lambda: self._look(r, v)
        row = (name, "variants")
        self._put((f"\t{v.low:,}\t", *row, "bold"), (f"{money(v.low)}\t×{v.count}\t", *row, "gray"))
        sums = "　".join(amount(k, total(v, k)) for k, _ in self.picks.least if total(v, k) > 1)  # 選了條件：加起來多少寫在最前面
        plain = self._slots(v) + GAP.join(map(short, v.stats))
        one_line = not sums and self.base.measure(plain) <= self.room  # 數值少的跟價格寫同一行
        if sums:
            self._put((sums, *row, "hot"))
        else:
            self._put((self._slots(v), *row))
        if one_line:
            self._words(v, STAT, *row)
        self._put(("\n", *row))
        if not one_line:
            self._put((self._slots(v) if sums else "", *row, "indent"))
            self._words(v, STAT, *row, "indent")
            self._put(("\n", *row, "indent"))
        if v.grade:
            self._put((v.grade + GAP, *row, "indent", f"grade-{v.grade}"))
            self._words(v, POTENTIAL, *row, "indent")
            self._put(("\n", *row, "indent"))
        if v.grade or not one_line:
            self._put(("\n", "space"))  # 一種占好幾行時，中間空一點才分得開

    # ------------------------------------------------------------ 找裝備

    def _draw_list(self, back=False):
        f = self.list
        jobs = [j for j in dict.fromkeys(g.job for g in f.gears) if j]
        job = self.job if any(self.job in j.split("·") for j in jobs) else ""
        at = self._start((f.part, f.only, job), back)
        self._put((f"{f.part}：{f.only.say()}", "title"), "  ")
        self._link("官網", lambda: self.act["site"](None, f.part, f.only), "small")
        self._put("\n")
        if f.error:
            self._put((f.error + "\n", "red"))
        elif f.note:
            self._put((f.note + "\n", "gray"))
        gears = [g for g in f.gears if not job or not g.job or job in g.job.split("·")]
        if len(jobs) > 1:
            self._put(("職業\t", "chips", "small"))
            for j in ["", *dict.fromkeys(x for j in jobs for x in j.split("·"))]:
                self._chip(j or "全部", lambda j=j: self._only_job(j), j == job)
            self._put("\n")
        if gears:
            self._put((f"{len(gears)} 樣裝備，共 {sum(g.count for g in gears):,} 件符合。點一樣看每一種的數值\n", "small"))
        elif f.done and not f.error:
            self._put(("現在沒有人在賣符合的，把條件放寬一點試試\n", "bold"))
        for g in gears:
            name = f"row{len(self.does)}"
            self.does[name] = lambda g=g: self.act["gear"](g, f)
            row = (name, "gears")
            self._put((f"\t{g.low:,}\t", *row, "bold"), (f"{money(g.low)}\t", *row, "gray"), (g.item.zh, *row),
                      (f"　{f'Lv {g.level} ' if g.level else ''}{g.job}", *row, "gray"), (f"\t{g.count} 件\n", *row, "gray"))
        if f.more and f.done:
            self._put((f"官網的清單不是照價格排的，這裡只看了前 {len(f.gears)} 樣，後面可能有更便宜的。條件加多一點，或改找小一點的分類。\n", "small"))
        if not f.done:
            self._put(("查詢中…\n", "gray"))
        self._rule()
        self._put((time.strftime("%H:%M", time.localtime(f.when)) + " 查的　", "small"))
        if f.done:
            self._link("重新整理", lambda: self.act["find"](f.part, f.only, True), "small")
        self._finish(at)

    def _only_job(self, job):
        self.job = job
        self.redraw()

    # ------------------------------------------------------------ 最下面

    def _foot(self, r):
        self._rule()
        self._put((time.strftime("%H:%M", time.localtime(r.when)) + " 查的　", "small"))
        if r.done:
            self._link("重新整理", lambda: self.again(r), "small")
            self._put("　")
        if r.done and r.part and not self.detail and self.picks.askable() != ANY:
            self._link(f"其他{r.part.removeprefix('所有')}也找", lambda: self.act["find"](r.part, self.picks.askable(), False), "small")
            self._put("　")
        if self.others and not self.detail:
            self._put(("不是這個？ ", "small"))
            names = [i.zh for i in self.others]
            for item in self.others:
                label = item.zh + (f"（{item.ko}）" if item.zh == r.item.zh or names.count(item.zh) > 1 else "")
                self._link(label, lambda i=item: self.act["pick"](i), "small")
                self._put("　")
            self._link("自己打字找", lambda: self.act["type"](""), "small")

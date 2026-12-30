"""價格的畫面：跳出來的小視窗和主視窗共用。"""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

FONT = "Microsoft JhengHei UI"
RED, GREEN, GRAY, BLUE = "#c62828", "#2e7d32", "#757575", "#1565c0"
HOVER, LINE = "#e8f0fe", "#dddddd"
GRADE = {"特殊": "#1976d2", "稀有": "#7b1fa2", "罕見": "#b8860b"}
SHORT = (("魔法防禦力", "魔防"), ("物理防禦力", "物防"), ("魔法攻擊力", "魔攻"), ("攻擊力", "攻擊"), ("命中率", "命中"),
         ("迴避率", "迴避"), ("移動速度", "移速"), ("強化寶石", "寶石"))


def money(n):
    """4500000 →「450 萬」，655555555 →「6.56 億」，一萬以下不用縮寫。"""
    if n < 10_000:
        return ""
    unit, name = (1e8, "億") if n >= 99_995_000 else (1e4, "萬")  # 99,999,999 要寫 1 億，不是 10,000 萬
    x = n / unit
    text = f"{x:,.0f}" if x >= 100 else f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{text} {name}"


def brief(lines):
    out = "　".join(lines)
    for a, b in SHORT:
        out = out.replace(a, b)
    return out


def odd_ones(offers):
    """前面幾個明顯比後面便宜太多的，通常是標錯或只剩零頭，回傳有幾個。"""
    prices = [o.price for o in offers]
    for k in range(min(3, len(prices) - 1)):
        if prices[k] * 2 < prices[k + 1]:
            return k + 1
    return 0


class PriceView(ttk.Frame):
    """顯示一個 market.Result，或一段說明加上幾個可以點的道具名稱。

    act 是按下連結時要做的事：{"variant", "back", "again", "site", "pick", "type"}。
    """

    def __init__(self, master, act, width=430, lines=24):
        super().__init__(master)
        self.act, self.most = act, lines
        k = self.scale = self.winfo_fpixels("1i") / 96
        base = tkfont.Font(family=FONT, size=10)
        self.text = t = tk.Text(self, font=base, wrap="word", bd=0, highlightthickness=0, padx=round(12 * k), pady=round(8 * k), cursor="arrow",
                                bg="white", fg="#222222", width=round(width * k / base.measure("0")), height=3, spacing1=2, spacing3=2)
        self.bar = ttk.Scrollbar(self, command=t.yview)
        t.configure(yscrollcommand=self._scrolled)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        t.grid(row=0, column=0, sticky="nsew")
        t.bindtags((str(t), str(self), "all"))  # 只拿來顯示，不用能打字和反白
        t.bind("<MouseWheel>", lambda e: t.yview_scroll(-e.delta // 40, "units"))
        t.tag_configure("title", font=(FONT, 12, "bold"))
        t.tag_configure("big", font=(FONT, 16, "bold"), foreground=RED)
        t.tag_configure("bold", font=(FONT, 10, "bold"))
        t.tag_configure("gray", foreground=GRAY)
        t.tag_configure("red", foreground=RED)
        t.tag_configure("small", font=(FONT, 9), foreground=GRAY)
        t.tag_configure("link", foreground=BLUE)
        t.tag_configure("rule", font=(FONT, 2), background=LINE, spacing1=0, spacing3=0)
        for grade, colour in GRADE.items():
            t.tag_configure(f"grade-{grade}", foreground=colour)
        px = lambda *stops: [x if isinstance(x, str) else round(x * k) for x in stops]  # noqa: E731
        t.tag_configure("offers", tabs=px(100, "right", 112, 212, "right", 226, 400, "right"))
        t.tag_configure("variants", tabs=px(100, "right", 112, 208, "right", 222), lmargin2=round(34 * k))
        t.tag_configure("indent", lmargin1=round(34 * k), lmargin2=round(34 * k))
        self.base, self.room = base, round((width - 222 - 14) * k)  # 第一行後面還放得下多寬的字
        t.tag_configure("past", tabs=px(56, 236))
        # 所有連結共用一個處理，不要每次重畫都新增一批，開久了才不會越來越占記憶體
        t.bind("<Button-1>", lambda e: self._press(e.x, e.y))
        t.bind("<Motion>", lambda e: self._hover(self._link_at(e.x, e.y)))
        t.bind("<Leave>", lambda e: self._hover(None))
        self.does, self.over = {}, None  # 連結的名字 → 要做的事；滑鼠現在在哪個連結上
        self.filter = None  # 裝備只看哪種潛能等級，None 是全部
        self.now = None
        self.shown = None  # 現在這份內容是哪一樣道具的哪一種數值，用來決定要不要回到最上面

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
        if name and name.startswith("row"):  # 裝備清單的整列都可以點，標出來
            self.text.tag_configure(name, background=HOVER)
        self.text.configure(cursor="hand2" if name else "arrow")
        self.over = name

    def _rule(self):
        self._put(("\n", "rule"))

    def _start(self, key):
        at = self.text.yview()[0] if key == self.shown else 0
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
        line = self.base.metrics("linespace") + 4
        t.configure(height=max(2, min(self.most, -(-size // line))))

    def _scrolled(self, first, last):
        """內容放得下就不用捲軸。"""
        self.bar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.bar.grid_remove()
        else:
            self.bar.grid(row=0, column=1, sticky="ns")

    # ------------------------------------------------------------ 說明和選項

    def message(self, title, body="", choices=(), typed=""):
        """一段話，下面列出可以點的道具。"""
        self.now = None
        self._start(("message", title, body))
        self._put((title + "\n", "bold"))
        if body:
            self._put((body + "\n", "gray"))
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

    def show(self, r, others=(), hint=""):
        """r 是 market.Result；others 是「不是這個？」要列的道具。"""
        if self.now is None or self.now.item != r.item:
            self.filter = None
        self.now, self.others, self.hint = r, others, hint
        at = self._start((r.item, r.variant and r.variant.raw))
        self._put((r.item.zh, "title"), "  ")
        self._link("官網", lambda: self.act["site"](r.item), "small")
        self._put("\n")
        if hint:
            self._put((hint + "\n", "small"))
        if r.variant:
            self._variant_head(r)
        else:
            self._head(r)
        if r.error:
            self._put((r.error + "\n", "red"))
        elif r.note:
            self._put((r.note + "\n", "gray"))
        self._past(r)
        if r.variants and not r.variant:
            self._variants(r)
        elif r.offers:
            self._offers(r)
        if not r.done:
            self._put(("查詢中…\n", "gray"))
        self._foot(r)
        self._finish(at)

    def _head(self, r):
        if r.listed == 0:
            self._put(("現在沒有人在賣\n", "bold"))
        elif r.low is not None:
            odd = odd_ones(r.offers)
            low = r.offers[odd].price if odd else r.low  # 有人標錯價時，寫行情用得上的那個
            self._put(("最低 ", "gray"), (f"{low:,}", "big"), (f"  {money(low)}" if money(low) else "", "red"), (f"　上架 {r.listed:,} 件\n", "gray"))
            if odd:
                self._put((f"另外有 {odd} 個特別便宜的（{r.low:,} 起），通常是標錯或只剩零頭。\n", "small"))

    def _variant_head(self, r):
        v = r.variant
        self._link("← 回到清單\n", self.act["back"])
        self._put((self._slots(v) + brief(v.stats) + "\n",))
        if v.grade:
            self._put((f"潛能 {v.grade}　", f"grade-{v.grade}"), brief(v.potential) + "\n")
        self._put(("最低 ", "gray"), (f"{v.low:,}", "big"), (f"  {money(v.low)}" if money(v.low) else "", "red"), (f"　上架 {v.count:,} 件\n", "gray"))

    def _past(self, r):
        rows = sorted(r.past, key=lambda p: p.days)
        if not rows:
            return
        self._rule()
        if r.variant:  # 官網的行情是照潛能等級分的，不是照數值
            what = f"潛能同樣是「{r.variant.grade}」" if r.variant.grade else "同樣沒有潛能"
            self._put((f"成交行情（{what}的都算，數值不一定一樣）\n", "small"))
        for p in rows:
            self._put((f"{p.days} 天\t", "past", "bold"))
            if p.trades:
                self._put((f"中位數 {p.median:,}", "past"), (f" {money(p.median)}" if money(p.median) else "", "past", "gray"),
                          (f"　{p.trades:,} 筆", "past", "gray"))
                if p.change:
                    up = not p.change.startswith("-")
                    self._put((f"　{'▲' if up else '▼'}{p.change.lstrip('+-')}", "past", "gray"))
                self._put("\n")
            else:
                self._put(("沒有成交\n", "past", "gray"))

    def _offers(self, r):
        self._rule()
        self._put(("\t每個\t\t數量\t賣家\t剩下\n", "offers", "small"))
        odd = odd_ones(r.offers)
        for k, o in enumerate(r.offers):
            tone = ("gray",) if k < odd else ()
            self._put((f"\t{o.price:,}\t", "offers", *(tone or ("bold",))), (f"{money(o.price)}\t{o.count:,}\t", "offers", "gray"),
                      (f"{o.seller[:9]}\t", "offers", *tone), (f"{o.left}\n", "offers", "gray"))
        total = r.variant.count if r.variant else r.listed or 0
        if total > len(r.offers):
            self._put((f"只列最便宜的 {len(r.offers)} 筆，全部的在官網。\n", "small"))

    @staticmethod
    def _slots(v):
        return "" if v.slots is None else f"可升級 {v.slots} 次　"

    def _variants(self, r):
        self._rule()
        grades = {g: sum((v.grade or "無潛能") == g for v in r.variants) for g in ("無潛能", *GRADE)}
        grades = {g: n for g, n in grades.items() if n}
        if len(grades) > 1:
            for name, n in {"全部": len(r.variants), **grades}.items():
                on = name == (self.filter or "全部")
                self._link(f"{name} {n}", lambda g=name: self._only(g), *(("bold",) if on else ()))
                self._put("　")
            self._put("\n")
        self._put(("點一種看賣家和成交行情\n", "small"))
        for v in r.variants:
            if self.filter and (v.grade or "無潛能") != self.filter:
                continue
            self._variant_row(r, v)
        if r.partial:
            self._put(("種類太多時，官網只給最新上架的 100 種，更早上架的不在這裡。\n", "small"))

    def _variant_row(self, r, v):
        name = f"row{len(self.does)}"
        self.does[name] = lambda: self.act["variant"](r, v)
        row = (name, "variants")
        slots, stats = self._slots(v), brief(v.stats)
        short = self.base.measure(slots + stats) <= self.room  # 數值少的跟價格寫同一行
        self._put((f"\t{v.low:,}\t", *row, "bold"), (f"{money(v.low)}\t×{v.count}\t", *row, "gray"), (slots + (stats if short else "") + "\n", *row))
        if not short:
            self._put((stats + "\n", *row, "indent"))
        if v.grade:
            self._put((f"{v.grade}　", *row, "indent", f"grade-{v.grade}"), (brief(v.potential) + "\n", *row, "indent"))

    def _only(self, grade):
        self.filter = None if grade == "全部" else grade
        self.shown = None  # 換了內容，回到最上面
        self.show(self.now, self.others, self.hint)

    def _foot(self, r):
        self._rule()
        self._put((time.strftime("%H:%M", time.localtime(r.when)) + " 查的　", "small"))
        if r.done:
            self._link("重新整理", lambda: self.act["again"](r), "small")
            self._put("　")
        if self.others:
            self._put(("不是這個？ ", "small"))
            names = [i.zh for i in self.others]
            for item in self.others:
                label = item.zh + (f"（{item.ko}）" if item.zh == r.item.zh or names.count(item.zh) > 1 else "")
                self._link(label, lambda i=item: self.act["pick"](i), "small")
                self._put("　")
            self._link("自己打字找", lambda: self.act["type"](""), "small")

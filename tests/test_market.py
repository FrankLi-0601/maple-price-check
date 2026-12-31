"""讀官網的字、查價的流程。用存下來的文字和假的網頁測，不會連到官網。"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from _path import SAMPLES
import market as m
from game_eyes import Item
from gear import ANY, POTENTIAL, Filter

BOOK = Item("[技能書]無雙劍舞 20", "[마스터리북] 브랜디쉬 20")
SHOES = Item("紅色阿爾納鞋", "레드 아르나슈즈")
DEX = ANY.put((POTENTIAL, "DEX%"), 9)
TWO_KINDS = ("可升級次數 5\n魔法防禦力+65\n上架 4 件\n250,000\n~ 555,555", "可升級次數 5\n魔法防禦力+71\n潛能 罕見\nDEX+9%\n上架 1 件\n288,888\n楓幣")
# 只有一種數值時，官網的視窗最上面
ONE_KIND = "紅色阿爾納鞋\n查看圖鑑資訊\n防具\n鞋子\n男\nREQ LEV 100\nREQ STR 300\n弓箭手\n可升級次數 5\n魔法防禦力+71\n潛能 罕見\nDEX+9%\n7 天\n30 天\n90 天\n"


def text(name):
    return (SAMPLES / f"{name}.txt").read_text("utf-8")


class Reading(unittest.TestCase):
    def test_row(self):
        self.assertEqual(m.read_row("[技能書]無雙劍舞 20\n消耗\n14\n66,666\n楓幣\n99,999,999\n楓幣"), (14, 66666, 99999999))
        self.assertEqual(m.read_row("刀劍耳環\n飾品\n耳環\nREQ LEV 100\n287\n250,000\n楓幣\n55,555,555,555\n555億 5,555萬楓幣"), (287, 250000, 55555555555))
        self.assertIsNone(m.read_row("刀劍耳環\n飾品\n耳環\nREQ LEV 100"))
        self.assertIsNone(m.read_row(""))

    def test_offers(self):
        total, offers = m.read_offers(text("stack"))
        self.assertEqual((total, len(offers)), (1369, 8))
        self.assertEqual(offers[0], m.Offer("Seller1", "6 天", 196, 12000))
        self.assertEqual(offers[-1].seller, "賣家4Ab")
        self.assertEqual(m.read_offers(text("gear_loading")), (None, []))  # 還在「查詢商品中」

    def test_offers_about_to_end(self):
        """快到期的賣家官網寫法不一樣，不能漏掉，常常就是最便宜的那個。"""
        rows = "".join(f"{n[0]}\n{n}\n{left}\n1 個\n{price}\n楓幣\n" for n, left, price in
                       (("甲甲", "今日到期", "8,000"), ("乙", "明日到期", "8,001"), ("丙", "已過期", "8,002"), ("丁", "剩餘 7 天", "8,003")))
        total, offers = m.read_offers("目前商品\n4 件\n賣家\n數量\n價格\n" + rows)
        self.assertEqual((total, [(o.seller, o.left, o.price) for o in offers]),
                         (4, [("甲甲", "今天", 8000), ("乙", "明天", 8001), ("丙", "過期", 8002), ("丁", "7 天", 8003)]))

    def test_past(self):
        p = m.read_past(text("stack"), 30)
        self.assertEqual((p.trades, p.pieces, p.median, p.mean, p.low, p.high, p.change), (167666, 31880308, 12000, 8939214, 1, 35000000000, "-8.3%"))
        self.assertIsNone(m.read_past(text("stack"), 7))  # 還沒按 7 天
        self.assertEqual(m.read_past("行情走勢\n7 天內無交易資料\n7 天中位數\n—", 7), m.Past(7, 0))
        self.assertIsNone(m.read_past("行情走勢\n7 天中位數\n—", 7))  # 標籤比數字早出來，還不能算讀到

    def test_variant(self):
        v = m.read_variant("可升級次數 0\nSTR+4\n強化寶石+3\n加工完成\n潛能 稀有\nDEX+6%\nINT+10\n上架 1 件\n555,555,555\n5億 5,555萬楓幣")
        self.assertEqual(v[:7], (0, ("STR+4", "強化寶石+3", "加工完成"), "稀有", ("DEX+6%", "INT+10"), 1, 555555555, 555555555))
        v = m.read_variant("可升級次數 5\n魔法防禦力+65\n上架 1,204 件\n250,000\n~ 555,555")
        self.assertEqual((v.grade, v.count, v.low, v.high), ("", 1204, 250000, 555555))
        self.assertIsNone(m.read_variant("顯示更多 88 項"))

    def test_only_one_kind(self):
        v = m.read_single(ONE_KIND + details(30, 5, ()), 1, 288888, 288888)
        self.assertEqual(v[:7], (5, ("魔法防禦力+71",), "罕見", ("DEX+9%",), 1, 288888, 288888))
        self.assertIsNone(m.read_single(text("stack"), 1, 5, 5))  # 不是裝備

    def test_found_gear(self):
        row = "黑色公爵靴\n防具\n鞋子\nREQ LEV 100\n海盜\n12\n200,000,000\n2億楓幣\n3,000,000,000\n30億楓幣"
        self.assertEqual(m.read_gear("블랙", row), m.Gear(Item("黑色公爵靴", "블랙"), 100, "海盜", 12, 200000000, 3000000000))
        self.assertEqual(m.read_gear("소드", "刀劍耳環\n飾品\n耳環\nREQ LEV 100\n5\n1,000\n楓幣").job, "")
        self.assertIsNone(m.read_gear("소드", "刀劍耳環\n飾品\n耳環"))
        self.assertEqual([m.read_part(x) for x in (row, "狐狸珠\n裝備\nREQ LEV 10", "手套\n造型\n手套", "楓葉\n其他", "")], ["鞋子", "裝備", "", "", ""])

    def test_address(self):
        self.assertEqual(m.address(Item("鞋", "신발")), m.SITE + "?q=%E9%9E%8B&pick=%EC%8B%A0%EB%B0%9C")
        self.assertEqual(m.address(Item("鞋", "신발"), "鞋子", DEX), m.SITE + "?cat=Shoes&opt=20102%3A9%3A&q=%E9%9E%8B&pick=%EC%8B%A0%EB%B0%9C")
        self.assertEqual(m.address(None, "所有武器", Filter("罕見")), m.SITE + "?cat=WEAPON&opt=20301%3A3%3A3")

    def test_unlisted(self):
        self.assertEqual(m.read_unlisted("\n楓葉\n其他\n最近 90 天無成交\n", "楓葉", "단풍잎"), ("最近 90 天無成交", False))
        self.assertEqual(m.read_unlisted("\n永恆斷蚺斧\n武器\n短劍\n350,000,0003億 5,000萬楓幣\n12月27日 成交\n", "永恆斷蚺斧", "x"),
                         ("上次成交 350,000,000（12月27日）", True))
        both = "透明道具(투명 아이템)\n其他\n900楓幣\n1月2日 成交\n透明道具(투명아이템)\n其他\n最近 90 天無成交"
        self.assertEqual(m.read_unlisted(both, "透明道具", "투명 아이템"), ("上次成交 900（1月2日）", True))
        self.assertEqual(m.read_unlisted(both, "透明道具", "투명아이템"), ("最近 90 天無成交", False))


def details(days, trades, offers, total=None):
    """假的明細視窗。"""
    lines = [f"{days} 天漲跌幅", "+1.0%"] if trades else [f"{days} 天內無交易資料"]
    for name, value in (("交易量", trades), ("中位數", 500 + days), ("最低", 1), ("交易數量", trades), ("平均值", 600), ("最高", 900)):
        lines += [f"{days} 天{name}", f"{value:,}" if trades else "—", "楓幣"]
    lines += ["目前商品", f"{len(offers) if total is None else total} 件", "賣家", "數量", "價格"]
    for name, count, price in offers:
        lines += [name[0], name, "剩餘 5 天", f"{count} 個", f"{price:,}", "楓幣"]
    return "\n".join(lines + ([] if offers else ["目前沒有上架商品。"]))


class Page:
    """假的瀏覽器和官網。"""
    made = []

    def __init__(self, folder):
        Page.made.append(self)
        self.refused, self.days, self.at, self.opened, self.closed, self.pressed, self.page = None, 30, "list", 0, False, [], 1

    row = "14\n66,666\n楓幣\n99,999\n楓幣"
    part = "消耗"
    head = ""  # 只有一種數值的裝備，明細最上面的字
    empty = False  # 沒有符合條件的
    pages = ()  # 找裝備的每一頁，裡面是 (韓文名, 那一列的字)
    korean = 0  # 前面幾次看到的名稱還是韓文
    missing = 0  # 說有、但打不開的頁數
    blocked = {}  # 幾天的行情 → 前面幾次會被拒絕
    fails = 0  # 前面幾次打開會說載入失敗
    variants = ()
    offers = (("甲", 1, 66666), ("乙", 2, 70000))
    trades = {7: 12, 30: 50, 90: 99}
    none = None

    def alive(self):
        return not self.closed

    def close(self):
        self.closed = True

    def open(self, url):
        self.opened += 1
        self.url, self.at, self.refused, self.days, self.page = url, "list", None, 30, 1

    def run(self, script, *args):
        if script is m.FIND:
            if self.opened <= type(self).fails:
                self.refused = (429, "0", "x")
                return {"fail": 1}
            return {"empty": 1} if self.empty else {"none": self.none} if self.none else {"row": f"{args[0]}\n{self.part}\n{self.row}"}
        if script is m.ROWS:
            if self.opened <= type(self).fails or self.page > len(self.pages) > 0:
                return {"fail": 1}
            self.korean -= 1
            rows = [[ko, f"{ko if self.korean >= 0 else zh}\n{rest}"] for ko, zh, rest in (self.pages[self.page - 1] if self.pages else ())]
            return {"rows": rows, "page": self.page, "more": self.page < len(self.pages) + self.missing}
        if script is m.NEXT_PAGE:
            self.page += 1
            return True
        if script in (m.CLICK_ROW, m.CLICK_PAST):
            self.at = "variants" if self.variants else "details"
            self.days = 90 if script is m.CLICK_PAST else 30
            return True
        if script is m.WINDOW:
            if self.at == "list":
                return None
            if self.at == "variants":
                return {"text": "選項超過 100 種，僅顯示部分", "days": False, "variants": list(self.variants), "more": False, "back": False}
            trades = 0 if self.refused else self.trades[self.days]
            return {"text": self.head + details(self.days, trades, self.offers), "days": True, "variants": [], "more": False, "back": bool(self.variants)}
        if script is m.PRESS:
            self.pressed.append(args[0])
            if args[0].endswith(" 天"):
                self.days = int(args[0].split()[0])
                if self.blocked.get(self.days, 0) > 0:
                    self.blocked[self.days] -= 1
                    self.refused = (429, "0", "x")
            elif args[0] == "上一步":
                self.at = "variants"
            elif args[0].endswith("\n上架 "):
                self.at = "details"
            return True
        raise AssertionError("沒看過的程式")


class Flow(unittest.TestCase):
    def setUp(self):
        self.kind = type("OnePage", (Page,), {})  # 每個測試改自己的，不影響別的
        Page.made.clear()
        self.got, self.done = [], threading.Event()
        for target, value in (("Browser", self.kind), ("PAUSES", (0.05, 0.05))):
            p = mock.patch.object(m, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.market = m.Market(Path(tempfile.gettempdir()), self.tell)
        self.addCleanup(self.market.close)

    def tell(self, r):
        self.got.append(r)
        if r.done:
            self.done.set()

    def wait(self):
        self.assertTrue(self.done.wait(15), self.got[-1:])
        self.done.clear()
        return self.got[-1]

    def test_lowest_price_comes_first(self):
        self.market.ask(BOOK)
        r = self.wait()
        self.assertEqual((r.listed, r.low, r.error), (2, 66666, ""))
        self.assertEqual([o.price for o in r.offers], [66666, 70000])
        self.assertEqual([(p.days, p.trades, p.median) for p in r.past], [(30, 50, 530), (7, 12, 507)])
        early = next(x for x in self.got if x.low)
        self.assertEqual((early.low, early.offers, early.done), (66666, (), False))

    def test_same_item_again_does_not_ask_the_site(self):
        self.market.ask(BOOK)
        first = self.wait()
        self.market.ask(BOOK)
        self.assertEqual(self.wait(), first)
        self.assertEqual(Page.made[0].opened, 1)
        self.market.ask(BOOK, fresh=True)
        self.wait()
        self.assertEqual(Page.made[0].opened, 2)

    def test_site_is_busy(self):
        self.kind.fails = 2
        self.market.ask(BOOK)
        r = self.wait()
        self.assertEqual((r.low, r.error, r.note), (66666, "", ""))
        self.assertTrue(any("官網忙線中" in x.note and "429" in x.note for x in self.got))

    def test_site_stays_busy(self):
        self.kind.fails = 99
        self.market.ask(BOOK)
        self.assertIn("官網沒有回應", self.wait().error)
        self.assertEqual(Page.made[0].opened, 3)  # 試三次就好，不要一直問
        self.kind.fails = 0  # 失敗的結果不能留著
        self.market.ask(BOOK)
        self.assertEqual(self.wait().error, "")

    def test_no_sales_this_week(self):
        self.kind.trades = {7: 0, 30: 50, 90: 99}
        self.market.ask(BOOK)
        r = self.wait()
        self.assertEqual((r.days(30).trades, r.days(7).trades), (50, 0))
        self.assertIn("30 天", Page.made[0].pressed)  # 換一下天數再換回來，確定不是官網沒載入

    def test_too_fast_is_not_no_sales(self):
        """官網嫌太快而拒絕時，網頁也是寫「無交易資料」，不能說成沒有成交。"""
        self.kind.blocked = {7: 1}
        self.market.ask(BOOK)
        r = self.wait()
        self.assertEqual((r.days(7).trades, r.days(30).trades, r.note), (12, 50, ""))
        self.assertTrue(any("429" in x.note and x.offers for x in self.got))  # 等的時候，價格和賣家照樣看得到
        self.kind.blocked = {7: 99}
        self.market.ask(SHOES)
        self.assertIsNone(self.wait().days(7).trades)
        self.kind.blocked = {}
        self.market.ask(SHOES)  # 沒拿齊的不要留著
        self.assertEqual(self.wait().days(7).trades, 12)

    def test_nobody_sells(self):
        self.kind.none, self.kind.offers = "\n[技能書]無雙劍舞 20\n消耗\n350,000楓幣\n12月27日 成交\n", ()
        self.market.ask(BOOK)
        r = self.wait()
        self.assertEqual((r.listed, r.note), (0, "上次成交 350,000（12月27日）"))
        self.assertEqual([p.days for p in r.past], [90, 30])

    def test_gear(self):
        self.kind.variants = TWO_KINDS
        self.kind.offers = (("丙", 1, 288888),)
        self.market.ask(SHOES)
        r = self.wait()
        self.assertEqual(([v.low for v in r.variants], r.partial, r.offers), ([250000, 288888], True, ()))
        for turn in range(2):  # 看完一種可以再看另一種，不用重新打開網頁
            began = time.monotonic()
            self.market.ask_variant(r, r.variants[1 - turn])
            one = self.wait()
            self.assertLess(time.monotonic() - began, 1.5)  # 第二種一打開是停在 7 天，不能等它自己變回 30 天
            self.assertEqual((one.variant, one.offers[0].seller, [p.days for p in one.past]), (r.variants[1 - turn], "丙", [30, 7]))
        self.assertEqual(Page.made[0].opened, 1)
        self.assertIn("上一步", Page.made[0].pressed)

    def test_gear_after_the_browser_was_closed(self):
        self.kind.variants = ("可升級次數 5\n魔法防禦力+65\n上架 4 件\n250,000\n~ 555,555",)
        self.market.ask(SHOES)
        r = self.wait()
        Page.made[0].closed = True
        self.market.ask_variant(r, r.variants[0])
        self.assertEqual(self.wait().error, "")
        self.assertEqual(len(Page.made), 2)

    def test_variant_sold_out(self):
        self.kind.variants = ("可升級次數 5\n魔法防禦力+65\n上架 4 件\n250,000\n~ 555,555",)
        self.market.ask(SHOES)
        r = self.wait()
        self.market.ask_variant(r, r.variants[0]._replace(raw="可升級次數 5\n魔法防禦力+99\n上架 1 件\n1"))
        self.assertIn("已經不在", self.wait().error)

    def test_narrow(self):
        """照條件跟官網要的清單，跟整樣裝備的分開記，看賣家時也要回到對的那一份。"""
        self.kind.variants, self.kind.part = TWO_KINDS, "防具\n鞋子\nREQ LEV 100"
        self.market.ask(SHOES)
        everything = self.wait()
        self.assertEqual((everything.part, everything.only), ("鞋子", ANY))
        self.market.narrow(SHOES, "鞋子", DEX)
        some, page = self.wait(), Page.made[0]
        self.assertEqual((some.only, some.part, page.opened), (DEX, "鞋子", 2))
        self.assertIn("cat=Shoes&opt=20102%3A9%3A", page.url)
        self.market.ask_variant(some, some.variants[1])
        self.assertEqual((self.wait().only, page.opened), (DEX, 2))
        self.market.ask_variant(everything, everything.variants[0])
        self.assertEqual((self.wait().error, page.opened), ("", 3))
        self.assertNotIn("opt=", page.url)
        for ask in (lambda: self.market.ask(SHOES), lambda: self.market.narrow(SHOES, "鞋子", DEX)):  # 剛查過的都不用再問
            ask()
            self.wait()
        self.assertEqual(page.opened, 3)

    def test_nothing_fits(self):
        self.kind.empty = True
        self.market.narrow(SHOES, "鞋子", DEX)
        r = self.wait()
        self.assertEqual((r.listed, r.variants, r.error), (0, (), ""))

    def test_gear_with_one_kind_left(self):
        """只有一種數值時，官網直接給賣家和行情。"""
        self.kind.part, self.kind.head = "防具\n鞋子\nREQ LEV 100", ONE_KIND
        self.market.ask(SHOES)
        r = self.wait()
        self.assertEqual((r.variants[0].potential, r.offers[0].seller, r.days(30).median), (("DEX+9%",), "甲", 530))

    def test_the_others_were_sold(self):
        self.kind.variants, self.kind.part = TWO_KINDS, "防具\n鞋子\nREQ LEV 100"
        self.market.ask(SHOES)
        r = self.wait()
        self.kind.variants, self.kind.head = (), ONE_KIND
        Page.made[0].closed = True
        self.market.ask_variant(r, r.variants[1])
        one = self.wait()
        self.assertEqual((one.error, one.variant, one.offers[0].seller), ("", r.variants[1], "甲"))
        Page.made[1].closed = True
        self.market.ask_variant(r, r.variants[0])  # 剩下的不是這一種
        self.assertIn("已經不在", self.wait().error)

    def test_find(self):
        row = "防具\n鞋子\nREQ LEV 100\n弓箭手\n3\n{}\n楓幣"
        self.kind.pages = ((("가", "甲鞋", row.format("900")), ("나", "乙鞋", row.format("500"))), (("다", "丙鞋", row.format("700")),))
        self.kind.korean = 3  # 一開始是韓文，等它換成中文
        self.market.find("鞋子", DEX)
        f = self.wait()
        self.assertEqual(([(g.item.zh, g.low) for g in f.gears], f.more, f.error), ([("乙鞋", 500), ("丙鞋", 700), ("甲鞋", 900)], False, ""))
        self.assertEqual(self.got[1].gears[0].item, Item("乙鞋", "나"))  # 第一頁先給，不用等全部
        self.assertIn("?cat=Shoes&opt=20102%3A9%3A", Page.made[0].url)
        self.market.find("鞋子", DEX)
        self.assertEqual((self.wait(), Page.made[0].opened), (f, 1))

    def test_find_stops_somewhere(self):
        self.kind.pages = tuple((("가", f"鞋{n}", f"防具\n鞋子\n3\n{n}\n楓幣"),) for n in range(1, 9))
        with mock.patch.object(m, "PAGES", 2):
            self.market.find("所有防具", DEX)
            f = self.wait()
        self.assertEqual((len(f.gears), f.more), (2, True))

    def test_find_when_a_page_fails(self):
        self.kind.pages, self.kind.missing = ((("가", "甲鞋", "防具\n鞋子\n3\n500\n楓幣"),),), 1
        self.market.find("鞋子", DEX)
        f = self.wait()
        self.assertEqual((len(f.gears), f.more, f.error), (1, True, ""))  # 前面有的還是給
        self.kind.fails = 99
        self.market.find("披風", DEX)
        f = self.wait()
        self.assertEqual((f.gears, f.part), ((), "披風"))
        self.assertIn("官網沒有回應", f.error)

    def test_find_nothing(self):
        self.market.find("鞋子", DEX)
        f = self.wait()
        self.assertEqual((f.gears, f.more, f.error), ((), False, ""))

    def test_changing_my_mind(self):
        """第一個還沒查完就改查第二個：第一個之後的結果都不要出現。"""
        self.kind.fails = 1
        with mock.patch.object(m, "PAUSES", (3, 3)):
            self.market.ask(BOOK)
            while not any("忙線" in x.note for x in self.got):
                time.sleep(0.01)
            began = time.monotonic()
            self.market.ask(SHOES)
            self.assertEqual(self.wait().item, SHOES)
        self.assertLess(time.monotonic() - began, 2)

    def test_page_changed(self):
        """官網改版、讀不懂：說清楚，而且之後還能再查。"""
        with mock.patch.object(m, "read_row", side_effect=ValueError):
            self.market.ask(BOOK)
            self.assertIn("改版", self.wait().error)
        self.market.ask(BOOK)
        self.assertEqual(self.wait().error, "")

    def test_browser_closes_when_idle(self):
        with mock.patch.object(m, "IDLE", 0.2):
            self.market.ask(BOOK)
            self.wait()
            end = time.monotonic() + 3
            while not Page.made[0].closed and time.monotonic() < end:
                time.sleep(0.02)
        self.assertTrue(Page.made[0].closed)


if __name__ == "__main__":
    unittest.main()

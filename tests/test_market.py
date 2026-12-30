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

BOOK = Item("[技能書]無雙劍舞 20", "[마스터리북] 브랜디쉬 20")
SHOES = Item("紅色阿爾納鞋", "레드 아르나슈즈")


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
        self.refused, self.days, self.at, self.opened, self.closed, self.pressed = None, 30, "list", 0, False, []

    row = "14\n66,666\n楓幣\n99,999\n楓幣"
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
        self.at, self.refused, self.days = "list", None, 30

    def run(self, script, *args):
        if script is m.FIND:
            if self.opened <= type(self).fails:
                self.refused = (429, "0", "x")
                return {"fail": 1}
            return {"none": self.none} if self.none else {"row": f"{args[0]}\n消耗\n{self.row}"}
        if script in (m.CLICK_ROW, m.CLICK_PAST):
            self.at = "variants" if self.variants else "details"
            self.days = 90 if script is m.CLICK_PAST else 30
            return True
        if script is m.WINDOW:
            if self.at == "list":
                return None
            if self.at == "variants":
                return {"text": "選項超過 100 種，僅顯示部分", "days": False, "variants": list(self.variants), "more": False, "back": False}
            return {"text": details(self.days, self.trades[self.days], self.offers), "days": True, "variants": [], "more": False, "back": bool(self.variants)}
        if script is m.PRESS:
            self.pressed.append(args[0])
            if args[0].endswith(" 天"):
                self.days = int(args[0].split()[0])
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

    def test_nobody_sells(self):
        self.kind.none, self.kind.offers = "\n[技能書]無雙劍舞 20\n消耗\n350,000楓幣\n12月27日 成交\n", ()
        self.market.ask(BOOK)
        r = self.wait()
        self.assertEqual((r.listed, r.note), (0, "上次成交 350,000（12月27日）"))
        self.assertEqual([p.days for p in r.past], [90, 30])

    def test_gear(self):
        self.kind.variants = ("可升級次數 5\n魔法防禦力+65\n上架 4 件\n250,000\n~ 555,555", "可升級次數 5\n魔法防禦力+71\n潛能 罕見\nDEX+9%\n上架 1 件\n288,888\n楓幣")
        self.kind.offers = (("丙", 1, 288888),)
        self.market.ask(SHOES)
        r = self.wait()
        self.assertEqual(([v.low for v in r.variants], r.partial, r.offers), ([250000, 288888], True, ()))
        for turn in range(2):  # 看完一種可以再看另一種，不用重新打開網頁
            self.market.ask_variant(r, r.variants[1 - turn])
            one = self.wait()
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

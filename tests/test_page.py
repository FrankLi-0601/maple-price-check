"""在網頁裡執行的小程式：用背景的瀏覽器打開自己做的假網頁來測，不會連到官網。"""
import tempfile
import time
import unittest
from pathlib import Path

import _path  # noqa: F401
import market as m
from browser import Browser, BrowserError
from gear import ANY

HEAD = """<!doctype html><meta charset="utf-8"><style>button, span, p {display: block; margin: 0}</style><body><h1>交易所</h1><p>最低價</p><p>上架數</p>"""


def row(zh, ko, count, low, part="<span>防具</span><p>鞋子</p>"):
    return f"""<div class="row"><button aria-label="切換收藏"></button><img alt="{ko}"><div><button>{zh}</button>{part}<p>REQ LEV 100</p></div>
        <p>{count}</p><p>{low:,}</p><p>楓幣</p></div>"""


def pager(n, last=False):
    return f"""<p>第 {n} 頁</p><button aria-label="下一頁" {'disabled' if last else ''} onclick="document.title += '翻頁'">›</button>"""


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.folder.cleanup)
        try:
            cls.browser = Browser(Path(cls.folder.name) / "browser")
        except BrowserError as e:
            raise unittest.SkipTest(str(e))
        cls.addClassCleanup(cls.browser.close)

    def show(self, *body):
        file = Path(self.folder.name) / "page.html"
        file.write_text(HEAD + "".join(body), "utf-8")
        self.browser.open(file.as_uri())
        end = time.monotonic() + 5
        while self.browser.run("() => document.readyState") != "complete" and time.monotonic() < end:
            time.sleep(0.02)

    def test_find_a_row(self):
        self.show(row("黑色厄索爾盔甲(女)", "가", 3, 95555555), row("黑色厄索爾裙子(女)", "나", 44, 250000), row("永恆 斷蚺斧", "다", 1, 5))
        for name, want in (("黑色厄索爾裙子", (44, 250000, 250000)), ("黑色厄索爾裙子(女)", (44, 250000, 250000)), ("永恆 斷蚺斧", (1, 5, 5))):  # 名單上的名稱沒有寫男女
            got = self.browser.run(m.FIND, name)
            self.assertEqual((m.read_row(got["row"]), m.read_part(got["row"])), (want, "鞋子"), name)
            self.assertTrue(self.browser.run(m.CLICK_ROW, name))
        self.assertIsNone(self.browser.run(m.FIND, "黑色厄索爾"))  # 只有一部分一樣的不算
        self.assertFalse(self.browser.run(m.CLICK_ROW, "黑色厄索爾"))

    def test_no_rows(self):
        for body, want in (("無法載入資料，請稍後再試。", {"fail": 1}), ("沒有符合條件的道具。", {"empty": 1}), ("查詢道具中", None)):
            self.show(f"<p>{body}</p>")
            self.assertEqual(self.browser.run(m.FIND, "楓葉"), want, body)
        past = "<p>目前沒有上架商品</p><p>最近 90 天的成交行情</p><button>楓葉</button>"
        self.show(past)
        self.assertIsNone(self.browser.run(m.FIND, "楓葉 20"))  # 還沒載入完
        self.show(past, "<p>最近 90 天無成交</p>")
        self.assertEqual(m.read_unlisted(self.browser.run(m.FIND, "楓葉 20")["none"], "楓葉", "단풍잎"), ("最近 90 天無成交", False))
        self.assertTrue(self.browser.run(m.CLICK_PAST, "楓葉", "단풍잎"))

    def test_list_of_gear(self):
        self.show(row("甲鞋", "가", 3, 900), row("乙鞋", "나", 1, 500, "<span>防具</span><p>鞋子</p><p>弓箭手</p>"), pager(1))
        got = self.browser.run(m.ROWS)
        self.assertEqual((got["page"], got["more"]), (1, True))
        self.assertEqual([(g.item, g.count, g.low, g.job) for g in (m.read_gear(*r) for r in got["rows"])],
                         [(m.Item("甲鞋", "가"), 3, 900, ""), (m.Item("乙鞋", "나"), 1, 500, "弓箭手")])
        self.assertTrue(self.browser.run(m.NEXT_PAGE))
        self.assertEqual(self.browser.run("() => document.title"), "翻頁")
        self.show(row("丙鞋", "다", 3, 900), pager(2, last=True))
        got = self.browser.run(m.ROWS)
        self.assertEqual((got["page"], got["more"], self.browser.run(m.NEXT_PAGE)), (2, False, False))
        self.show("<p>沒有符合條件的道具。</p>")
        self.assertEqual(self.browser.run(m.ROWS), {"rows": [], "page": 1, "more": False})
        self.show("<p>查詢道具中</p>", row("甲鞋", "가", 3, 900))
        self.assertIsNone(self.browser.run(m.ROWS))

    def test_window(self):
        self.show(row("甲鞋", "가", 3, 900))
        self.assertIsNone(self.browser.run(m.WINDOW))
        kind = "<button onclick=\"document.title = '按了'\"><span>可升級次數 5</span><span>上架 1 件</span><span>500</span></button>"
        self.show("<div role=dialog><p>甲鞋</p>", kind, "<button>顯示更多 88 項</button></div>")
        w = self.browser.run(m.WINDOW)
        self.assertEqual((w["days"], w["more"], w["back"], [m.read_variant(x).low for x in w["variants"]]), (False, True, False, [500]))
        self.assertTrue(self.browser.run(m.PRESS, "可升級次數 5\n上架 ", False))
        self.assertEqual(self.browser.run("() => document.title"), "按了")
        self.show("<div role=dialog><button>上一步</button><button>7 天</button><button>30 天</button></div>")
        w = self.browser.run(m.WINDOW)
        self.assertEqual((w["days"], w["back"], w["variants"]), (True, True, []))
        self.assertEqual([self.browser.run(m.PRESS, x, True) for x in ("30 天", "30", "90 天")], [True, False, False])

    def test_address(self):
        self.assertTrue(m.address(m.Item("楓葉", "단풍잎"), "", ANY).startswith("https://rebirth-maple.com/"))


if __name__ == "__main__":
    unittest.main()

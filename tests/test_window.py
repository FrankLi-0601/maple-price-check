"""視窗的行為。視窗開在看不見的桌面，不會打擾正在玩的遊戲；不連官網，也不會真的占用快捷鍵。"""
import json
import shutil
import threading
import time
import unittest
from unittest import mock

import _quiet

pc = _quiet.load()

import numpy as np  # noqa: E402

import market as m  # noqa: E402
from game_eyes import Box, Item, Match, Seen  # noqa: E402
from gear import ANY, POTENTIAL, Filter  # noqa: E402

BOOK, BOOK30 = Item("[技能書]無雙劍舞 20", "a"), Item("[技能書]無雙劍舞 30", "b")
OFFERS = tuple(m.Offer("甲", "5 天", 1, p) for p in (100, 66666, 70000))
PAST = (m.Past(30, 50, 50, 530, 600, 1, 900, "+1.0%"), m.Past(7, 0))
DEX = ANY.put((POTENTIAL, "DEX%"), 1)


def kind(low, hp, *potential, grade="罕見"):
    """裝備的一種數值。"""
    return m.Variant(5, (f"HP+{hp}",), grade if potential else "", potential, 1, low, low, f"{low} {hp}")


PLAIN, NINE, HIGH = kind(250000, 29), kind(900000, 30, "DEX+9%", "INT+12"), kind(80000000, 31, "全屬性+6%", "DEX+6%", "DEX+6%")
GEAR = m.Result(Item("刀劍耳環", "c"), time.time(), 9, 250000, 9, variants=(PLAIN, NINE), partial=True, done=True, part="耳環")
SOME = GEAR._replace(listed=2, low=900000, variants=(NINE, HIGH), partial=False, only=DEX)  # 官網照 DEX% 給的
FOUND = m.Found("耳環", DEX, time.time(), (m.Gear(Item("玫瑰耳環", "d"), 90, "弓箭手·盜賊", 3, 700000, 9), m.Gear(GEAR.item, 100, "", 2, 900000, 9),
                                        m.Gear(Item("草莓耳環", "e"), 85, "法師", 1, 999999, 9)), done=True)
IMAGE = np.zeros((50, 50, 3), np.uint8)
RealEyes = pc.Eyes
AREA = (0, 0, 50, 50)


class Window(unittest.TestCase):
    look = "深色"

    def setUp(self):
        pc.SETTINGS.write_text(json.dumps({"look": self.look}), "utf-8")
        shutil.rmtree(pc.PICTURES, ignore_errors=True)
        for name in ("Hotkey", "Eyes", "Market"):
            p = mock.patch.object(pc, name, mock.Mock())
            p.start()
            self.addCleanup(p.stop)
        self.app = pc.App()
        self.app.on_names(pc.eyes.Names.load(pc.eyes.ASSETS / "names.json"))
        self.app.on_hotkey(True)
        self.addCleanup(self.close)
        self.popup, self.market = self.app.popup, self.app.market

    def close(self):
        try:
            self.app.quit()
        except pc.tk.TclError:
            pass

    def text(self, view=None):
        """畫面上的字，畫成圖的條件也算。"""
        t = (view or self.popup.view).text
        return "".join(f" {x.split('#')[0]}  " if kind == "image" else x for kind, x, _ in t.dump("1.0", "end", text=True, image=True)).replace("\u00a0", " ")

    def pill(self, view, label):
        """畫成圖的條件在哪裡。"""
        return next((at for _, x, at in view.text.dump("1.0", "end", image=True) if x.startswith(label)), "")

    def press(self, where=(300, 300), seen=None):
        """按快捷鍵，認字的結果直接給它。"""
        self.app.on_key((where, AREA, IMAGE))
        if seen:
            self.app.on_seen((where, where, AREA, IMAGE, seen))
        self.app.root.update()

    def click(self, view, label):
        """用滑鼠點畫面上寫著 label 的連結。"""
        t = view.text
        self.app.root.update()
        at = t.search(label, "1.0")
        while at and not self.can_click(view, at) and (more := t.search(label, f"{at}+1c", "end")):  # 說明文字裡也可能有一樣的字
            at = more
        at = self.pill(view, label.replace("\u00a0", " ").strip()) or at
        self.assertTrue(at, f"沒有「{label}」：{self.text(view)}")
        t.see(at)
        x, y, w, h = t.bbox(at)
        t.event_generate("<Motion>", x=x + w // 2, y=y + h // 2)
        self.assertEqual(t["cursor"], "hand2", f"「{label}」不能點")
        t.event_generate("<Button-1>", x=x + w // 2, y=y + h // 2)
        self.app.root.update()

    def can_click(self, view, where):
        """where 是位置，或畫面上的字。"""
        at = where if where[0].isdigit() and "." in where else self.pill(view, where.replace("\u00a0", " ").strip()) or view.text.search(where, "1.0")
        return any(n in view.does for n in view.text.tag_names(at))

    def ok(self, *items, cut=False, score=1.0):
        return Seen("ok", "", tuple(Match(i, score) for i in items), Box(10, 10, 200, 200, cut))

    def test_point_and_press(self):
        self.press(seen=self.ok(BOOK, BOOK30))
        self.market.ask.assert_called_once_with(BOOK, False)
        self.assertTrue(self.popup.open)
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100))
        self.assertIn("查詢中", self.text())
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, 9, OFFERS, PAST, done=True))
        s = self.text()
        self.assertIn("最低 66,666  6.67 萬　上架 14 件", s)  # 100 是標錯的，寫後面那個
        self.assertIn("特別便宜的（100 起）", s)
        self.assertIn("中位數 530", s)
        self.assertIn("沒有成交", s)
        self.assertNotIn("查詢中", s)
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, 9, OFFERS, (PAST[0], m.Past(7, None)), done=True))
        self.assertIn("沒有拿到", self.text())
        self.assertNotIn("沒有成交", self.text())

    def test_wrong_guess(self):
        self.press(seen=self.ok(BOOK, BOOK30))
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, done=True))
        self.click(self.popup.view, "[技能書]無雙劍舞 30")
        self.market.ask.assert_called_with(BOOK30, False)

    def test_every_look(self):
        """三種外觀都打得開，選了會記住，記錯的就用預設。"""
        self.assertEqual(pc.DEFAULTS["look"], "可愛")
        for look, back in (("淺色", "#ffffff"), ("可愛", "#fffaf4"), ("深色", "#24272f")):
            self.app.look_box.set(look)
            self.app.change_look()
            self.app.quit()
            self.app = pc.App()
            self.assertEqual((self.app.settings["look"], self.app.view.text["bg"]), (look, back))
        for bad in ('{"look": "紫色"}', '{"look": []}'):
            pc.SETTINGS.write_text(bad, "utf-8")
            self.assertNotIn("look", pc.App.read_settings())

    def test_press_again_closes(self):
        self.press(seen=self.ok(BOOK))
        self.press()  # 滑鼠沒動
        self.assertFalse(self.popup.open)
        self.press(seen=self.ok(BOOK))
        self.assertTrue(self.popup.open)
        self.press((900, 700), Seen("none"))  # 指著空的地方
        self.assertFalse(self.popup.open)
        self.press(seen=self.ok(BOOK))
        w = self.popup.win
        self.press((w.winfo_rootx() + 30, w.winfo_rooty() + 30))  # 指著小視窗
        self.assertFalse(self.popup.open)
        self.assertEqual(self.app.eyes.jobs.put.call_count, 4)

    def test_press_again_after_a_failure_tries_again(self):
        jobs = self.app.eyes.jobs.put
        self.press(seen=Seen("none"))
        self.assertIn("沒有看到道具說明", self.text())
        self.press(seen=self.ok(BOOK))  # 滑鼠沒動，這次說明框出來了
        self.assertEqual((jobs.call_count, self.popup.open), (2, True))
        self.app.on_price(m.Result(BOOK, time.time(), error="連不上官網，請檢查網路。", done=True))
        self.press(seen=self.ok(BOOK))
        self.assertEqual((jobs.call_count, self.market.ask.call_count, self.popup.open), (3, 2, True))

    def test_next_item_is_read_without_the_popup_in_the_way(self):
        jobs = self.app.eyes.jobs.put
        self.press(seen=self.ok(BOOK))
        self.assertEqual(jobs.call_args[0][0][1][0], (300, 300))  # 第一次：用按下去當時的畫面
        self.press((420, 300))
        self.assertFalse(self.popup.open)  # 先收起來，才重抓
        self.assertIsNone(jobs.call_args[0][0][1])
        self.app.on_seen(((420, 300), (421, 300), AREA, IMAGE, self.ok(BOOK30)))
        self.assertTrue(self.popup.open)
        self.press((421, 300))  # 滑鼠沒動：關掉
        self.assertFalse(self.popup.open)
        self.assertEqual(jobs.call_count, 2)

    def test_old_price_never_shows_under_a_new_item(self):
        self.press(seen=self.ok(BOOK))
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, 9, OFFERS, PAST, done=True))
        self.popup.close()
        self.press((500, 500), self.ok(BOOK30))  # 官網還沒回答
        self.assertIn(BOOK30.zh, self.text())
        self.assertNotIn("66,666", self.text())
        self.assertIn("查詢中", self.text())

    def test_late_answer_after_closing(self):
        self.press(seen=self.ok(BOOK))
        self.popup.close()
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, done=True))
        self.app.root.update()
        self.assertFalse(self.popup.open)

    def test_moved_on_before_it_was_read(self):
        self.press((300, 300))
        self.press((500, 500))
        self.app.on_seen(((300, 300), (300, 300), AREA, IMAGE, self.ok(BOOK)))  # 第一次按的現在才認出來
        self.market.ask.assert_not_called()
        self.app.on_seen(((500, 500), (500, 500), AREA, IMAGE, self.ok(BOOK30)))
        self.market.ask.assert_called_once_with(BOOK30, False)

    def test_cannot_read(self):
        self.press(seen=Seen("cut", "紫能", (Match(BOOK, 0.5),), Box(1, 0, 9, 99, True)))
        self.assertIn("往下拉", self.text())
        self.click(self.popup.view, BOOK.zh)
        self.market.ask.assert_called_once_with(BOOK, False)
        self.assertEqual(len(list(pc.PICTURES.glob("*.png"))), 1)
        self.press((700, 100), Seen("unsure", "什麼東西"))
        self.assertIn("什麼東西", self.text())

    def test_pictures_do_not_pile_up(self):
        for old in pc.PICTURES.glob("*.png"):
            old.unlink()
        for k in range(pc.KEEP_PICTURES + 5):
            with mock.patch.object(pc.time, "strftime", return_value=f"t{k:03}"):
                self.app.keep_picture((1, 1), AREA, IMAGE, Seen("none"))
        self.assertEqual(len(list(pc.PICTURES.glob("*.png"))), pc.KEEP_PICTURES)
        self.app.keep_var.set(False)
        self.app.change_keep()
        for old in pc.PICTURES.glob("*.png"):
            old.unlink()
        self.app.keep_picture((1, 1), AREA, IMAGE, Seen("none"))
        self.assertEqual(len(list(pc.PICTURES.glob("*.png"))), 0)

    def look_at_gear(self, result=GEAR):
        self.press(seen=self.ok(result.item))
        self.app.on_price(result)
        return self.popup.view

    def test_gear(self):
        view, narrow = self.look_at_gear(), self.market.narrow
        self.assertIn("最新上架的 100 種", self.text())
        self.click(view, "DEX%")
        narrow.assert_called_once_with(GEAR.item, "耳環", DEX, False)  # 手上的不齊，請官網照條件找
        s = self.text()
        self.assertIn("先列出已經看到的", s)
        self.assertIn("DEX 9%", s)
        self.assertNotIn("HP+29", s)
        self.app.on_price(SOME)
        s = self.text()
        self.assertIn("DEX%：2 種，最低 90 萬", s)
        self.assertIn("最低 250,000  25 萬　上架 9 件", s)  # 最上面還是整樣裝備的價格
        self.click(view, "18%")
        s = self.text()
        self.assertIn("DEX 18% 以上：1 種，最低 8,000 萬", s)
        self.assertNotIn("HP+30", s)
        self.click(view, "80,000,000")
        self.market.ask_variant.assert_called_once_with(SOME, HIGH)
        self.app.on_price(SOME._replace(variant=HIGH, offers=OFFERS[1:], past=PAST))
        self.assertIn("潛能同樣是「罕見」", self.text())
        self.click(view, "回到清單")
        self.assertIn("DEX 18% 以上：1 種", self.text())
        self.click(view, "清除條件")
        self.assertIn("HP+29", self.text())
        self.assertEqual((narrow.call_count, self.market.ask.call_count), (1, 1))  # 已經有的都不用再問官網

    def test_gear_conditions_that_lead_nowhere(self):
        """手上的清單是齊的：全部自己挑，選了也不會有東西的變灰。"""
        view = self.look_at_gear(GEAR._replace(partial=False, variants=(PLAIN, NINE, HIGH, *(kind(n, n, "STR+3%", grade="特殊") for n in range(40, 44)))))
        self.assertTrue(self.can_click(view, "STR%"))
        self.click(view, "特殊")
        self.assertIn("特殊：4 種", self.text())
        self.assertFalse(self.can_click(view, "DEX%"))
        self.assertTrue(self.can_click(view, "STR%"))
        self.assertTrue(self.can_click(view, "罕見"))  # 換一個等級還是可以
        self.click(view, "特殊")  # 再按一次就是不要了
        self.assertIn("HP+29", self.text())
        self.assertNotIn("可升級次數…", self.text().partition("更多條件")[0])
        self.click(view, "更多條件")
        self.click(view, "INT")  # 潛能的第一個 INT 是 INT%
        self.market.narrow.assert_not_called()

    def test_one_kind_needs_no_conditions(self):
        """只有一種數值時，賣家和行情直接列出來。"""
        self.look_at_gear(GEAR._replace(partial=False, variants=(NINE,), offers=OFFERS[1:], past=PAST))
        s = self.text()
        self.assertNotIn("清除條件", s)
        self.assertNotIn("等級", s.replace("潛能等級", ""))
        for part in ("HP+30", "DEX+9%", "中位數 530", "66,666", "潛能同樣是「罕見」"):
            self.assertIn(part, s)

    def test_gear_when_the_site_fails(self):
        view = self.look_at_gear()
        self.click(view, "DEX%")
        self.app.on_price(m.Result(GEAR.item, time.time(), part="耳環", only=DEX, error="官網沒有回應，請等一下再試。", done=True))
        s = self.text()
        self.assertIn("官網沒有回應，請等一下再試。下面只有", s)
        self.assertIn("DEX 9%", s)
        self.click(view, "清除條件")
        self.click(view, "DEX%")
        self.assertEqual(self.market.narrow.call_count, 2)  # 再選一次就再問一次

    def test_gear_refresh_keeps_the_conditions(self):
        view = self.look_at_gear()
        self.click(view, "DEX%")
        self.app.on_price(SOME)
        self.click(view, "18%")
        self.click(view, "重新整理")
        self.market.narrow.assert_called_with(SOME.item, "耳環", DEX, True)
        self.assertIn("找全部符合的", self.text())
        self.app.on_price(SOME._replace(variants=(NINE, HIGH._replace(low=70000000))))
        self.assertIn("DEX 18% 以上：1 種，最低 7,000 萬", self.text())

    def test_same_condition_on_the_others(self):
        """「其他耳環也找」→ 找到的清單 → 點一樣 → 回到清單。"""
        view = self.look_at_gear()
        self.click(view, "DEX%")
        self.app.on_price(SOME)
        self.click(view, "其他耳環也找")
        self.market.find.assert_called_once_with("耳環", DEX, False)
        self.assertIn("查詢中", self.text())
        self.app.on_price(SOME)  # 剛才那樣裝備晚到的結果，不要蓋掉
        self.app.on_price(FOUND)
        s = self.text()
        self.assertIn("3 樣裝備，共 6 件符合", s)
        self.click(view, "弓箭手")
        s = self.text()
        self.assertNotIn("草莓耳環", s)  # 法師的
        self.assertIn("刀劍耳環", s)  # 誰都能穿
        self.click(view, "玫瑰耳環")
        rose = FOUND.gears[0].item
        self.market.narrow.assert_called_with(rose, "耳環", DEX, False)
        self.app.on_price(m.Result(rose, time.time(), 3, 700000, 9, variants=(NINE, HIGH), done=True, part="耳環", only=DEX))
        self.assertIn("符合條件的 3 件", self.text())
        self.click(view, "回到找到的裝備")
        self.assertIn("玫瑰耳環", self.text())
        self.assertNotIn("草莓耳環", self.text())
        self.assertEqual(self.market.find.call_count, 1)

    def test_looking_up_something_else_stops_the_search(self):
        """找到一半去遊戲裡按快捷鍵：那一頁要說停了、可以重新整理，不能一直寫查詢中。"""
        tab, half = self.app.find_tab, FOUND._replace(gears=FOUND.gears[:1], done=False)
        self.app.tabs.select(1)
        self.app.find(tab, "耳環", DEX)
        self.app.on_price(half)
        self.assertIn("查詢中", self.text(tab.view))
        self.press(seen=self.ok(BOOK))
        s = self.text(tab.view)
        self.assertNotIn("查詢中", s)
        self.assertIn("改查別的了", s)
        self.assertIn("玫瑰耳環", s)
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, done=True))
        self.assertIn("上架 14 件", self.text())
        self.click(tab.view, "重新整理")
        self.market.find.assert_called_with("耳環", DEX, True)
        self.app.on_price(half)
        self.click(tab.view, "玫瑰耳環")  # 還沒找完就點進去，回來時一樣可以重新整理
        self.click(tab.view, "回到找到的裝備")
        self.assertIn("改查別的了", self.text(tab.view))
        self.click(tab.view, "重新整理")
        self.assertEqual(self.market.find.call_count, 3)

    def test_gear_interrupted(self):
        self.app.ask(self.app, GEAR.item)
        self.app.on_price(GEAR)
        view = self.app.view
        self.click(view, "DEX%")
        self.app.on_price(m.Result(GEAR.item, time.time(), part="耳環", only=DEX))
        self.press(seen=self.ok(BOOK))
        s = self.text(view)
        self.assertIn("改查別的了", s)
        self.assertNotIn("正在官網找", s)
        self.click(view, "清除條件")
        self.click(view, "DEX%")
        self.assertEqual(self.market.narrow.call_count, 2)
        self.click(view, "900,000")
        self.app.on_price(GEAR._replace(variant=NINE, done=False))
        self.assertIn("回到清單", self.text(view))
        self.click(view, "回到清單")  # 條件的清單剛才被打斷，要接著查
        self.assertEqual(self.market.narrow.call_count, 3)
        self.app.on_price(GEAR._replace(variant=NINE, offers=OFFERS[1:]))  # 晚到的，不要又跳回去
        self.assertNotIn("回到清單", self.text(view))

    def test_loosen_the_condition(self):
        """找 9% 以上點進來的，手上沒有比較少的，要再問官網才知道。"""
        dex9, view = DEX.put((POTENTIAL, "DEX%"), 9), self.app.find_tab.view
        self.app.tabs.select(1)
        self.app.find(self.app.find_tab, "耳環", dex9)
        self.app.on_price(FOUND._replace(only=dex9))
        self.click(view, "刀劍耳環")
        self.market.narrow.assert_called_with(GEAR.item, "耳環", dex9, False)
        self.app.on_price(SOME._replace(only=dex9))
        self.assertIn("有就好   9%  90 萬   18%  8,000 萬", self.text(view))
        self.click(view, "18%")
        self.assertIn("DEX 18% 以上：1 種", self.text(view))
        self.assertEqual(self.market.narrow.call_count, 1)
        self.click(view, "有就好")
        self.market.narrow.assert_called_with(GEAR.item, "耳環", DEX, False)
        self.app.on_price(SOME._replace(variants=(kind(500000, 28, "DEX+6%"), NINE, HIGH), low=500000))
        s = self.text(view)
        self.assertIn(" 6%  50 萬   9%  90 萬   18%  8,000 萬", s)
        self.assertNotIn("有就好", s)
        self.click(view, "清除條件")
        self.market.ask.assert_called_once_with(GEAR.item, False)

    def test_find_tab(self):
        tab = self.app.find_tab
        self.app.tabs.select(1)
        tab.part.set("披風")
        for k, (name, least) in enumerate((("潛能 LUK%", "9%"), ("能力 物防", ""), ("", "5"))):
            tab.wants[k][0].set(name)
            tab.wants[k][1].set(least)
        tab.go()
        only = ANY.put((POTENTIAL, "LUK%"), 9).put(("能力", "物防"), 1)
        self.market.find.assert_called_once_with("披風", only, False)
        self.app.on_price(FOUND._replace(part="披風", only=only))
        self.assertIn("披風：LUK 9% 以上、能力 物防", self.text(tab.view))
        with mock.patch.object(pc.webbrowser, "open") as page:
            self.click(tab.view, "官網")
            page.assert_called_once_with("https://rebirth-maple.com/zh-tw/market?cat=Cape&opt=10013%3A1%3A%2C20104%3A9%3A")
        self.assertFalse(self.popup.open)
        for name, least, said in (("潛能 LUK%", "很多", "要填數字"), ("潛能 LUK%", "101", "最多填到 100"), ("", "", "先選一個條件")):
            tab.wants[1][0].set("")
            tab.wants[0][0].set(name)
            tab.wants[0][1].set(least)
            tab.go()
            self.assertIn(said, self.text(tab.view))
        for k, name in enumerate(("潛能 全屬性%", "潛能 DEX%")):
            tab.wants[k][0].set(name)
            tab.wants[k][1].set("3")
        tab.go()
        self.assertIn("選一種就好", self.text(tab.view))
        self.assertEqual(self.market.find.call_count, 1)
        self.app.save()
        saved = self.app.read_settings()["find"]
        self.assertEqual((saved["part"], saved["wants"][:2]), ("披風", [["潛能 全屬性%", "3"], ["潛能 DEX%", "3"]]))
        tab.wants[0][0].set("")
        tab.grade.set("無潛能")
        tab.wants[1][0].set("")
        tab.go()
        self.market.find.assert_called_with("披風", Filter("無潛能"), False)

    def test_popup_stays_on_screen_and_off_the_item(self):
        (_, _, right, bottom), (_, _, work_right, work_bottom) = pc.eyes.monitor_at(300, 300)
        for x, y in ((5, 5), (right - 5, 5), (right - 5, bottom - 5), (5, bottom - 5), (right // 2, bottom // 2)):
            self.press((x, y), self.ok(BOOK)._replace(box=None))
            self.app.on_price(m.Result(BOOK, time.time(), 14, 100, 9, OFFERS, PAST, done=True))
            self.app.root.update()
            w = self.popup.win
            self.assertGreaterEqual(w.winfo_x(), 0)
            self.assertLessEqual(w.winfo_x() + w.winfo_width(), work_right)
            self.assertLessEqual(w.winfo_y() + w.winfo_height(), work_bottom)
            self.assertFalse(self.popup.has(x, y), (x, y, w.geometry()))
            self.popup.close()

    def test_popup_works_while_the_main_window_is_minimised(self):
        self.app.root.iconify()
        self.app.root.update()
        self.assertEqual(self.app.root.state(), "iconic")
        self.press(seen=self.ok(BOOK, BOOK30))
        self.app.on_price(m.Result(BOOK, time.time(), 14, 100, done=True))
        self.app.root.update()
        self.assertTrue(pc.user32.IsWindowVisible(self.popup.hwnd))
        self.assertEqual(self.app.root.state(), "iconic")  # 不會把主視窗叫出來蓋住遊戲
        self.click(self.popup.view, "自己打字找")
        self.assertEqual(self.app.root.state(), "normal")

    def test_popup_never_takes_the_keyboard(self):
        style = pc.user32.GetWindowLongPtrW(self.popup.hwnd, -20)
        self.assertTrue(style & 0x08000000)
        self.press(seen=self.ok(BOOK))
        self.assertTrue(pc.user32.GetWindowLongPtrW(self.popup.hwnd, -20) & 0x08000000)

    def test_type_a_name(self):
        self.app.typed.set("無雙 30")
        self.assertEqual([i.zh for i in self.app.found_items], ["[技能書]無雙劍舞 30"])
        self.app.pick_first()
        asked = self.market.ask.call_args[0][0]
        self.assertEqual(asked.zh, "[技能書]無雙劍舞 30")
        self.app.on_price(m.Result(asked, time.time(), 3, 5, done=True))
        self.assertIn("上架 3 件", self.text(self.app.view))
        self.assertFalse(self.popup.open)

    def wait(self, until):
        """讓視窗跑一下，直到 until() 成立。"""
        end = time.monotonic() + 5
        while not until() and time.monotonic() < end:
            self.app.root.update()
            time.sleep(0.01)
        return until()

    def test_update(self):
        bar, go = self.app.update_bar, threading.Event()

        def install(info, on_progress):
            on_progress(0.5)
            go.wait(5)
            return "new.exe"

        self.app.root.update()
        self.assertFalse(bar.winfo_ismapped())
        with mock.patch.object(pc.updater, "install", side_effect=install) as installs:
            self.app.tell("new_version", {"version": "9.0.0"})
            self.assertTrue(self.wait(bar.winfo_ismapped))
            self.assertIn("有新版 9.0.0", bar["text"])
            self.assertLess(bar.winfo_y(), self.app.status.winfo_y())
            installs.assert_not_called()  # 沒有按就不下載
            bar.event_generate("<Button-1>")
            self.assertTrue(self.wait(lambda: "50%" in bar["text"]))
            bar.event_generate("<Button-1>")  # 下載中再按沒有作用
            self.app.root.update()
            self.assertIsNone(self.app.next)
            go.set()
            self.assertTrue(self.wait(lambda: self.app.hotkey.close.called))  # 快捷鍵要先還回去，新版才拿得到
            self.assertEqual((self.app.next, installs.call_count), ("new.exe", 1))
        self.market.close.assert_called_once()
        self.assertRaises(pc.tk.TclError, self.app.root.winfo_exists)  # 視窗自己關掉了

    def test_update_failed(self):
        with mock.patch.object(pc.updater, "install", side_effect=OSError("下載的檔案不完整")), mock.patch.object(pc.webbrowser, "open") as page:
            self.app.on_new_version({"version": "9.0.0"})
            self.app.root.update()
            bar = self.app.update_bar
            bar.event_generate("<Button-1>")
            self.assertTrue(self.wait(lambda: "更新失敗（下載的檔案不完整）" in bar["text"]))
            page.assert_not_called()
            bar.event_generate("<Button-1>")
            page.assert_called_once_with(pc.updater.PAGE)
        self.assertIsNone(self.app.next)

    def test_news_wakes_the_window(self):
        msg = pc.wintypes.MSG()

        def waiting():
            return pc.user32.PeekMessageW(pc.ctypes.byref(msg), pc.wintypes.HWND(self.popup.hwnd), 0, 0, 1)

        while waiting():
            pass
        self.app.tell("hotkey", True)
        self.assertTrue(waiting())

    def test_hotkey_taken(self):
        self.app.on_hotkey(False)
        self.assertIn("被別的程式占用", self.app.status["text"])
        self.app.key_box.set("F8")
        self.app.change_key()
        self.app.hotkey.use.assert_called_with("F8")
        self.app.on_hotkey(True)
        self.assertIn("按 F8 查價", self.app.status["text"])
        self.assertEqual(self.app.read_settings()["hotkey"], "F8")

    def test_broken_settings_file(self):
        pc.HOME.mkdir(parents=True, exist_ok=True)
        for bad in ("{", '{"hotkey": "F99"}', '{"hotkey": 5}', "[]"):
            pc.SETTINGS.write_text(bad, "utf-8")
            self.assertNotIn("hotkey", self.app.read_settings(), bad)

    def test_cube_tab(self):
        tab = self.app.cube_tab
        for name, value in (("cube", "奇幻方塊"), ("part", "披風"), ("level", "85"), ("now", "罕見")):
            tab.vars[name].set(value)
        tab.wants[0][0].set("敏捷 %")
        tab.wants[0][1].set("9%")
        tab.price.set("1,000")
        plan = tab.cubes.plan("奇幻方塊", "披風", 85, "罕見", [pc.Want("敏捷 %", 9)])
        self.assertIn(f"平均要 {plan.mean:,.0f} 顆", tab.out["text"])
        self.assertIn("億 楓幣", tab.out["text"])
        tab.vars["cube"].set("可疑的方塊")
        self.assertEqual(tab.price.get(), "")  # 每種方塊各記各的價格
        tab.price.set("200")
        tab.vars["part"].set("臉飾")
        self.assertIn("不能用在臉飾", tab.out["text"])
        tab.vars["cube"].set("奇幻方塊")
        self.assertEqual(tab.price.get(), "1,000")
        tab.wants[0][1].set("99")
        self.assertIn("洗不到", tab.out["text"])
        tab.vars["level"].set("abc")
        self.assertIn("要填數字", tab.out["text"])
        self.app.save()
        saved = self.app.read_settings()["cube"]
        self.assertEqual((saved["part"], saved["price"]), ("臉飾", {"奇幻方塊": "1,000", "可疑的方塊": "200"}))

    def test_cube_price_from_the_site(self):
        tab = self.app.cube_tab
        tab.vars["cube"].set("奇幻方塊")
        tab.fetch_price()
        item = self.market.ask.call_args[0][0]
        self.assertEqual(item.zh, "奇幻方塊")
        self.app.on_price(m.Result(item, time.time()))
        self.app.on_price(m.Result(item, time.time(), 128, 145555555))
        self.assertEqual(tab.price.get(), "14555.6")
        self.assertFalse(self.popup.open)


class Updates(unittest.TestCase):
    def test_keeps_looking(self):
        """舊檔還在用就等一下；斷線 5 分鐘後再試；沒有新版 6 小時後再看。"""
        told, new = [], {"version": "9.0.0"}
        with mock.patch.object(pc.updater, "remove_old", side_effect=[False, True]), mock.patch.object(pc.time, "sleep") as sleep, \
                mock.patch.object(pc.updater, "check", side_effect=[OSError("斷線"), None, new]):
            pc.watch_updates(lambda *a: told.append(a))
        self.assertEqual(told, [("new_version", new)])
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 300, 6 * 3600])
        self.assertIn("斷線", (pc.HOME / "update-error.txt").read_text("utf-8"))


class Looking(unittest.TestCase):
    """說明框慢一點才跳出來時，多看幾次。"""

    def look(self, answers, picture, turns, waiting=False):
        eye = mock.Mock()
        eye.jobs.empty.return_value = not waiting
        shot = ((10, 10), AREA, IMAGE)
        with mock.patch.object(pc, "look_here", return_value=shot) as again, mock.patch.object(pc.time, "sleep"), \
                mock.patch.object(pc.eyes, "identify", side_effect=answers):
            return RealEyes.look(eye, shot if picture else None, turns, None, None)[-1], again.call_count

    def test_waits_for_the_box(self):
        none, ok = Seen("none"), Seen("ok")
        self.assertEqual(self.look([ok], True, 4), (ok, 0))
        self.assertEqual(self.look([none, none, ok], True, 4), (ok, 2))
        self.assertEqual(self.look([none] * 4, True, 4), (none, 3))
        self.assertEqual(self.look([ok], False, 2), (ok, 1))
        self.assertEqual(self.look([none], True, 4, waiting=True), (none, 0))  # 已經又按了一次，不用再等
        self.assertEqual(self.look([ValueError()], True, 4)[0].state, "unsure")


class Cute(Window):
    """可愛的外觀：條件是畫成圖的，上面的測試全部再跑一次。"""
    look = "可愛"

    def test_cat_does_not_cover_words(self):
        p, many = self.popup, tuple(kind(1000000 + n, n, "DEX+9%", "INT+12") for n in range(30))
        self.press(seen=self.ok(GEAR.item))
        self.app.on_price(GEAR._replace(variants=many))
        self.assertTrue(p.cat.winfo_ismapped())
        p.view.text.yview_moveto(0.5)
        self.app.root.update()
        self.assertFalse(p.cat.winfo_ismapped())
        p.view.text.yview_moveto(0)
        self.app.root.update()
        self.assertTrue(p.cat.winfo_ismapped())

    def test_pictures_do_not_pile_up(self):
        v = self.popup.view
        for _ in range(5):
            self.press(seen=self.ok(GEAR.item))
            self.app.on_price(GEAR)
            self.press(seen=self.ok(BOOK))
        self.assertEqual(v.pills, {})


if __name__ == "__main__":
    unittest.main()

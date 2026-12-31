"""裝備的條件：看懂每一行、加起來多少、換成官網的寫法。"""
import unittest

import _path  # noqa: F401
from gear import ANY, CODES, GRADES, MAIN, POTENTIAL, STAT, Filter, amount, counts, kinds, ladder, read, total
from market import Variant

DEX, ALL = (POTENTIAL, "DEX%"), (POTENTIAL, "全屬性%")


def gear(low, *potential, grade="罕見", slots=5, stats=("HP+29",)):
    return Variant(slots, stats, grade if potential else "", potential, 1, low, low, "")


class Lines(unittest.TestCase):
    def test_every_line_the_site_writes(self):
        for line, name, n in (("DEX+9%", "DEX%", 9), ("DEX+12", "DEX", 12), ("全屬性+3%", "全屬性%", 3), ("最大HP+9%", "HP%", 9), ("魔法防禦力+150", "魔防", 150),
                              ("魔法攻擊力+6%", "魔攻%", 6), ("攻擊力+9%", "攻擊%", 9), ("BOSS 傷害+30%", "BOSS 傷害%", 30), ("爆擊率+9%", "爆擊率%", 9),
                              ("無視怪物 15% 防禦力", "無視防禦%", 15), ("攻擊時無視怪物 30% 的防禦率", "無視防禦%", 30), ("吸收傷害的 3% 為 HP", "HP 吸收%", 3),
                              ("吸收傷害的 3% 為 MP", "MP 吸收%", 3), ("受到的 HP・MP 回復效果+10%", "回復效果%", 10), ("楓幣掉落率+10%", "楓幣掉落率%", 10),
                              ("道具掉落率+10%", "道具掉落率%", 10), ("攻速+1等級", "攻速", 1), ("冰冷耐性+16", "冰冷耐性", 16), ("PK 擊退耐性+40%", "PK 擊退耐性%", 40),
                              ("PK 異常狀態持續時間-30%", "PK 異常狀態%", 30)):
            self.assertEqual(read(line), (name, n), line)
            self.assertIn(name, CODES[POTENTIAL], line)
        self.assertEqual(read("攻擊時造成致命傷 +20%"), ("致命傷%", 20))
        self.assertEqual((read("強化寶石+3"), read("加工完成")), (("寶石", 3), ("加工完成", 1)))

    def test_all_stats_count_too(self):
        v = gear(1, "全屬性+6%", "DEX+6%", "DEX+12")
        self.assertEqual([total(v, (POTENTIAL, k)) for k in ("DEX%", "STR%", "DEX", "全屬性%", "HP%")], [12, 6, 12, 6, 0])
        self.assertTrue(counts("全屬性+6%", DEX))
        self.assertFalse(counts("DEX+6%", ALL))
        self.assertFalse(counts("全屬性+6%", (POTENTIAL, "HP%")))
        self.assertEqual(total(v, (STAT, "HP")), 29)

    def test_wording(self):
        self.assertEqual((amount(DEX, 21), amount((STAT, "攻擊"), 5)), ("DEX 21%", "攻擊 5"))
        self.assertEqual(ANY.put(DEX, 1).say(), "DEX%")
        self.assertEqual(Filter("罕見", 5).put(DEX, 9).put((STAT, "HP"), 30).say(), "罕見、DEX 9% 以上、能力 HP 30 以上、可升級 5 次")


class Filters(unittest.TestCase):
    def test_fits(self):
        v, plain = gear(1, "全屬性+6%", "DEX+6%"), gear(1)
        self.assertTrue(ANY.fits(v) and ANY.fits(plain))
        self.assertTrue(ANY.put(DEX, 12).fits(v))
        self.assertFalse(ANY.put(DEX, 13).fits(v))
        self.assertEqual([Filter(g).fits(plain) for g in GRADES], [True, False, False, False])
        self.assertEqual([Filter(g).fits(v) for g in GRADES], [False, False, False, True])
        self.assertEqual((Filter(slots=5).fits(v), Filter(slots=0).fits(v)), (True, False))

    def test_within(self):
        """手上已經有寬一點的清單，就不用再問官網。"""
        dex9 = ANY.put(DEX, 9)
        self.assertTrue(dex9.within(ANY) and dex9.within(ANY.put(DEX, 1)) and dex9._replace(grade="罕見").within(dex9))
        self.assertFalse(ANY.within(dex9) or ANY.put(DEX, 6).within(dex9) or dex9.within(Filter("罕見")) or dex9.within(Filter(slots=0)))

    def test_put_and_take_away(self):
        f = ANY.put(DEX, 1).put(DEX, 9)
        self.assertEqual((f.least, f.has(DEX), f.put(DEX, 0)), (((DEX, 9),), True, ANY))

    def test_what_the_site_understands(self):
        f = Filter("罕見", 5).put(DEX, 9).put((STAT, "HP"), 20)
        self.assertEqual((f.askable(), f.opt()), (f, "10021:20:,12002:5:5,20102:9:,20301:3:3"))
        self.assertEqual(Filter("無潛能").opt(), "20301:0:0")
        self.assertEqual(ANY.put((STAT, "寶石"), 3).askable(), ANY)  # 官網不能選的，自己從清單裡挑
        self.assertEqual(ANY.put(ALL, 3).put(DEX, 9).askable(), ANY.put(DEX, 9))  # 官網不讓這兩個一起選
        self.assertEqual(ANY.put((POTENTIAL, "STR"), 5).put(ALL, 3).askable().least, (((POTENTIAL, "STR"), 5), (ALL, 3)))  # 固定值的沒關係
        many = Filter("罕見")
        for name in list(MAIN)[5:12]:
            many = many.put((POTENTIAL, name), 1)
        self.assertEqual(many.askable().opt().count(",") + 1, 5)  # 最多五個條件
        self.assertTrue(many.within(many.askable()))
        self.assertEqual(ANY.put(DEX, 500).askable().opt(), "20102:100:")


class Lists(unittest.TestCase):
    ITEMS = (gear(100), gear(300, "DEX+9%", "INT+12"), gear(200, "全屬性+3%"), gear(900, "全屬性+6%", "DEX+6%", "DEX+6%"),
             gear(250, "STR+6%", "攻擊時造成致命傷 +20%", stats=("HP+31", "魔法防禦力+80")))

    def test_kinds(self):
        self.assertEqual([k[1] for k in kinds(self.ITEMS, POTENTIAL)], ["STR%", "DEX%", "INT%", "LUK%", "全屬性%", "INT", "致命傷%"])
        self.assertEqual([k[1] for k in kinds(self.ITEMS, STAT)], ["魔防", "HP"])
        self.assertEqual(kinds(self.ITEMS[:3], STAT), [])  # 每一種都一樣，挑了也沒差

    def test_ladder(self):
        """每一階是「至少這麼多」的最低價，不是剛好這麼多的。"""
        self.assertEqual(ladder(self.ITEMS, DEX, ANY.put(DEX, 9)), [(3, 200), (9, 300), (18, 900)])
        self.assertEqual(ladder(self.ITEMS, DEX, ANY.put((POTENTIAL, "INT"), 1)), [(9, 300)])  # 其他條件也要符合
        self.assertEqual(ladder(self.ITEMS, (POTENTIAL, "HP%"), ANY), [])
        many = ladder([gear(n, f"DEX+{n}") for n in range(1, 31)], (POTENTIAL, "DEX"), ANY)
        self.assertEqual((len(many), many[0], many[-1]), (8, (1, 1), (30, 30)))


if __name__ == "__main__":
    unittest.main()

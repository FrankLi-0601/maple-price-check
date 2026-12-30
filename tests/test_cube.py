"""方塊計算：公式算出來的要跟真的一顆一顆洗（模擬）一樣。"""
import math
import random
import unittest

import _path  # noqa: F401
from cube import RISE, Cubes, Want, split

cubes = Cubes()


class Table(unittest.TestCase):
    def test_every_table_is_there_and_adds_up(self):
        self.assertEqual(len(cubes.index), (13 + 10) * 16 * 3)  # 可疑的方塊有 3 個部位不能用
        for pool in cubes.pools:
            self.assertEqual(len(pool), 3)
            for line in pool:
                self.assertAlmostEqual(sum(p for _, p in line), 100, delta=0.3)

    def test_names(self):
        self.assertEqual(split("敏捷 : +9%"), ("敏捷 %", 9))
        self.assertEqual(split("敏捷 : +10"), ("敏捷", 10))
        self.assertEqual(split("BOSS 傷害 : +30%"), ("BOSS 傷害 %", 30))
        self.assertEqual(split("攻擊時無視怪物 15% 的防禦率"), split("無視怪物 15% 防禦力"))
        self.assertEqual(split("吸收傷害的 3% 為 HP"), ("吸收傷害為 HP %", 3))
        self.assertEqual(split("PK 異常狀態持續時間 : -15%"), ("PK 異常狀態持續時間 - %", 15))
        self.assertEqual(split("攻擊速度"), ("攻擊速度", 1))

    def test_drain_only_from_the_paid_cube(self):  # 官網的機率表就是這樣
        paid = [k for part in cubes.parts for k in cubes.kinds("奇幻方塊", part, 120)]
        free = [k for part in cubes.parts if cubes.allows("可疑的方塊", part) for k in cubes.kinds("可疑的方塊", part, 120)]
        self.assertTrue(any("吸收傷害" in k for k in paid))
        self.assertFalse(any("吸收傷害" in k for k in free))

    def test_where_the_free_cube_cannot_go(self):
        """官網會自己換回奇幻方塊，第一次讀表時沒發現，把奇幻的機率記成可疑的。"""
        self.assertEqual([p for p in cubes.parts if not cubes.allows("可疑的方塊", p)], ["臉飾", "墜飾", "腰帶"])
        self.assertTrue(all(cubes.allows("奇幻方塊", p) for p in cubes.parts))

    def test_listed_gear_fits_the_table(self):
        """12/30 官網上架的 85 等紫龍紋披風，潛能都要在 90 等那一張裡，80 等的對不上。"""
        def values(level, grade):
            return {x for line in cubes.lines("可疑的方塊", "披風", level, grade) for x, _ in line}
        seen = {("最大HP %", 6), ("智力", 10), ("幸運 %", 3), ("魔法防禦力", 135), ("最大MP", 90), ("最大HP", 135), ("物理防禦力", 90)}
        self.assertLessEqual(seen, values(85, "稀有"))
        self.assertFalse(seen <= values(80, "稀有"))

    def test_level_between_two_tables(self):  # 85 等的裝備用 90 等那一張
        self.assertEqual(cubes.lines("奇幻方塊", "披風", 85, "罕見"), cubes.lines("奇幻方塊", "披風", 90, "罕見"))
        self.assertEqual(cubes.lines("奇幻方塊", "披風", 200, "罕見"), cubes.lines("奇幻方塊", "披風", 160, "罕見"))


class Chance(unittest.TestCase):
    def test_nothing_wanted_is_certain(self):
        self.assertAlmostEqual(cubes.chance("奇幻方塊", "披風", 90, "罕見", []), 1)
        plan = cubes.plan("奇幻方塊", "披風", 90, "罕見", [])
        self.assertAlmostEqual(plan.mean, 1)
        self.assertEqual((plan.half, plan.most), (1, 1))

    def test_one_line_by_hand(self):
        """三行都沒有的機率相乘，跟手算一樣。"""
        lines = cubes.lines("奇幻方塊", "武器", 120, "罕見")
        miss = math.prod(1 - sum(p for (k, _), p in line if k == "BOSS 傷害 %") for line in lines)
        self.assertAlmostEqual(cubes.chance("奇幻方塊", "武器", 120, "罕見", [Want("BOSS 傷害 %", 1)]), 1 - miss)

    def test_all_stat_counts(self):
        with_all = cubes.chance("奇幻方塊", "披風", 90, "罕見", [Want("敏捷 %", 1)])
        lines = cubes.lines("奇幻方塊", "披風", 90, "罕見")
        only_dex = 1 - math.prod(1 - sum(p for (k, _), p in line if k == "敏捷 %") for line in lines)
        self.assertGreater(with_all, only_dex)

    def test_most_possible_total(self):
        top = cubes.kinds("奇幻方塊", "披風", 90)["敏捷 %"]
        self.assertGreater(cubes.chance("奇幻方塊", "披風", 90, "罕見", [Want("敏捷 %", top)]), 0)
        self.assertEqual(cubes.chance("奇幻方塊", "披風", 90, "罕見", [Want("敏捷 %", top + 1)]), 0)
        self.assertEqual(cubes.plan("奇幻方塊", "披風", 90, "特殊", [Want("敏捷 %", top + 1)]).mean, math.inf)


class Simulation(unittest.TestCase):
    """一顆一顆洗，跟公式比。"""

    def wash(self, cube, part, level, now, wants, floor, rng, tables):
        grades, count = cubes.grades, 0
        while True:
            count += 1
            if rng.random() < RISE[now]:
                now = grades[grades.index(now) + 1]
            names, weights = tables[now]
            got = [rng.choices(n, w)[0] for n, w in zip(names, weights)]
            if grades.index(now) >= floor and all(sum(cubes._worth(x, w.kind) for x in got) >= w.least for w in wants):
                return count

    def check(self, cube, part, level, now, wants, least, times):
        rng = random.Random(7)
        tables = {}
        for g in cubes.grades:
            lines = cubes.lines(cube, part, level, g)
            tables[g] = [[x[0] for x in line] for line in lines], [[x[1] for x in line] for line in lines]
        plan = cubes.plan(cube, part, level, now, wants, least)
        got = sorted(self.wash(cube, part, level, now, wants, cubes.grades.index(least), rng, tables) for _ in range(times))
        mean = sum(got) / times
        spread = (sum((x - mean) ** 2 for x in got) / times) ** 0.5 / times ** 0.5
        self.assertLess(abs(mean - plan.mean), 4 * spread + 1e-9, f"模擬 {mean:.1f}，公式 {plan.mean:.1f}")
        for share, said in ((0.5, plan.half), (0.9, plan.most)):
            inside = sum(x <= said for x in got) / times
            self.assertAlmostEqual(inside, share, delta=0.04)

    def test_from_the_bottom(self):
        self.check("可疑的方塊", "耳環", 100, "特殊", [Want("敏捷 %", 9)], "特殊", 3000)

    def test_already_at_the_top(self):
        self.check("奇幻方塊", "披風", 90, "罕見", [Want("敏捷 %", 15)], "罕見", 3000)

    def test_two_wishes_and_a_grade(self):
        self.check("奇幻方塊", "鞋子", 100, "稀有", [Want("敏捷 %", 6), Want("最大HP %", 3)], "罕見", 1500)


if __name__ == "__main__":
    unittest.main()

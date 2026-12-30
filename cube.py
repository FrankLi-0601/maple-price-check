"""方塊計算：想洗出某種潛能，平均要幾顆、要花多少。

機率全部來自官網公布的潛能機率表（assets/cube.json，用 tools/read_cube_table.py 讀下來的）。
官網沒有說三行之間會互相影響，所以當作每一行各自獨立。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import NamedTuple

import numpy as np

ASSETS = Path(__file__).resolve().parent / "assets"

# 官網寫的升等機率：每洗一次，特殊 → 稀有 6%、稀有 → 罕見 1.8%，罕見已經是最高
RISE = {"特殊": 0.06, "稀有": 0.018, "罕見": 0.0}
STATS = ("力量", "敏捷", "智力", "幸運")
# 選單裡常用的排前面
FIRST = [f"{s} %" for s in ("敏捷", "智力", "力量", "幸運", "全屬性", "攻擊力", "魔法攻擊力")] + ["BOSS 傷害 %", "無視怪物防禦 %", "爆擊率 %",
         "最大HP %", "最大MP %", "楓幣掉落率 %", "道具掉落率 %", "攻擊速度"]


class Want(NamedTuple):
    """想要的潛能：三行裡的 kind 加起來至少 least。"""
    kind: str
    least: int


class Plan(NamedTuple):
    chance: dict  # 每個潛能等級洗一次就中的機率
    mean: float  # 平均要幾顆，洗不到是 inf
    half: float  # 一半的人在幾顆以內洗到
    most: float  # 九成的人在幾顆以內洗到


def split(name):
    """「敏捷 : +9%」→（"敏捷 %", 9）。沒有數字的潛能，一行算 1。"""
    if m := re.fullmatch(r"(?:攻擊時)?無視怪物 (\d+)% (?:的)?防禦[力率]", name):
        return "無視怪物防禦 %", int(m[1])
    if m := re.fullmatch(r"吸收傷害的 (\d+)% 為 (HP|MP)", name):
        return f"吸收傷害為 {m[2]} %", int(m[1])
    if m := re.fullmatch(r"(.+?)(?: :)? ([+-])(\d+)(%?)", name):
        return m[1] + (" -" if m[2] == "-" else "") + (" %" if m[4] else ""), int(m[3])
    return name, 1


class Cubes:
    def __init__(self, path=ASSETS / "cube.json"):
        d = json.loads(Path(path).read_text("utf-8"))
        self.date, self.cubes, self.parts, self.levels, self.grades = d["date"], d["cubes"], d["parts"], d["levels"], d["grades"]
        self.names = [split(n) for n in d["names"]]
        self.pools, self.index = d["pools"], d["index"]

    def allows(self, cube, part):
        """這種方塊能不能用在這個部位。可疑的方塊不能用在一部分的飾品上。"""
        return f"{cube}|{part}|{self.levels[0]}|{self.grades[0]}" in self.index

    def lines(self, cube, part, level, grade):
        """三行各自的 [((種類, 數值), 機率)]，機率加起來是 1。"""
        level = min(self.levels, key=lambda n: (n < level, abs(n - level)))  # 裝備等級 85 用 90 那一張
        out = []
        for line in self.pools[self.index[f"{cube}|{part}|{level}|{grade}"]]:
            total = sum(p for _, p in line)  # 官網的數字四捨五入過，加起來可能差一點點
            out.append([(self.names[n], p / total) for n, p in line])
        return out

    def kinds(self, cube, part, level):
        """這個部位洗得到的潛能種類，常用的在前面：{種類: 三行加起來最多多少}。"""
        best = {}
        for grade in self.grades:
            tops = {}
            for line in self.lines(cube, part, level, grade):
                here = {}
                for (kind, value), _ in line:
                    here[kind] = max(here.get(kind, 0), value)
                for stat in STATS:
                    for tail in (" %", ""):
                        if f"全屬性{tail}" in here:
                            here[stat + tail] = max(here.get(stat + tail, 0), here[f"全屬性{tail}"])
                for kind, value in here.items():
                    tops[kind] = tops.get(kind, 0) + value
            for kind, value in tops.items():
                best[kind] = max(best.get(kind, 0), value)
        order = sorted(best, key=lambda k: (FIRST.index(k) if k in FIRST else len(FIRST), "%" not in k, k))
        return {k: best[k] for k in order}

    @staticmethod
    def _worth(entry, kind):
        """這一行對「想要的種類」貢獻多少。全屬性也算四種能力值。"""
        name, value = entry
        if name == kind:
            return value
        stat, _, tail = kind.partition(" ")
        return value if stat in STATS and name == ("全屬性 %" if tail else "全屬性") else 0

    def chance(self, cube, part, level, grade, wants):
        """洗一次（結果是這個潛能等級）就符合全部條件的機率。"""
        lines = self.lines(cube, part, level, grade)
        p = [np.array([x[1] for x in line]) for line in lines]
        good = True
        for want in wants:
            a, b, c = (np.array([self._worth(x[0], want.kind) for x in line]) for line in lines)
            good = good & (a[:, None, None] + b[None, :, None] + c[None, None, :] >= want.least)
        odds = p[0][:, None, None] * p[1][None, :, None] * p[2][None, None, :]
        return float((odds * good).sum())

    def plan(self, cube, part, level, now, wants, least_grade="特殊"):
        """從 now 這個潛能等級開始洗，洗到符合條件為止。"""
        steps = self.grades[self.grades.index(now):]
        floor = self.grades.index(least_grade)
        chance = {g: self.chance(cube, part, level, g, wants) if self.grades.index(g) >= floor else 0.0 for g in steps}
        # move[i][j]：現在是 i 級，洗一次沒中、變成 j 級的機率
        move = np.zeros((len(steps), len(steps)))
        for i, g in enumerate(steps):
            rise = RISE[g] if i + 1 < len(steps) else 0.0
            move[i, i] = (1 - rise) * (1 - chance[g])
            if rise:
                move[i, i + 1] = rise * (1 - chance[steps[i + 1]])
        if chance[steps[-1]] <= 0:  # 升到最高就永遠洗不到，平均沒有意義
            return Plan(chance, float("inf"), float("inf"), float("inf"))
        mean = float(np.linalg.solve(np.eye(len(steps)) - move, np.ones(len(steps)))[0])
        return Plan(chance, mean, self._within(move, 0.5), self._within(move, 0.9))

    @staticmethod
    def _within(move, share):
        """最少洗幾顆，會有 share 的人已經洗到。"""
        def left(n):
            return float(np.linalg.matrix_power(move, n)[0].sum())

        high = 1
        while left(high) > 1 - share + 1e-12:
            high *= 2
        low = high // 2
        while high - low > 1:
            mid = (high + low) // 2
            if left(mid) > 1 - share + 1e-12:
                low = mid
            else:
                high = mid
        return high

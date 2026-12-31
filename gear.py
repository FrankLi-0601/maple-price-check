"""裝備的條件：把每一行能力拆成「種類＋多少」，照條件挑，也能換成官網「詳細條件」的寫法。

算法跟官網一樣：三行潛能加起來算，全屬性也算進 STR、DEX、INT、LUK。
種類寫成（潛能或能力, 名稱），例如（"潛能", "DEX%"）是潛能的 DEX 百分比，（"能力", "DEX"）是裝備本身的 DEX。
"""
from __future__ import annotations

import functools
import re
from typing import NamedTuple

POTENTIAL, STAT = "潛能", "能力"
GRADES = ("無潛能", "特殊", "稀有", "罕見")  # 順序就是官網的代號 0～3
FOUR = ("STR", "DEX", "INT", "LUK")
MOST = 5  # 官網一次最多幾個條件

SHORT = (("魔法防禦力", "魔防"), ("物理防禦力", "物防"), ("魔法攻擊力", "魔攻"), ("攻擊力", "攻擊"), ("攻擊速度", "攻速"), ("命中率", "命中"),
         ("迴避率", "迴避"), ("移動速度", "移速"), ("強化寶石", "寶石"), ("最大HP", "HP"), ("最大MP", "MP"))
# 官網寫成一句話的潛能
SENTENCES = ((r"(?:攻擊時)?無視怪物 (\d+)% 的?防禦[率力]", "無視防禦%"), (r"吸收傷害的 (\d+)% 為 HP", "HP 吸收%"), (r"吸收傷害的 (\d+)% 為 MP", "MP 吸收%"),
             (r"受到的 HP・MP 回復效果\+(\d+)%", "回復效果%"), (r"PK 異常狀態持續時間-(\d+)%", "PK 異常狀態%"), (r"攻擊時造成致命傷 \+(\d+)%", "致命傷%"))

# 官網「詳細條件」的代號，顯示時也照這個順序。MAIN 是平常會找的潛能，其他的收在「更多條件」裡
MAIN = {"STR%": 20101, "DEX%": 20102, "INT%": 20103, "LUK%": 20104, "全屬性%": 20105, "攻擊%": 20111, "魔攻%": 20112, "BOSS 傷害%": 20149,
        "無視防禦%": 20141, "爆擊率%": 20136, "攻速": 20035, "HP%": 20121, "MP%": 20122, "HP 吸收%": 20147, "MP 吸收%": 20148,
        "道具掉落率%": 20145, "楓幣掉落率%": 20146}
CODES = {
    POTENTIAL: {**MAIN, "STR": 20001, "DEX": 20002, "INT": 20003, "LUK": 20004, "攻擊": 20011, "魔攻": 20012, "物防": 20013, "魔防": 20014,
                "HP": 20021, "MP": 20022, "移速": 20033, "跳躍力": 20034, "回復效果%": 20144, "火焰耐性": 20161, "冰冷耐性": 20162,
                "閃電耐性": 20163, "毒耐性": 20164, "神聖耐性": 20165, "PK 異常狀態%": 20142, "PK 擊退耐性%": 20143},
    STAT: {"STR": 10001, "DEX": 10002, "INT": 10003, "LUK": 10004, "攻擊": 10011, "魔攻": 10012, "物防": 10013, "魔防": 10014, "HP": 10021,
           "MP": 10022, "命中": 10031, "迴避": 10032, "移速": 10033, "跳躍力": 10034},
}
SLOTS, GRADE = 12002, 20301

# 官網的分類：中文 → 網址上的代號
PARTS = {
    "防具": {"頭盔": "Helmet", "上衣": "Top", "下衣": "Bottom", "套服": "Longcoat", "手套": "Gloves", "鞋子": "Shoes", "披風": "Cape", "盾牌": "Shield"},
    "飾品": {"耳環": "Earring", "臉飾": "FaceAccessory", "墜飾": "Pendant", "戒指": "Ring", "勳章": "Medal"},
    "武器": {"單手劍": "OnehandedSword", "雙手劍": "TwohandedSword", "單手斧": "OnehandedAxe", "雙手斧": "TwohandedAxe", "單手棍": "OnehandedClub",
             "雙手棍": "TwohandedClub", "槍": "Spear", "矛": "Polearm", "弓": "Bow", "弩": "Crossbow", "短杖": "Wand", "長杖": "Staff",
             "拳套": "Claw", "短劍": "Dagger", "指虎": "Knuckle", "火槍": "Gun", "雙刀": "Blade", "雙弩槍": "DualBowgun", "魔法箭": "MagicArrow"},
}
WHOLE = {"武器": "WEAPON", "防具": "ARMOUR", "飾品": "ACCESSORY", "盾牌": "Shield", "裝備": "Extended"}  # 「裝備」是手杖、狐狸珠那些
CATS = {**{label: code for group in PARTS.values() for label, code in group.items()}, **{f"所有{k}": WHOLE[k] for k in PARTS}}


def short(text):
    for a, b in SHORT:
        text = text.replace(a, b)
    return text


@functools.lru_cache(4096)
def read(line):
    """「DEX+9%」→（"DEX%", 9）。沒有數字的（例如「加工完成」）算 1。"""
    for pattern, name in SENTENCES:
        if m := re.fullmatch(pattern, line):
            return name, int(m[1])
    if m := re.fullmatch(r"(.+?) ?\+(\d+)(%?)\D*", line):
        return short(m[1]) + m[3], int(m[2])
    return short(line), 1


def _also(name):
    """全屬性也算四種能力值：「DEX%」要連「全屬性%」一起加。"""
    stem, tail = (name[:-1], "%") if name.endswith("%") else (name, "")
    return "全屬性" + tail if stem in FOUR else name


def lines(v, where):
    return v.potential if where == POTENTIAL else v.stats


def counts(line, kind):
    """這一行算不算在 kind 裡面。"""
    return read(line)[0] in (kind[1], _also(kind[1]))


def total(v, kind):
    """這一種裝備的 kind 加起來有多少。"""
    return sum(read(x)[1] for x in lines(v, kind[0]) if counts(x, kind))


def top(kind):
    """官網的條件最大能填多少，超過的它會直接不理。"""
    return 100 if kind[1].endswith("%") else 999


def amount(kind, n):
    """（"潛能", "DEX%"）、21 →「DEX 21%」。"""
    name = kind[1]
    return f"{name[:-1]} {n}%" if name.endswith("%") else f"{name} {n}"


class Filter(NamedTuple):
    """條件，全部都要符合。什麼都沒選就是全部。"""
    grade: str = ""  # 潛能等級
    slots: int | None = None  # 還能升級幾次
    least: tuple = ()  # ((種類, 至少多少), …)

    def fits(self, v):
        return ((not self.grade or (v.grade or GRADES[0]) == self.grade) and (self.slots is None or v.slots == self.slots)
                and all(total(v, k) >= n for k, n in self.least))

    def within(self, other):
        """符合這份條件的，是不是一定也符合 other。"""
        mine = dict(self.least)
        return (other.grade in ("", self.grade) and other.slots in (None, self.slots)
                and all(mine.get(k, 0) >= n for k, n in other.least))

    def has(self, kind):
        return any(k == kind for k, _ in self.least)

    def put(self, kind, n):
        """加上或改掉一個條件，n 是 0 就拿掉。"""
        least = dict(self.least)
        least[kind] = n
        return self._replace(least=tuple((k, m) for k, m in least.items() if m))

    def askable(self):
        """官網聽得懂的部分。拿掉一些之後找到的只會更多，剩下的自己挑。"""
        least = [(k, min(n, top(k))) for k, n in self.least if k[1] in CODES[k[0]]]
        if any(k[0] == POTENTIAL and k[1][:-1] in FOUR and k[1].endswith("%") for k, _ in least):
            least = [x for x in least if x[0] != (POTENTIAL, "全屬性%")]  # 官網不讓全屬性 % 跟 STR～LUK % 一起選
        room = MOST - bool(self.grade) - (self.slots is not None)
        return self._replace(least=tuple(least[:room]))

    def opt(self):
        """官網網址上的 opt。"""
        out = [(CODES[k[0]][k[1]], n, "") for k, n in self.least]
        if self.grade:
            out.append((GRADE, GRADES.index(self.grade), GRADES.index(self.grade)))
        if self.slots is not None:
            out.append((SLOTS, self.slots, self.slots))
        return ",".join(f"{code}:{low}:{high}" for code, low, high in sorted(out))

    def say(self):
        """給人看的寫法。"""
        out = [self.grade] if self.grade else []
        for k, n in self.least:
            out.append((f"{k[0]} " if k[0] == STAT else "") + (k[1] if n <= 1 else f"{amount(k, n)} 以上"))
        return "、".join(out + ([f"可升級 {self.slots} 次"] if self.slots is not None else []))


ANY = Filter()


def _order(where, name):
    known = list(CODES[where])
    return known.index(name) if name in known else len(known)


def kinds(variants, where):
    """清單裡有哪些種類可以挑，照固定的順序。每一種都一樣的不列，挑了也沒差。"""
    seen = {}
    for v in variants:
        for x in lines(v, where):
            name = read(x)[0]
            seen[name] = True
            if name in ("全屬性", "全屬性%"):
                seen.update({f"{s}{name[3:]}": True for s in FOUR})
    out = [(where, n) for n in sorted(seen, key=lambda n: (_order(where, n), n))]
    return out if where == POTENTIAL else [k for k in out if len({total(v, k) for v in variants}) > 1]


def ladder(variants, kind, picks, most=8):
    """「至少多少」有哪幾階：[(多少, 這一階最便宜的價格)]。階數太多就平均挑幾個。"""
    rest = picks.put(kind, 1)
    found = [(total(v, kind), v.low) for v in variants if rest.fits(v)]
    steps = sorted({n for n, _ in found})
    if len(steps) > most:
        steps = [steps[round(i * (len(steps) - 1) / (most - 1))] for i in range(most)]
    return [(n, min(low for m, low in found if m >= n)) for n in steps]

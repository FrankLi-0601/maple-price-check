"""看畫面：滑鼠指著的說明框在哪裡、名稱寫什麼、是官網上的哪一樣道具。

只看螢幕上的畫面，不送任何按鍵或滑鼠給遊戲，也不讀遊戲的記憶體。
"""
from __future__ import annotations

import ctypes
import json
import re
from ctypes import wintypes
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple

import numpy as np
import onnxruntime
from PIL import Image

ASSETS = Path(__file__).resolve().parent / "assets"

# 說明框是半透明的：框內的顏色 = 後面的背景 × 0.3 + 固定的深藍色（量自遊戲畫面，順序是 B、G、R）
SEE_THROUGH, TINT = 0.30, np.array([48, 20, 20])
SAME = 14  # 照上面的公式算，誤差在這以內就當作符合
# 背景再亮，框內也不會超過這個顏色，更亮的一定是字、圖示或分隔線
TEXT = SEE_THROUGH * 255 + TINT + 10


class Box(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int
    cut: bool  # 上緣超出遊戲畫面，看不到名稱


# ---------------------------------------------------------------- 抓螢幕

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32.GetDC.argtypes, user32.GetDC.restype = [wintypes.HWND], wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.MonitorFromPoint.argtypes, user32.MonitorFromPoint.restype = [wintypes.POINT, wintypes.DWORD], wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wintypes.UINT]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD)]


def pointer():
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def monitor_at(x, y):
    """那個位置所在的螢幕：(整個螢幕, 扣掉工作列的範圍)，都是 (左, 上, 右, 下)。"""
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info))
    return tuple((r.left, r.top, r.right, r.bottom) for r in (info.rcMonitor, info.rcWork))


def grab(area):
    """抓螢幕上 (左, 上, 右, 下) 這一塊，回傳 BGR 圖。看得到什麼就抓什麼，所以 VM 裡的遊戲也可以。"""
    x, y, w, h = area[0], area[1], area[2] - area[0], area[3] - area[1]
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        gdi32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020)  # SRCCOPY
        gdi32.SelectObject(mem, old)
        head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(head), 0)
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
    return np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, :3].copy()


# ---------------------------------------------------------------- 找說明框

PLAIN = TINT / (1 - SEE_THROUGH)  # 背景剛好是這個顏色時，框內框外看起來一樣，分不出邊界


def _votes(inside, outside):
    """每個像素對「這裡是邊界」投的票：符合公式 +1，不符合 -0.6，看不出差別的不算。"""
    fits = np.abs(inside - (SEE_THROUGH * outside + TINT)).max(-1) < SAME
    clear = np.abs(outside - PLAIN).max(-1) > 40
    return np.where(clear, np.where(fits, 1.0, -0.6), 0.0)


GAPS = (2, 3, 4, 6, 8)  # 邊框的粗細會跟著遊戲視窗放大，所以比較的距離試幾種


def _side_scores(im, gap, side, spots):
    """每個位置當作說明框那一側的邊界時，各列的票。回傳 (列, 位置)。side 是框內在哪個方向。"""
    e = np.asarray(spots)
    return _votes(im[:, e + gap * side], im[:, e - gap * side])


def _far_sides(im, side, spots):
    """邊界可能在哪裡：[(分數, 位置)]，分數高的在前面，最多三個。side 是框內在哪個方向。"""
    step = max(1, len(im) // 120)  # 隔幾列看一次就夠了，比較快
    votes = np.stack([_side_scores(im[::step], gap, side, spots) for gap in GAPS])
    total = np.where((votes > 0).any(0), 1.0, votes.min(0)).sum(0) * step  # 任何一種距離符合就算符合
    out = []
    while len(out) < 3:
        k = int(total.argmax())
        if total[k] < max(10, out[0][0] * 0.4 if out else 0):
            break
        near = np.flatnonzero(total >= 0.95 * total[k])  # 分數差不多的一小段，取中間
        out.append((float(total[k]), int(spots[int(np.median(near[np.abs(near - k) <= 8]))])))
        total[max(0, k - 16):k + 17] = -np.inf
    return out


def find_boxes(img, px, py):
    """滑鼠 (px, py) 指著的說明框，最可能的在前面，沒有就是空的。

    說明框有一個角貼著滑鼠：平常往右下長，右邊或下面放不下時改往左邊或上面長。
    後面的東西會透出來，有時看起來也像一條邊，所以可能有好幾個答案，讀了名稱才知道哪個對。
    """
    h, w = img.shape[:2]
    far = 1000  # 再大的說明框也不會超過這個距離
    x0, x1, y0, y1 = max(0, px - far), min(w, px + far), max(0, py - far), min(h, py + far)
    im = img[y0:y1, x0:x1].astype(np.float32)
    px, py = px - x0, py - y0
    h, w = im.shape[:2]
    slack = 26  # 滑鼠和那個角的誤差

    # 貼著滑鼠的那一側
    near = []
    for gap in GAPS:
        spots = np.arange(max(gap, px - slack), min(w - gap, px + slack + 1))
        if not len(spots):
            continue
        for side in (1, -1):  # 1：往右長，-1：往左長
            votes = _side_scores(im, gap, side, spots)
            for down in (True, False):
                start = max(0, py - slack) if down else min(h, py + slack)
                total = np.cumsum(votes[start:] if down else votes[:start][::-1], 0)
                if not len(total):
                    continue
                n = total.argmax(0)
                k = int(total[n, np.arange(len(spots))].argmax())
                score, n = float(total[n[k], k]), int(n[k]) + 1
                if score >= 15:  # 沒有說明框時幾乎都在 10 分以下
                    near.append((score, gap, side, int(spots[k]), down, (start, start + n) if down else (start - n, start)))

    # 對面那一側也要對得上才算數
    best, tried = None, []
    for score, gap, side, e, down, (top, bottom) in sorted(near, reverse=True):
        if any(side == s and down == d and abs(e - x) <= 8 for s, d, x in tried):
            continue  # 同一條邊，只是比較的距離不同
        if len(tried) == 3:
            break
        tried.append((side, down, e))
        wide = max(GAPS)
        spots = np.arange(e + 110, min(w - wide, e + far)) if side == 1 else np.arange(max(wide, e - far), e - 110)
        if len(spots):
            ends = _far_sides(im[top:bottom], -side, spots)
            if ends and ends[0][0] >= 0.2 * score and (best is None or score + ends[0][0] > best[0]):
                best = score + ends[0][0], gap, e, ends, down, top, bottom
    if best is None or best[0] < 40:
        return []
    _, gap, e, ends, down, top, bottom = best
    found = [_finish(im, gap, *sorted((e, end)), down, top, bottom, py, slack) for _, end in ends]
    boxes = [some[k] for k in range(4) for some in found if k < len(some)]
    boxes.sort(key=lambda b: title_row(im, b) is None)  # 名稱一定寫在正中間，上面沒有這種字的排後面
    return [Box(b.left + x0, b.top + y0, b.right + x0, b.bottom + y0, b.cut) for b in boxes]


def _finish(im, gap, left, right, down, top, bottom, py, slack):
    """左右兩側確定之後，找出上緣和下緣。回傳可能的說明框，最可能的在前面。"""
    h = im.shape[0]
    cols = slice(left + 8, right - 8)
    enough = 0.15 * (right - left)

    def edge(center, inside, room):  # 在剛才估的位置附近找最像的
        near_by = [(float(_votes(im[y + gap * inside, cols], im[y - gap * inside, cols]).sum()), y)
                   for y in range(max(gap, center - room), min(h - gap, center + room))]
        return max(near_by, default=(0.0, center))

    if down:  # 上緣就在滑鼠的高度（被別的面板蓋住、看不出邊界時，直接用滑鼠的位置）
        score, t = edge(py, 1, slack)
        tops = [(t if score >= enough else py, False)]
        score, b = edge(bottom, -1, 60)
    else:  # 下緣在滑鼠的高度，上緣是上面某處的一條橫線
        score, b = edge(py, -1, slack)
        line, t = edge(top, 1, 60)
        tops = [(t, False) if line >= enough else (max(0, top), True)]  # 找不到：上緣在畫面外面
        spots = np.arange(max(GAPS), tops[0][0] - 20)
        if len(spots):  # 剛才估的可能太低（那一段的背景剛好看不出邊界），上面再找找
            tops += [(t, False) for s, t in _far_sides(im[:, cols].swapaxes(0, 1), 1, spots) if s >= enough]
    if score >= enough:
        bottom = b
    return [Box(left, t, right, bottom, cut) for t, cut in tops if bottom - t >= 60]


def _rim(box):
    """邊框和它旁邊的寬度，這裡面不會有字。"""
    return max(5, round(0.025 * (box.right - box.left)))


def title_row(img, box):
    """名稱那一行：前面幾行裡第一個寫在正中間的。沒有就回傳 None。"""
    wide = box.right - box.left
    for row in text_rows(img, box)[:3]:
        t, b, l, r = row
        if t - box.top > 0.2 * wide:  # 太下面了，不會是名稱
            break
        if b - t > 0.12 * wide or l <= box.left + _rim(box) + 1 or r >= box.right - _rim(box) - 1:  # 太高，或頂到邊：不是一行字
            continue
        if abs((l + r) - (box.left + box.right)) <= 0.05 * wide:
            return row
    return None


# ---------------------------------------------------------------- 把字挖出來

def _long_runs(ink, longest):
    """橫向連續超過 longest 個亮點的地方。"""
    h, w = ink.shape
    edge = np.diff(np.pad(ink, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    rows, starts = np.nonzero(edge == 1)
    ends = np.nonzero(edge == -1)[1]
    out = np.zeros((h, w + 1), np.int32)
    long = ends - starts > longest
    np.add.at(out, (rows[long], starts[long]), 1)
    np.add.at(out, (rows[long], ends[long]), -1)
    return out.cumsum(1)[:, :w] > 0


def text_rows(img, box):
    """說明框裡每一行字的範圍 [(上, 下, 左, 右)]，由上到下。圖示和分隔線不算。"""
    part = img[box.top:box.bottom, box.left:box.right].astype(np.float32)
    ink = (part > TEXT).any(-1)
    ink[:, :_rim(box)] = ink[:, -_rim(box):] = False
    ink[:5] = False
    ink &= ~_long_runs(ink, max(24, (box.right - box.left) // 9))  # 一整片亮的是圖示或別的面板，不是筆畫
    side = round((box.right - box.left) * 0.07)
    count = ink[:, side:-side].sum(1)  # 遊戲的游標剛好壓在角落，找每一行的高度時不看兩側
    rows, start = [], None
    for y, n in enumerate([*count, 0]):
        if n >= 3 and start is None:
            start = y
        elif n < 3 and start is not None:
            if y - start >= 7:
                left, right = _main_part(ink[start:y].sum(0), 1.2 * (y - start))
                rows.append((box.top + start, box.top + y, box.left + left, box.left + right))
            start = None
    return rows


def _main_part(count, space):
    """一行裡字最多的那一段。隔得比 space 還遠的是別的東西（游標、透出來的亮點）。"""
    xs = np.flatnonzero(count)
    parts = np.split(xs, np.flatnonzero(np.diff(xs) > space) + 1)
    best = max(parts, key=lambda p: count[p].sum())
    return int(best[0]), int(best[-1]) + 1


def cut_out(img, row):
    """切出一行字，回傳灰階圖（字是亮的，透出來的背景全部去掉）。"""
    t, b, l, r = row
    part = img[max(0, t - 3):b + 3, max(0, l - 5):r + 5].astype(np.float32)
    light = np.clip((part - (TEXT - 10)).max(-1), 0, None)
    return np.clip(light * (255 / max(1.0, float(light.max()))), 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- 讀字

class Reader:
    """把一行字的圖變成文字。用的是 PP-OCRv6 的小模型，在自己電腦上跑。"""

    def __init__(self, path=ASSETS / "reader.onnx", threads=4):
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = threads, 1
        o.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])
        letters = self.session.get_modelmeta().custom_metadata_map["character"].split("\n")
        self.letters = ["", *letters, " "]  # 第 0 個是「沒有字」
        self.number = {c: i for i, c in enumerate(self.letters) if c}

    def look(self, gray, space=0):
        """每個位置是每個字的機率（取對數）。space 是上下多留幾點空白。"""
        gray = np.pad(gray, ((space, space), (6, 6)))
        h, w = gray.shape
        big = Image.fromarray(gray).resize((max(16, round(w * 48 / h)), 48), Image.BICUBIC)
        x = np.asarray(big, np.float32) / 127.5 - 1
        out = self.session.run(None, {"x": np.repeat(x[None, None], 3, 1)})[0][0]
        return np.log(np.maximum(out, 1e-7))

    def text(self, logs):
        best = logs.argmax(1)
        return "".join(self.letters[i] for k, i in enumerate(best) if i and (k == 0 or best[k - 1] != i))

    def likely(self, logs, text):
        """這張圖寫的是 text 的機率（取對數），越接近 0 越像。"""
        ids = [self.number.get(c) for c in text]
        rare = logs.min(1).mean()  # 模型不認得的字，當作很不像
        states = [0]
        for i in ids:
            states += [i, 0]
        cols = np.stack([np.full(len(logs), rare) if i is None else logs[:, i] for i in states], 1)
        score = np.full(len(states), -np.inf)
        score[0], score[1] = cols[0, 0], cols[0, 1]
        skip = np.array([k >= 2 and states[k] != 0 and states[k] != states[k - 2] for k in range(len(states))])
        for row in cols[1:]:
            one = np.concatenate(([-np.inf], score[:-1]))
            two = np.where(skip, np.concatenate(([-np.inf, -np.inf], score[:-2])), -np.inf)
            score = np.logaddexp(np.logaddexp(score, one), two) + row
        return float(np.logaddexp(score[-1], score[-2]))


# ---------------------------------------------------------------- 對照道具名稱

def plain(s):
    """比對時不管空格、括號和標點。"""
    return re.sub(r"[\s\[\]【】〔〕()（）「」『』<>〈〉《》\-_.,，。:：;'\"|·・~～]", "", s).lower()


class Item(NamedTuple):
    zh: str
    ko: str


class Match(NamedTuple):
    item: Item
    score: float  # 0～1，字面有多像
    fit: float = 0.0  # 畫面上寫的就是這個名稱的機率（取對數），越接近 0 越像


# 用真的遊戲畫面量過：認對的都在 -7 以上，差一個字的在 -16 以下，亂猜的在 -50 以下
SURE, MAYBE, APART = -12, -25, 8


class Names:
    """官網上所有的道具。"""

    def __init__(self, rows):
        self.items = [Item(zh, ko) for zh, ko in rows]
        self.plain = [plain(i.zh) for i in self.items]

    @classmethod
    def load(cls, *paths):
        for p in paths:
            try:
                return cls(json.loads(Path(p).read_text("utf-8"))["names"])
            except (OSError, ValueError, KeyError):
                continue
        raise FileNotFoundError("找不到道具名稱清單")

    def nearest(self, text, count=40):
        t = plain(text)
        if not t:
            return []
        letters = set(t)
        rough = sorted(range(len(self.plain)), key=lambda k: -len(letters & set(self.plain[k])) / (len(letters | set(self.plain[k])) or 1))[:400]
        scored = [Match(self.items[k], SequenceMatcher(None, t, self.plain[k], autojunk=False).ratio()) for k in rough]
        return sorted(scored, key=lambda m: -m.score)[:count]

    def search(self, words, count=30):
        """使用者自己打字找：每個字都要有，照順序的、短的排前面。"""
        parts = [plain(w) for w in words.split() if plain(w)]
        if not parts:
            return []
        whole = "".join(parts)
        out = []
        for item, name in zip(self.items, self.plain):
            if all(p in name for p in parts):
                rank = 0 if name == whole else 1 if whole in name else 2
            elif all(c in name for c in whole) and self._in_order(whole, name):
                rank = 3
            else:
                continue
            out.append((rank, len(name), item))
        return [i for *_, i in sorted(out)[:count]]

    @staticmethod
    def _in_order(letters, name):
        at = -1
        for c in letters:
            at = name.find(c, at + 1)
            if at < 0:
                return False
        return True


class Seen(NamedTuple):
    state: str  # ok、none（沒有說明框）、cut（名稱超出畫面）、unsure（認不出來）
    text: str = ""
    matches: tuple = ()
    box: Box | None = None


def best_names(gray, reader, names):
    """這一行字讀起來是什麼、最可能是哪些道具（最像的在前面）。"""
    looks = [reader.look(gray, space) for space in (3, 0)]  # 上下留白不同，讀兩次互相補
    # 強化過的裝備，名稱後面會寫「(+3)」，那不是名稱；但也有道具的名稱本來就是「SP重置卷軸(1)」，所以兩種都試
    texts = [re.fullmatch(r"(.*?)(\s*[(（〔【\[]\s*[+＋]?\s*\d+\s*[)）〕】\]]?)?\s*", reader.text(x)).groups("") for x in looks]
    near = {}
    for text in {t for name, plus in texts for t in (name, name + plus)}:
        for m in names.nearest(text):
            if m.score >= 0.34 and m.score > near.get(m.item, 0):
                near[m.item] = m.score

    def fit(name):
        """這張圖寫的就是這個名稱的機率（兩次的平均）。"""
        return sum(max(reader.likely(x, name + end) for end in {"", plus}) for x, (_, plus) in zip(looks, texts)) / len(looks)

    # 字面差不多像的，再拿圖跟每個名稱比一次
    found = sorted((Match(i, near[i], fit(i.zh)) for i in near), key=lambda m: -m.fit)
    return "".join(texts[0]).strip(), found[:4]


def identify(img, px, py, reader, names):
    """滑鼠指著的是什麼道具。"""
    first, tried = None, set()
    for box in find_boxes(img, px, py):
        row = title_row(img, box)
        if row not in tried:
            tried.add(row)
            seen = _read_box(img, box, row, reader, names)
            if seen.state == "ok":
                return seen
            first = first or seen
    return first or Seen("none")


def _read_box(img, box, row, reader, names):
    if row is None:
        return Seen("cut" if box.cut else "unsure", box=box)
    text, matches = best_names(cut_out(img, row), reader, names)
    matches = tuple(matches)
    if matches:
        best = matches[0].fit
        second = next((m.fit for m in matches if m.item.zh != matches[0].item.zh), -99)
        if best >= SURE or best >= MAYBE and best - second >= APART:
            return Seen("ok", text, matches, box)
    # 第一行就是「(稀有道具)」或需求等級，代表名稱在畫面外面
    hidden = box.cut or re.match(r"[(（]?(一般|特殊|稀有|罕見|傳說)道具|REQ", text)
    return Seen("cut" if hidden else "unsure", text, matches, box)
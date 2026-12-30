"""認道具：用真的遊戲畫面（只留說明框附近），放大縮小成不同的遊戲視窗大小再測一次。"""
import json
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from _path import SAMPLES
import game_eyes as eyes

NOTES = SAMPLES / "boxes.json"  # 每張圖裡滑鼠在哪裡、應該認出什麼
NOTES = json.loads(NOTES.read_text("utf-8")) if NOTES.exists() else {}
reader = eyes.Reader()
names = eyes.Names.load(eyes.ASSETS / "names.json")


def look(file, scale=1.0, around=0):
    """around：在外面再包一圈別的東西，模擬遊戲視窗不在螢幕角落。"""
    img = Image.open(SAMPLES / file).convert("RGB")
    x, y = NOTES[file]["pointer"]
    if scale != 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.BILINEAR)
    a = np.asarray(img)[:, :, ::-1]
    x, y = round(x * scale), round(y * scale)
    if around:
        big = np.full((a.shape[0] + 2 * around, a.shape[1] + 2 * around, 3), (120, 90, 60), np.uint8)
        big[around - 30:around, around:-around] = 235  # 視窗的標題列
        big[around:-around, around:-around] = a
        a, x, y = big, x + around, y + around
    return eyes.identify(a, x, y, reader, names)


@unittest.skipUnless(NOTES, "真的遊戲截圖只留在作者的電腦，沒有放上 GitHub")
class Boxes(unittest.TestCase):
    def check(self, scale=1.0, around=0):
        for file, note in NOTES.items():
            with self.subTest(file=file):
                seen = look(file, scale, around)
                self.assertEqual(seen.matches[0].item.zh if seen.state == "ok" else seen.state, note["want"], seen.text)

    def test_as_recorded(self):  # 遊戲視窗 1460×822
        self.check()

    def test_not_in_the_corner(self):
        self.check(around=80)

    def test_small_window(self):  # 960×540
        self.check(0.657)

    def test_medium_window(self):  # 1280×720
        self.check(0.876)

    def test_full_hd(self):  # 1920×1080
        self.check(1.314)

    def test_big_window(self):  # 2560×1440
        self.check(1.752)

    def test_similar_books(self):
        """差一個數字也要分得出來。"""
        for file, note in NOTES.items():
            if "技能書" in note["want"]:
                best, second = look(file).matches[:2]
                self.assertEqual((best.item.zh, second.item.zh), ("[技能書]無雙劍舞 20", "[技能書]無雙劍舞 30"))


class Text(unittest.TestCase):
    def test_numbers_in_brackets(self):
        """「(+3)」是強化次數，不是名稱；「(1)」有可能就是名稱的一部分。"""
        font = ImageFont.truetype(r"C:\Windows\Fonts\mingliu.ttc", 21)
        for written, want in (("SP重置卷軸(1)", "SP重置卷軸(1)"), ("SP重置卷軸(3)", "SP重置卷軸(3)"), ("太極扇 (+7)", "太極扇"), ("芭樂 (+4)", "芭樂")):
            im = Image.new("L", (400, 40))
            ImageDraw.Draw(im).text((20, 8), written, font=font, fill=255)
            text, found = eyes.best_names(np.asarray(im.crop(im.getbbox())), reader, names)
            self.assertEqual(found[0].item.zh, want, text)
            self.assertGreater(found[0].fit, eyes.SURE, written)

    def test_blank_picture(self):
        for value in (0, 128, 255):
            img = np.full((400, 600, 3), value, np.uint8)
            self.assertEqual(eyes.identify(img, 300, 200, reader, names).state, "none")

    def test_pointer_at_the_very_edge(self):
        img = np.random.default_rng(3).integers(0, 255, (300, 300, 3), dtype=np.uint8)
        for x, y in ((0, 0), (299, 299), (0, 299), (299, 0)):
            self.assertEqual(eyes.identify(img, x, y, reader, names).state, "none")


class Search(unittest.TestCase):
    def first(self, words):
        found = names.search(words)
        return found[0].zh if found else None

    def test_exact_first(self):
        self.assertEqual(self.first("太極扇"), "太極扇")
        self.assertEqual(self.first("超級藥水"), "超級藥水")

    def test_parts_in_any_order(self):
        self.assertEqual(self.first("30 無雙"), "[技能書]無雙劍舞 30")

    def test_letters_in_between(self):
        self.assertIn("[技能書]無雙劍舞 20", [i.zh for i in names.search("無劍20")])

    def test_nothing(self):
        self.assertEqual(names.search("   "), [])
        self.assertEqual(names.search("這個一定沒有啦"), [])


if __name__ == "__main__":
    unittest.main()

"""畫出 assets/icon.ico：田字格裡的綠色「價」，跟藥水計時的紅色「拼」是一組的。平常不用執行。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

GREEN, PALE = (0, 128, 60), (150, 210, 170)


def draw(size):
    n = size * 8  # 畫大張再縮小，邊緣才平滑
    img = Image.new("RGB", (n, n), "white")
    d = ImageDraw.Draw(img)
    if size >= 48:  # 小圖示畫格線只會糊成一團
        step, w = n / 24, max(1, n // 110)
        for i in range(24):
            a, b = i * step, (i + 0.55) * step
            for line in ((a, n / 2, b, n / 2), (n / 2, a, n / 2, b), (a, a, b, b), (a, n - a, b, n - b)):
                d.line(line, fill=PALE, width=w)
    font = ImageFont.truetype(r"C:\Windows\Fonts\kaiu.ttf", round(n * 0.92))
    d.text((n / 2, n / 2), "價", font=font, fill=GREEN, anchor="mm", stroke_width=round(n * (0.012 if size >= 48 else 0.022)),
           stroke_fill=GREEN)
    d.rectangle((0, 0, n - 1, n - 1), outline=GREEN, width=round(n * (0.02 if size >= 48 else 0.05)))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    sizes = (256, 128, 64, 48, 32, 24, 20, 16)
    pics = [draw(s) for s in sizes]
    pics[0].save(Path(__file__).resolve().parent.parent / "assets" / "icon.ico",
                 sizes=[(s, s) for s in sizes], append_images=pics[1:])

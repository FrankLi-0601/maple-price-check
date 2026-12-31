"""可愛的外觀要用的圖：圓角的按鈕和框、可以點的小圓片、吉祥物。都是程式畫的，沒有用遊戲裡的圖。"""
import ctypes
import functools
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageTk

FILE = Path(__file__).resolve().parent / "assets" / "round.ttf"
FAMILY = "jf-openhuninn-2.1"
BIG = 4  # 先畫大再縮小，邊緣才會平滑


def add_font():
    """讓這個程式可以用附的圓體字，不用安裝到 Windows。"""
    return bool(ctypes.windll.gdi32.AddFontResourceExW(str(FILE), 0x10, 0))


def rounded(w, h, r, fill, edge=None, line=0, behind=None):
    im = Image.new("RGBA", (w * BIG, h * BIG), behind or (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * BIG - 1, h * BIG - 1), r * BIG, fill, edge, round(line * BIG))
    return im.resize((w, h), Image.LANCZOS)


@functools.lru_cache(8)
def _font(size):
    return ImageFont.truetype(str(FILE), size)


def pill(text, size, fill, ink, edge, scale):
    """一顆圓圓的條件。"""
    pad, h, font = round(8 * scale), round(22 * scale), _font(size * BIG)
    w = round(font.getlength(text) / BIG) + pad * 2
    im = Image.new("RGBA", (w * BIG, h * BIG), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, w * BIG - 3, h * BIG - 3), h * BIG // 2, fill, edge, round(1.2 * scale * BIG))
    d.text((w * BIG / 2, h * BIG / 2), text, font=font, fill=ink, anchor="mm")
    return im.resize((w, h), Image.LANCZOS)


def cat(size, mood="happy"):
    """抱著楓幣的小貓。mood：happy 開心、look 正在找、sad 找不到。"""
    n = size * BIG / 100
    im = Image.new("RGBA", (size * BIG, size * BIG), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    p = lambda *xy: [v * n for v in xy]  # noqa: E731
    fur, dark, pink, line = "#fff6ea", "#6b4a4f", "#ffb0c0", round(3 * n)
    for ear, inner in (((14, 46, 20, 8, 46, 24), (21, 32, 24, 17, 37, 25)), ((86, 46, 80, 8, 54, 24), (79, 32, 76, 17, 63, 25))):
        d.polygon(p(*ear), fur)
        d.line(p(*ear), dark, line, "curve")
        d.polygon(p(*inner), pink)
    d.ellipse(p(24, 60, 76, 104), fur, dark, line)
    d.ellipse(p(9, 20, 91, 80), fur, dark, line)
    d.polygon(p(24, 26, 44, 21, 40, 38, 30, 38), "#ffc98a")
    for x in (31, 69):
        if mood == "happy":
            d.arc(p(x - 6, 45, x + 6, 57), 190, 350, dark, line)
        else:
            d.ellipse(p(x - 4.5, 44, x + 4.5, 55), dark)
            d.ellipse(p(x - 2.5, 45.5, x + 0.8, 49), "white")
        d.ellipse(p(x + (-14 if x < 50 else 2), 56, x + (-2 if x < 50 else 14), 63), pink)
    if mood == "sad":
        d.arc(p(45, 60, 55, 68), 200, 340, dark, line)
    else:
        d.arc(p(42, 54, 50, 63), 10, 170, dark, line)
        d.arc(p(50, 54, 58, 63), 10, 170, dark, line)
    d.ellipse(p(36, 70, 64, 98), "#ffd257", "#c98a1b", line)
    d.text((50 * n, 84 * n), "楓", font=_font(round(17 * n)), fill="#a5690b", anchor="mm")
    for x in (28, 60):
        d.ellipse(p(x, 77, x + 12, 88), fur, dark, line)
    return im.resize((size, size), Image.LANCZOS)


def photo(root, im):
    return ImageTk.PhotoImage(im, master=root)


def shape(window, r):
    """把小視窗的四個角變圓。"""
    window.update_idletasks()
    w, h = window.winfo_width(), window.winfo_height()
    make = ctypes.windll.gdi32.CreateRoundRectRgn
    make.restype = ctypes.c_void_p
    ctypes.windll.user32.SetWindowRgn(ctypes.c_void_p(int(window.wm_frame(), 16)), ctypes.c_void_p(make(0, 0, w + 1, h + 1, r * 2, r * 2)), True)


def dress(root, s, C, px):
    """按鈕、輸入框、分頁換成圓的。圖要留著參照，不然會消失。"""
    keep = root.cute = []
    r, n = px(11), px(30)

    def box(name, fill, edge, *states, behind=C.card):
        make = lambda f, e: keep.append(photo(root, rounded(n, n, r, f, e, 1.5 * px(100) / 100, behind))) or keep[-1]  # noqa: E731
        s.element_create(name, "image", make(fill, edge), *[(state, make(f, e)) for state, f, e in states], border=r, sticky="nswe", padding=0)

    box("Cute.button", C.chip, C.edge, ("active", C.hover, C.accent))
    box("Cute.main", C.accent, C.accent, ("active", C.price, C.price))
    box("Cute.field", C.field, C.edge, ("focus", C.field, C.accent))
    a = px(20)
    arrow = Image.new("RGBA", (a * BIG, a * BIG), (0, 0, 0, 0))
    ImageDraw.Draw(arrow).line([v * a * BIG for v in (0.28, 0.42, 0.5, 0.62, 0.72, 0.42)], C.accent, px(2) * BIG, "curve")
    keep.append(photo(root, arrow.resize((a, a), Image.LANCZOS)))
    s.element_create("Cute.arrow", "image", keep[-1], sticky="", padding=0)
    for style, name in (("TButton", "Cute.button"), ("Main.TButton", "Cute.main")):
        s.layout(style, [(name, {"sticky": "nswe", "children": [("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
    s.layout("TEntry", [("Cute.field", {"sticky": "nswe", "children": [("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    s.layout("TCombobox", [("Cute.field", {"sticky": "nswe", "children": [("Cute.arrow", {"side": "right", "sticky": ""}),
                                                                           ("Combobox.padding", {"sticky": "nswe", "children": [("Combobox.textarea", {"sticky": "nswe"})]})]})])
    s.configure("TEntry", padding=(px(9), px(5)))
    s.configure("TCombobox", padding=(px(9), px(5)), arrowsize=px(13), background=C.field, bordercolor=C.field, lightcolor=C.field, darkcolor=C.field)
    s.map("TCombobox", bordercolor=[], lightcolor=[], background=[])
    s.configure("TButton", padding=(px(12), px(6)))
    s.configure("Main.TButton", padding=(px(12), px(6)))
    top = Image.new("RGBA", (n, n), C.page)
    top.alpha_composite(rounded(n, n * 2, r, C.card, behind=(0, 0, 0, 0)).crop((0, 0, n, n)))
    keep += [photo(root, Image.new("RGBA", (n, n), C.page)), photo(root, top)]
    s.element_create("Cute.tab", "image", keep[-2], ("selected", keep[-1]), border=(r, r, r, 2), sticky="nswe", padding=0)
    s.layout("TNotebook.Tab", [("Cute.tab", {"sticky": "nswe", "children": [("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [("Notebook.label", {"side": "top", "sticky": ""})]})]})])
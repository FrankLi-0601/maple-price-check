"""外觀：可愛、深色、淺色三組顏色，還有按鈕、分頁這些元件的樣子。"""
import ctypes
from tkinter import ttk
from types import SimpleNamespace

import cute

PLAIN = "Microsoft JhengHei UI"
THEMES = {
    "可愛": dict(page="#ffdbe5", card="#fffaf4", field="#ffffff", line="#ffd3de", edge="#ffc2d1", ink="#5b4147", soft="#a98a91", accent="#ff7d9f", on="#ffffff",
                 link="#4f93cf", price="#f2557f", bad="#e0455f", up="#ef5a6f", down="#3fa878", hover="#ffeaf0", chip="#ffeef3", off="#d9c5c9",
                 tip="#fff0b8", tip_ink="#7a5600", grades={"特殊": "#4f93dd", "稀有": "#a566d6", "罕見": "#d18a00"}, cute=True),
    "深色": dict(page="#1b1d23", card="#24272f", field="#2f333d", line="#3a3f4b", edge="#4a5060", ink="#e9ebf0", soft="#9aa1b0", accent="#ff9f45", on="#221503",
                 link="#7db7ff", price="#ffb454", bad="#ff7b72", up="#ff7b72", down="#5fcf8b", hover="#313642", chip="#323743", off="#626977",
                 tip="#4a3a1c", tip_ink="#ffdf9e", grades={"特殊": "#6cb2ff", "稀有": "#cf97ff", "罕見": "#ffd257"}),
    "淺色": dict(page="#f3f4f7", card="#ffffff", field="#ffffff", line="#e4e7ec", edge="#c3c9d4", ink="#22252c", soft="#6d7482", accent="#d9630f", on="#ffffff",
                 link="#1a63c5", price="#cf4a08", bad="#c62828", up="#c62828", down="#23803c", hover="#fdf0e5", chip="#eef0f4", off="#a9afba",
                 tip="#fff1d6", tip_ink="#6b4300", grades={"特殊": "#1976d2", "稀有": "#7b1fa2", "罕見": "#a87400"}),
}
C = SimpleNamespace(cute=False, font=PLAIN, **THEMES["深色"])  # 現在用的顏色


def dress(root, name, scale):
    """開視窗時選一組顏色，套到所有元件上。"""
    C.__dict__.update({"cute": False, "font": PLAIN, **THEMES[name]})
    if C.cute and cute.add_font():
        C.font = cute.FAMILY
    FONT = C.font
    px = lambda n: round(n * scale)  # noqa: E731
    root.configure(bg=C.page)
    root.option_add("*Font", (FONT, 10))
    for what, colour in (("background", C.field), ("foreground", C.ink), ("selectBackground", C.accent), ("selectForeground", C.on)):
        root.option_add(f"*TCombobox*Listbox.{what}", colour)
    s = ttk.Style(root)
    s.theme_use("clam")  # Windows 預設的那種不能換顏色
    s.configure(".", font=(FONT, 10), background=C.card, foreground=C.ink, bordercolor=C.line, lightcolor=C.card, darkcolor=C.card, troughcolor=C.card,
                focuscolor=C.card, insertcolor=C.ink, selectbackground=C.accent, selectforeground=C.on)
    s.configure("Status.TLabel", background=C.page)
    s.configure("TNotebook", background=C.page, borderwidth=0, tabmargins=0, bordercolor=C.page, lightcolor=C.page, darkcolor=C.page)
    s.configure("TNotebook.Tab", background=C.page, foreground=C.soft, padding=(px(14), px(7)), borderwidth=0, bordercolor=C.page, lightcolor=C.page)
    s.map("TNotebook.Tab", background=[("selected", C.card)], foreground=[("selected", C.accent), ("active", C.ink)],
          lightcolor=[("selected", C.card)], bordercolor=[("selected", C.card)], padding=[("selected", (px(14), px(7)))], expand=[("selected", 0)])
    s.configure("TButton", background=C.chip, foreground=C.ink, bordercolor=C.chip, lightcolor=C.chip, darkcolor=C.chip, padding=(px(10), px(4)), relief="flat")
    s.map("TButton", background=[("active", C.hover)], bordercolor=[("active", C.accent)], lightcolor=[("active", C.hover)], darkcolor=[("active", C.hover)])
    s.configure("Main.TButton", background=C.accent, foreground=C.on, bordercolor=C.accent, lightcolor=C.accent, darkcolor=C.accent, font=(FONT, 10, "bold"))
    s.map("Main.TButton", background=[("active", C.price)], lightcolor=[("active", C.price)], darkcolor=[("active", C.price)])
    for kind in ("TEntry", "TCombobox"):
        s.configure(kind, fieldbackground=C.field, foreground=C.ink, bordercolor=C.edge, lightcolor=C.field, darkcolor=C.field, padding=px(4),
                    background=C.field, arrowcolor=C.soft, arrowsize=px(12), relief="flat")
        s.map(kind, bordercolor=[("focus", C.accent)], lightcolor=[("focus", C.field)], fieldbackground=[("readonly", C.field)], foreground=[("readonly", C.ink)],
              background=[("active", C.hover)], arrowcolor=[("active", C.ink)], selectbackground=[("readonly", C.field)], selectforeground=[("readonly", C.ink)])
    s.configure("TCheckbutton", indicatorbackground=C.field, indicatorforeground=C.accent, upperbordercolor=C.edge, lowerbordercolor=C.edge, indicatormargin=px(4))
    s.map("TCheckbutton", background=[("active", C.card)], indicatorbackground=[("active", C.field)])
    s.configure("TSeparator", background=C.line)
    s.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    s.configure("Vertical.TScrollbar", background=C.edge, troughcolor=C.card, bordercolor=C.card, lightcolor=C.edge, darkcolor=C.edge, width=px(8), arrowsize=px(8), gripcount=0)
    s.map("Vertical.TScrollbar", background=[("active", C.soft)], lightcolor=[("active", C.soft)], darkcolor=[("active", C.soft)])

    if C.cute:
        cute.dress(root, s, C, px)
        s.configure("Vertical.TScrollbar", background=C.line, lightcolor=C.line, darkcolor=C.line, width=px(6))


def title_bar(root):
    """深色時，視窗最上面那條也用深色。舊的 Windows 不支援就算了。"""
    dark = ctypes.c_int(C.page < "#8")
    try:
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(root.wm_frame(), 16)), 20, ctypes.byref(dark), 4)
    except OSError:
        pass
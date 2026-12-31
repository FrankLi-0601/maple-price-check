"""楓之谷查價：滑鼠指著遊戲裡的道具，按一下快捷鍵，旁邊跳出官網交易所現在的價格。

只看螢幕、只開官網的一般網頁，不會送任何按鍵或滑鼠給遊戲。
"""
import ctypes
import json
import os
import queue
import threading
import time
import tkinter as tk
import webbrowser
from ctypes import wintypes
from pathlib import Path
from tkinter import messagebox, ttk

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except OSError:
    pass

from PIL import Image

import game_eyes as eyes
import updater
from cube import Cubes, Want
from gear import ANY, CATS, CODES, GRADES, POTENTIAL, Filter, top
from market import Found, Market, Result, address
import cute
from look import THEMES, C, dress, title_bar
from view import PriceView, money

TITLE = "楓之谷查價"
HOME = Path(os.environ.get("PRICE_CHECK_HOME") or Path(os.environ["LOCALAPPDATA"]) / "maple-price-check")
SETTINGS = HOME / "settings.json"
PICTURES = HOME / "pictures"
PAD = (18, 14)  # 分頁裡面四周留的空白
DEFAULTS = {"hotkey": "F9", "keep": True, "cube": {}, "find": {}, "look": "可愛"}
KEEP_PICTURES = 20  # 看不懂的畫面最多留幾張
SIGHT = 1000  # 抓滑鼠上下左右這麼遠的畫面，說明框不會比這更大
# F12 是 Windows 留給除錯工具的，不能用
KEYS = {**{f"F{n}": 0x6F + n for n in range(1, 12)}, "`（數字 1 左邊）": 0xC0, "Pause": 0x13, "Scroll Lock": 0x91}
UP_PRICE = (990, 9900, 11)  # 奇幻方塊用 UP 買：一顆、一組、一組幾顆
CHECK_AGAIN = 6 * 3600  # 秒。開著不關時，隔這麼久看一次有沒有新版
RETRY = 300  # 秒。檢查失敗（例如剛好斷線）時，隔這麼久再試

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowLongPtrW.argtypes, user32.GetWindowLongPtrW.restype = [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


class Hotkey(threading.Thread):
    """等使用者按快捷鍵。按下去的當下就把滑鼠附近的畫面抓下來，之後畫面怎麼變都沒關係。"""

    def __init__(self, tell):
        super().__init__(daemon=True, name="hotkey")
        self.tell, self.ready = tell, threading.Event()
        self.start()
        self.ready.wait(5)

    def use(self, key):
        user32.PostThreadMessageW(self.thread, 0x8000, KEYS[key], 0)  # WM_APP

    def close(self):
        """把快捷鍵還回去。更新後重開的新版馬上就要用。"""
        user32.PostThreadMessageW(self.thread, 0x0012, 0, 0)  # WM_QUIT
        self.join(2)

    def run(self):
        self.thread = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # 讓這個執行緒開始可以收訊息
        self.ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x8000:
                user32.UnregisterHotKey(None, 1)
                self.tell("hotkey", bool(user32.RegisterHotKey(None, 1, 0x4000, msg.wParam)))  # 按住不放只算一次
            elif msg.message == 0x0312:  # WM_HOTKEY
                self.tell("key", look_here())
        user32.UnregisterHotKey(None, 1)


def look_here():
    """(滑鼠位置, 抓到的範圍, 圖)"""
    x, y = eyes.pointer()
    (left, top, right, bottom), _ = eyes.monitor_at(x, y)
    area = max(left, x - SIGHT), max(top, y - SIGHT), min(right, x + SIGHT), min(bottom, y + SIGHT)
    return (x, y), area, eyes.grab(area)


class Eyes(threading.Thread):
    """在背景認畫面上的道具，不讓視窗卡住。"""

    def __init__(self, tell):
        super().__init__(daemon=True, name="eyes")
        self.tell, self.jobs = tell, queue.Queue()
        self.start()

    def run(self):
        try:
            reader = eyes.Reader()
            names = eyes.Names.load(eyes.ASSETS / "names.json")
        except Exception as e:
            self.tell("broken", f"{type(e).__name__}: {e}")
            return
        self.tell("names", names)
        while True:
            where, picture, turns = self.jobs.get()
            self.tell("seen", (where, *self.look(picture, turns, reader, names)))

    def look(self, picture, turns, reader, names):
        """picture 是按下去當時的 look_here()，None 是要重新抓。沒看到說明框就再看，最多看 turns 次，因為它可能慢一點才跳出來。"""
        while True:
            if picture is None:
                time.sleep(0.12)
                picture = look_here()
            (x, y), area, img = picture
            try:
                seen = eyes.identify(img, x - area[0], y - area[1], reader, names)
            except Exception as e:  # 一張看不懂不要讓整個工具停掉
                seen = eyes.Seen("unsure", f"{type(e).__name__}")
            turns -= 1
            if seen.state != "none" or turns <= 0 or not self.jobs.empty():
                return *picture, seen
            picture = None


def watch_updates(tell):
    """在背景看有沒有新版，有就說一聲。使用者按了才會下載。"""
    for _ in range(20):  # 剛更新完時，舊的那個可能還沒完全結束
        if updater.remove_old():
            break
        time.sleep(1)
    while True:
        wait = CHECK_AGAIN
        try:
            info = updater.check()
            if info:
                tell("new_version", info)
                return
        except Exception as e:  # 不影響查價，記下來就好
            wait = RETRY
            HOME.mkdir(parents=True, exist_ok=True)
            (HOME / "update-error.txt").write_text(f"{time.ctime()} {e!r}\n", "utf-8")
        time.sleep(wait)


class Popup:
    """跳在道具旁邊的小視窗。不會搶走遊戲的鍵盤，點它的時候也一樣。"""

    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root, bg=C.edge)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Frame(w, bg=C.accent, height=round(3 * app.scale)).pack(fill="x")
        frame = tk.Frame(w, bg=C.card)
        frame.pack(padx=1, pady=(0, 1))
        tk.Button(frame, text="✕", bd=0, bg=C.card, fg=C.soft, activebackground=C.hover, activeforeground=C.ink, font=(C.font, 11), takefocus=0,
                  command=self.close).place(relx=1.0, x=-round(14 * app.scale), y=round(8 * app.scale), anchor="ne")
        self.view = PriceView(frame, app.actions(self))
        self.view.pack()
        frame.winfo_children()[0].lift()
        if C.cute:
            k = app.scale
            self.cats = {m: cute.photo(w, cute.cat(round(58 * k), m)) for m in ("happy", "look", "sad")}
            self.cat = tk.Label(frame, bg=C.card, bd=0, image=self.cats["happy"])
            self.view.moved = lambda first: (self.cat.place_forget() if first > 0 else
                                             self.cat.place(relx=1.0, x=-round(38 * k), y=round(6 * k), anchor="ne"))  # 往下捲時躲起來，不要擋到字
            self.view.moved(0)
        w.update_idletasks()
        self.hwnd = int(w.wm_frame(), 16)
        style = user32.GetWindowLongPtrW(self.hwnd, -20)
        user32.SetWindowLongPtrW(self.hwnd, -20, style | 0x08000000 | 0x80)  # 不要變成使用中的視窗、不要出現在工作列
        self.open, self.spot, self.box, self.timer, self.top = False, None, None, None, None

    def show(self, where, box=None, seconds=None):
        """where 是滑鼠的位置；box 是說明框在螢幕上的範圍，跳在它旁邊才不會蓋住。"""
        self.spot, self.box, self.top = where, box or (where[0] - 10, where[1] - 10, where[0] + 24, where[1] + 24), None
        if not self.open:
            self.win.geometry("+-9000+-9000")  # 先在螢幕外面排好，量出高度，才不會閃一下
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            self.open = True
        self.refresh()
        if self.timer:
            self.win.after_cancel(self.timer)
        self.timer = self.win.after(int(seconds * 1000), self.close) if seconds else None

    def place(self):
        _, (left, top, right, bottom) = eyes.monitor_at(*self.spot)
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        x = self.box[2] + 8
        if x + w > right:
            x = self.box[0] - 8 - w  # 右邊放不下就放左邊
        if x < left:
            x = max(left, right - w)
        # 一開始跟道具一樣高，之後內容變長變短都留在原地，放不下才往上移，不然會點錯條件
        self.top = max(top, min(self.box[1] if self.top is None else self.top, bottom - h))
        self.win.geometry(f"+{x}+{self.top}")

    def has(self, x, y):
        w = self.win
        return self.open and 0 <= x - w.winfo_rootx() < w.winfo_width() and 0 <= y - w.winfo_rooty() < w.winfo_height()

    def close(self):
        if self.timer:
            self.win.after_cancel(self.timer)
        self.timer, self.open = None, False
        self.win.withdraw()
        self.app.left(self)

    def refresh(self):
        """內容變多變少時，重新擺位置，不要超出螢幕。"""
        self.win.update_idletasks()
        self.view.fit()
        self.win.update_idletasks()
        self.place()
        if C.cute:
            now = self.view.detail or self.view.now or self.view.list
            self.cat.config(image=self.cats["sad" if not self.view.good else "happy" if now.done else "look"])
            cute.shape(self.win, round(16 * self.app.scale))


class App:
    def __init__(self):
        self.settings = {**DEFAULTS, **self.read_settings()}
        self.events = queue.Queue()
        self.next = None  # 更新好的 exe，關掉這個之後要開的
        self.names, self.asker, self.pressed, self.closing = None, None, None, False

        r = self.root = tk.Tk()
        r.title(f"{TITLE} {updater.VERSION}")
        icon = eyes.ASSETS / "icon.ico"
        if icon.exists():
            r.iconbitmap(default=str(icon))
        r.protocol("WM_DELETE_WINDOW", self.quit)
        self.scale = r.winfo_fpixels("1i") / 96
        dress(r, self.settings["look"], self.scale)
        self.update_bar = tk.Label(r, bg=C.tip, fg=C.tip_ink, anchor="w", justify="left", padx=14, pady=8, wraplength=round(440 * self.scale))
        self.status = ttk.Label(r, text="正在準備…", style="Status.TLabel", padding=(16, 12, 16, 8), font=(C.font, 10, "bold"))
        self.status.pack(anchor="w")
        if C.cute:
            self.face = cute.photo(r, cute.cat(round(62 * self.scale)))
            self.cat = tk.Label(r, image=self.face, bg=C.page, bd=0)
        self.tabs = ttk.Notebook(r)
        self.tabs.pack(fill="both", expand=True, padx=0, pady=0)
        if C.cute:  # 坐在分頁那一排的右邊
            self.cat.place(in_=self.tabs, relx=1.0, x=-round(16 * self.scale), y=round(30 * self.scale), anchor="se")
            self.cat.lift()
        self.make_search()
        self.find_tab = FindTab(self)
        self.cube_tab = CubeTab(self)
        self.make_settings()
        self.popup = Popup(self)
        r.update_idletasks()
        r.geometry(f"{round(500 * self.scale)}x{round(640 * self.scale)}")
        r.minsize(round(470 * self.scale), round(420 * self.scale))

        title_bar(r)
        self.market = Market(HOME / "browser", lambda result: self.tell("price", result))
        self.eyes = Eyes(self.tell)
        self.hotkey = Hotkey(self.tell)
        self.hotkey.use(self.settings["hotkey"])
        if updater.frozen():
            threading.Thread(target=watch_updates, args=(self.tell,), daemon=True).start()
        self.polling = r.after(40, self.poll)

    @staticmethod
    def read_settings():
        try:
            s = json.loads(SETTINGS.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(s, dict):
            return {}
        # 檔案被改壞的部分就用預設值，不要讓工具打不開
        good = {"hotkey": lambda v: isinstance(v, str) and v in KEYS, "keep": lambda v: isinstance(v, bool), "look": lambda v: isinstance(v, str) and v in THEMES,
                "cube": lambda v: isinstance(v, dict), "find": lambda v: isinstance(v, dict)}
        return {k: v for k, v in s.items() if k in good and good[k](v)}

    def save(self):
        self.settings["cube"], self.settings["find"] = self.cube_tab.values(), self.find_tab.values()
        HOME.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(self.settings, ensure_ascii=False, indent=1), "utf-8")

    def actions(self, place):
        """價格畫面上的連結要做的事。place 是哪一個畫面（小視窗、主視窗或找裝備的分頁）。"""
        return {"variant": lambda r, v: self.ask_variant(place, r, v), "back": lambda: self.back(place),
                "again": lambda r: self.again(place, r), "site": self.open_site, "pick": lambda item: self.ask(place, item),
                "type": self.type_name, "narrow": lambda r, only: self.narrow(place, r, only),
                "find": lambda part, only, fresh=False: self.find(place, part, only, fresh),
                "gear": lambda gear, found: self.ask(place, gear.item, found=found), "drawn": lambda: self.settle(place)}

    # ------------------------------------------------------------ 畫面

    def make_search(self):
        tab = self.search_tab = ttk.Frame(self.tabs, padding=PAD)
        self.tabs.add(tab, text="查價")
        line = ttk.Frame(tab)
        line.pack(fill="x")
        ttk.Label(line, text="道具名稱").pack(side="left")
        self.typed = tk.StringVar()
        self.entry = ttk.Entry(line, textvariable=self.typed)
        self.entry.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.typed.trace_add("write", lambda *_: self.suggest())
        self.entry.bind("<Return>", lambda e: self.pick_first())
        self.entry.bind("<Down>", lambda e: (self.found.focus_set(), self.found.selection_set(0)) if self.found_items else None)
        self.found = tk.Listbox(tab, height=8, activestyle="none", exportselection=False, relief="flat", bd=0, highlightthickness=1,
                                bg=C.field, fg=C.ink, selectbackground=C.accent, selectforeground=C.on, highlightbackground=C.edge, highlightcolor=C.accent)
        self.found_items = []
        self.found.bind("<ButtonRelease-1>", lambda e: self.pick_found())
        self.found.bind("<Return>", lambda e: self.pick_found())
        self.view = PriceView(tab, self.actions(self), lines=0)
        self.view.pack(fill="both", expand=True, pady=(10, 0))
        self.view.message("還沒查東西", "到遊戲裡把滑鼠移到道具上，等說明跳出來，按快捷鍵就會在旁邊顯示價格。\n也可以在上面打道具名稱，打一部分就好。", typed=None)

    def make_settings(self):
        tab = ttk.Frame(self.tabs, padding=PAD)
        self.tabs.add(tab, text="設定")
        line = ttk.Frame(tab)
        line.pack(anchor="w")
        ttk.Label(line, text="外觀").pack(side="left")
        self.look_box = ttk.Combobox(line, values=list(THEMES), state="readonly", width=6)
        self.look_box.set(self.settings["look"])
        self.look_box.pack(side="left", padx=(8, 20))
        self.look_box.bind("<<ComboboxSelected>>", lambda e: self.change_look())
        ttk.Label(line, text="查價的快捷鍵").pack(side="left")
        self.key_box = ttk.Combobox(line, values=list(KEYS), state="readonly", width=16)
        self.key_box.set(self.settings["hotkey"])
        self.key_box.pack(side="left", padx=8)
        self.key_box.bind("<<ComboboxSelected>>", lambda e: self.change_key())
        self.key_note = ttk.Label(tab, text="挑一個遊戲裡沒有用到的鍵。", foreground=C.soft)
        self.key_note.pack(anchor="w", pady=(4, 14))
        self.keep_var = tk.BooleanVar(value=self.settings["keep"])
        tk.Checkbutton(tab, bg=C.card, fg=C.ink, selectcolor=C.field, activebackground=C.card, activeforeground=C.ink, bd=0, highlightthickness=0, text=f"看不懂的畫面留下來（最多 {KEEP_PICTURES} 張，只存在這台電腦）", variable=self.keep_var,
                        command=self.change_keep).pack(anchor="w")
        ttk.Button(tab, text="打開存圖的資料夾", command=self.open_pictures).pack(anchor="w", pady=(4, 14))
        self.about = ttk.Label(tab, justify="left", foreground=C.soft, wraplength=round(430 * self.scale))
        self.about.pack(anchor="w")
        self.about.config(text="價格來自官網交易所，你要查的時候才會去問。方塊機率來自官網公布的潛能機率表"
                               f"（{self.cube_tab.cubes.date} 版）。\n\n這個工具只看螢幕，不讀遊戲的記憶體，也不會幫你按任何鍵。"
                               "不過官方的規定是不能用「非授權程式」，沒有寫明哪些算，用不用請自己決定。"
                               "\n\n認字用的是 PaddleOCR 的 PP-OCRv6 模型（Apache License 2.0），可愛外觀的字是 justfont 的粉圓體（SIL Open Font License 1.1）。")

    def say(self, text, colour=""):
        self.status.config(text=text, foreground=colour)

    # ------------------------------------------------------------ 查價

    def ask(self, place, item, others=(), hint="", found=None):
        """place 是要顯示在哪裡：小視窗、主視窗（App 自己）或找裝備的分頁。found 是從哪一份找到的清單點進來的。"""
        if place is self:
            self.tabs.select(self.search_tab)
        blank = Result(item, time.time(), part=found.part, only=found.only) if found else Result(item, time.time())
        place.view.start(blank, tuple(i for i in others if i != item), hint, found)  # 先換掉上一樣東西的價格
        self.settle(place)
        self.narrow(place, blank, blank.only)

    def narrow(self, place, result, only, fresh=False):
        """同一樣東西，請官網照條件列出來。沒有條件就是全部。"""
        self.listen(place)
        if only == ANY:
            self.market.ask(result.item, fresh)
        else:
            self.market.narrow(result.item, result.part, only, fresh)

    def find(self, place, part, only, fresh=False):
        """不指定名稱，找某一類裡符合條件的裝備。"""
        self.listen(place)
        place.view.start(Found(part, only, time.time()))
        self.settle(place)
        self.market.find(part, only, fresh)

    def ask_variant(self, place, result, variant):
        self.listen(place)
        self.market.ask_variant(result, variant)

    def listen(self, place):
        """之後查到的東西給 place 看。一次只查一樣，別的畫面還在等的要告訴它停了。"""
        if self.asker and self.asker is not place:
            self.asker.view.stopped()
        self.asker = place

    def back(self, place):
        """回到上一層的清單，不用再問官網。"""
        self.asker = None  # 還沒查完的就不用顯示了
        place.view.back()
        self.settle(place)

    def again(self, place, result):
        if result.variant:
            self.market.kept.pop((result.item, result.variant.raw), None)
            self.ask_variant(place, result, result.variant)
        else:
            self.narrow(place, result, result.only, fresh=True)

    def settle(self, place):
        """小視窗的內容變多變少之後，重新擺好位置。"""
        if place is self.popup and self.popup.open:
            self.popup.refresh()

    def left(self, place):
        if self.asker is place:
            self.asker = None

    def open_site(self, item, part="", only=ANY):
        webbrowser.open(address(item, part, only.askable()))

    # ------------------------------------------------------------ 自己打字找

    def type_name(self, text):
        self.popup.close()
        self.root.deiconify()
        self.root.lift()
        self.tabs.select(self.search_tab)
        self.root.focus_force()
        self.typed.set(text)
        self.entry.focus_set()
        self.entry.selection_range(0, "end")

    def suggest(self):
        words = self.typed.get()
        self.found_items = self.names.search(words) if self.names and words.strip() else []
        self.found.delete(0, "end")
        same = [i.zh for i in self.found_items]
        for i in self.found_items:
            self.found.insert("end", " " + i.zh + (f"（{i.ko}）" if same.count(i.zh) > 1 else ""))
        if words.strip():
            if not self.found_items:
                self.found.insert("end", " 找不到，換幾個字試試")
            self.found.config(height=min(8, max(1, len(self.found_items))))
            self.found.pack(fill="x", pady=(4, 0), before=self.view)
        else:
            self.found.pack_forget()

    def pick_first(self):
        if self.found_items:
            self.choose(self.found_items[0])

    def pick_found(self):
        at = self.found.curselection()
        if at and at[0] < len(self.found_items):
            self.choose(self.found_items[at[0]])

    def choose(self, item):
        self.found.pack_forget()
        self.ask(self, item)

    # ------------------------------------------------------------ 快捷鍵

    def key_pressed(self, where, area, img):
        p = self.popup
        was_open, price = p.open, p.view.good
        if was_open:
            on_it, same = p.has(*where), abs(where[0] - p.spot[0]) + abs(where[1] - p.spot[1]) <= 6
            p.close()
            if on_it or same and price:
                return  # 指著小視窗按，或滑鼠沒動再按一次：只是要關掉。上次沒查到的話就再查一次
        if not self.names:
            p.view.message("還在準備", "剛開起來要等一兩秒，請再按一次。", typed=None)
            p.show(where, seconds=3)
            return
        self.pressed, self.closing = where, was_open and price
        # 剛才的小視窗可能蓋住了這次的說明框，所以收起來之後重抓一張
        self.eyes.jobs.put((where, None if was_open else (where, area, img), 2 if self.closing else 4))

    def seen(self, pressed, where, area, img, seen):
        """pressed 是按下去時滑鼠的位置，where 是抓這張圖時的位置。"""
        if pressed != self.pressed:  # 又按了別的地方
            return
        p = self.popup
        box = seen.box and (seen.box.left + area[0], seen.box.top + area[1], seen.box.right + area[0], seen.box.bottom + area[1])
        items = [m.item for m in seen.matches]
        if seen.state == "ok":
            best = seen.matches[0]
            # 名稱被切到一半，或字看得不太清楚，就提醒他看一下對不對
            hint = "名稱看得不太清楚，確認一下是不是這個。" if best.score < 1 and (seen.box.cut or best.fit < eyes.SURE) else ""
            self.ask(p, best.item, items[1:], hint)
        elif seen.state == "none":
            if self.closing:  # 指著空的地方按，只是要把小視窗關掉
                return
            p.view.message("這裡沒有看到道具說明", "把滑鼠停在道具上，等黑色的說明框跳出來再按。", typed="")
        elif seen.state == "cut":
            p.view.message("看不到道具名稱", "說明框的上半部超出遊戲畫面了，把道具視窗往下拉一點再按一次。" + ("\n或者是這幾個？" if items else ""), items, seen.text)
        else:
            p.view.message("認不出這個道具", (f"讀到的字是「{seen.text}」。" if seen.text else "") + ("是這幾個嗎？" if items else ""), items, seen.text)
        p.show(where, box, None if seen.state == "ok" or items else 5)
        if seen.state != "ok":
            self.keep_picture(where, area, img, seen)

    def keep_picture(self, where, area, img, seen):
        """看不懂的畫面留在自己電腦上，之後才能改進。"""
        if not self.settings["keep"]:
            return
        try:
            PICTURES.mkdir(parents=True, exist_ok=True)
            x, y = where[0] - area[0], where[1] - area[1]
            Image.fromarray(img[:, :, ::-1]).save(PICTURES / f"{time.strftime('%m%d_%H%M%S')}_{x}_{y}_{seen.state}.png")
            for old in sorted(PICTURES.glob("*.png"), key=lambda f: f.stat().st_mtime)[:-KEEP_PICTURES]:
                old.unlink()
        except OSError:
            pass

    def change_key(self):
        self.settings["hotkey"] = self.key_box.get()
        self.hotkey.use(self.settings["hotkey"])
        self.save()

    def change_look(self):
        self.settings["look"] = self.look_box.get()
        self.save()
        self.key_note.config(text="下次打開工具時，就會換成新的外觀。")

    def change_keep(self):
        self.settings["keep"] = self.keep_var.get()
        self.save()

    def open_pictures(self):
        PICTURES.mkdir(parents=True, exist_ok=True)
        os.startfile(PICTURES)

    # ------------------------------------------------------------ 背景傳回來的消息

    def tell(self, kind, value=None):
        """背景的執行緒用這個傳消息給視窗，順便叫醒它。

        視窗的畫面被別的程式抓過之後（例如分享螢幕的選單），打包好的 exe 會一直睡到有新訊息才醒，按快捷鍵就沒反應。
        """
        self.events.put((kind, value))
        user32.PostMessageW(self.popup.hwnd, 0, 0, 0)  # WM_NULL，本身沒有作用

    def poll(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            getattr(self, f"on_{kind}")(value)
        self.polling = self.root.after(40, self.poll)

    def on_key(self, value):
        self.key_pressed(*value)

    def on_seen(self, value):
        self.seen(*value)

    def on_names(self, names):
        self.names = names
        self.suggest()
        self.tell_ready()

    def on_broken(self, why):
        self.say(f"認字的檔案打不開，只能打字查價。（{why}）", C.bad)
        self.names = eyes.Names.load(eyes.ASSETS / "names.json")

    def on_hotkey(self, ok):
        self.key_ok = ok
        self.tell_ready()

    def tell_ready(self):
        if not self.names or not hasattr(self, "key_ok"):
            return
        key = self.settings["hotkey"].split("（")[0]
        if self.key_ok:
            self.say(f"滑鼠指著遊戲裡的道具，按 {key} 查價")
        else:
            self.say(f"{key} 被別的程式占用了，請到「設定」換一個", C.bad)

    def on_price(self, result):
        place, found = self.asker, isinstance(result, Found)
        if not found:
            self.cube_tab.on_price(result)
        if place:
            (place.view.found if found else place.view.show)(result)
            self.settle(place)

    # ------------------------------------------------------------ 更新

    def say_update(self, text, do=None):
        """最上面那條黃色的提示。do 是按下去要做的事。"""
        self.update_bar.config(text=text, cursor="hand2" if do else "")
        self.update_bar.bind("<Button-1>", lambda e: do and do())
        self.update_bar.pack(fill="x", before=self.status)

    def on_new_version(self, info):
        self.say_update(f"有新版 {info['version']}，按這裡更新（會自動重開）", lambda: self.update(info))

    def update(self, info):
        self.say_update("正在下載新版…")  # 下載中再按沒有作用

        def work():
            try:
                self.tell("updated", updater.install(info, lambda share: self.tell("download", share)))
            except Exception as e:
                self.tell("update_failed", str(e) or type(e).__name__)

        threading.Thread(target=work, daemon=True).start()

    def on_download(self, share):
        self.say_update(f"正在下載新版… {share:.0%}")

    def on_update_failed(self, why):
        self.say_update(f"更新失敗（{why}）。按這裡打開下載頁，自己下載新版", lambda: webbrowser.open(updater.PAGE))

    def on_updated(self, exe):
        self.next = exe
        self.root.after(0, self.quit)  # 等這一輪的消息處理完再關

    def quit(self):
        self.save()
        self.root.after_cancel(self.polling)
        self.popup.close()
        self.root.withdraw()
        self.market.close()
        self.hotkey.close()
        self.root.destroy()


class FindTab:
    """找裝備：不用知道名稱，選分類和條件，把符合的都列出來。"""

    def __init__(self, app):
        self.app = app
        self.kinds = {"": None, **{f"{where} {name}": (where, name) for where, names in CODES.items() for name in names}}
        s = {"part": "鞋子", "grade": "不限", "wants": [[f"{POTENTIAL} DEX%", "9"]], **app.settings["find"]}
        tab = ttk.Frame(app.tabs, padding=PAD)
        app.tabs.add(tab, text="找裝備")
        line = ttk.Frame(tab)
        line.pack(fill="x")
        self.part, self.grade = tk.StringVar(value=s["part"]), tk.StringVar(value=s["grade"])
        for label, var, values, width in (("分類", self.part, list(CATS), 10), ("潛能等級", self.grade, ["不限", *GRADES], 7)):
            ttk.Label(line, text=label).pack(side="left")
            ttk.Combobox(line, textvariable=var, values=values, width=width, state="readonly", height=20).pack(side="left", padx=(6, 16))
        ttk.Button(line, text="找", width=6, style="Main.TButton", command=self.go).pack(side="left")
        self.wants = []
        for k in range(3):
            line = ttk.Frame(tab)
            line.pack(fill="x", pady=(12 if k == 0 else 7, 0))
            kind, least = (tk.StringVar(value=v) for v in (s["wants"][k] if k < len(s["wants"]) else ("", "")))
            ttk.Label(line, text="要有" if k == 0 else "還要有").pack(side="left")
            ttk.Combobox(line, textvariable=kind, values=list(self.kinds), width=20, state="readonly", height=20).pack(side="left", padx=6)
            ttk.Label(line, text="至少").pack(side="left")
            entry = ttk.Entry(line, textvariable=least, width=6, justify="right")
            entry.pack(side="left", padx=6)
            entry.bind("<Return>", lambda e: self.go())
            self.wants.append((kind, least))
        self.view = PriceView(tab, app.actions(self), lines=0)
        self.view.pack(fill="both", expand=True, pady=(10, 0))
        self.view.message("不用知道名稱也能找", "選分類和想要的潛能，會列出交易所裡所有符合的裝備，便宜的在前面。\n三行潛能加起來算，全屬性也算在裡面。\n"
                          "「至少」空著，就是有那一條就好。", typed=None)

    def values(self):
        return {"part": self.part.get(), "grade": self.grade.get(), "wants": [[k.get(), n.get()] for k, n in self.wants]}

    def go(self):
        only = Filter("" if self.grade.get() == "不限" else self.grade.get())
        for name, least in self.wants:
            kind, n = self.kinds.get(name.get()), least.get().strip().rstrip("%")
            if not kind:
                continue
            if n and not n.isdigit() or n and int(n) > top(kind):
                self.view.message("「至少」要填數字", f"{kind[1]} 最多填到 {top(kind)}。", typed=None)
                return
            only = only.put(kind, int(n or 1) or 1)
        if only == ANY:
            self.view.message("先選一個條件", "選潛能等級，或是想要有的潛能。", typed=None)
        elif only.askable() != only:
            self.view.message("條件重複了", "全屬性% 已經算在 STR%、DEX%、INT%、LUK% 裡面，選一種就好。", typed=None)
        else:
            self.app.find(self, self.part.get(), only)


class CubeTab:
    """方塊計算。"""

    def __init__(self, app):
        self.app, self.cubes, self.waiting = app, Cubes(), None
        s = {"cube": "奇幻方塊", "part": "武器", "level": "100", "now": "特殊", "least": "不限", "price": {}, "wants": [["敏捷 %", "9"]], **app.settings["cube"]}
        tab = self.tab = ttk.Frame(app.tabs, padding=PAD)
        app.tabs.add(tab, text="方塊計算")
        self.prices = dict(s["price"])  # 每種方塊各記一個價格，單位是萬
        self.vars = {k: tk.StringVar(value=s[k]) for k in ("cube", "part", "level", "now", "least")}
        self.price = tk.StringVar(value=self.prices.get(s["cube"], ""))
        grid = ttk.Frame(tab)
        grid.pack(anchor="w")

        def choice(row, col, label, name, values, width):
            ttk.Label(grid, text=label).grid(row=row, column=col, sticky="e", padx=(0 if col == 0 else 16, 6), pady=5)
            box = ttk.Combobox(grid, textvariable=self.vars[name], values=values, width=width, state="readonly" if name != "level" else "normal")
            box.grid(row=row, column=col + 1, sticky="w", pady=round(3 * app.scale))
            return box

        choice(0, 0, "方塊", "cube", self.cubes.cubes, 12)
        choice(0, 2, "部位", "part", self.cubes.parts, 8)
        choice(1, 0, "裝備等級", "level", self.cubes.levels, 12)
        choice(1, 2, "現在的潛能", "now", self.cubes.grades, 8)
        ttk.Label(tab, text="想洗到（三行加起來，全屬性也會算進去）", padding=(0, 12, 0, 2)).pack(anchor="w")
        self.wants = []
        for k in range(3):
            line = ttk.Frame(tab)
            line.pack(anchor="w", pady=4)
            kind, least = (tk.StringVar(value=v) for v in (s["wants"][k] if k < len(s["wants"]) else ("", "")))
            box = ttk.Combobox(line, textvariable=kind, width=22, state="readonly", height=20)
            box.pack(side="left")
            ttk.Label(line, text="至少").pack(side="left", padx=6)
            ttk.Entry(line, textvariable=least, width=6, justify="right").pack(side="left")
            most = ttk.Label(line, foreground=C.soft)
            most.pack(side="left", padx=8)
            self.wants.append((kind, least, box, most))
        line = ttk.Frame(tab)
        line.pack(anchor="w", pady=(8, 0))
        ttk.Label(line, text="而且潛能等級至少要是").pack(side="left")
        ttk.Combobox(line, textvariable=self.vars["least"], values=["不限", "稀有", "罕見"], width=6, state="readonly").pack(side="left", padx=6)
        line = ttk.Frame(tab)
        line.pack(anchor="w", pady=(8, 0))
        ttk.Label(line, text="一顆方塊").pack(side="left")
        ttk.Entry(line, textvariable=self.price, width=10, justify="right").pack(side="left", padx=6)
        ttk.Label(line, text="萬楓幣").pack(side="left")
        ttk.Button(line, text="查現在的最低價", command=self.fetch_price).pack(side="left", padx=10)
        self.price_note = ttk.Label(tab, foreground=C.soft)
        self.price_note.pack(anchor="w")
        tk.Frame(tab, bg=C.line, height=round(1.5 * app.scale)).pack(fill="x", pady=10)
        self.out = ttk.Label(tab, justify="left", font=(C.font, 11), wraplength=round(440 * app.scale))
        self.out.pack(anchor="w")
        self.small = ttk.Label(tab, justify="left", foreground=C.soft, wraplength=round(440 * app.scale))
        self.small.pack(anchor="w", pady=(8, 0))
        self.last_cube = s["cube"]
        for v in (*self.vars.values(), self.price, *(x for w in self.wants for x in w[:2])):
            v.trace_add("write", lambda *_: self.update())
        self.update()

    def values(self):
        return {**{k: v.get() for k, v in self.vars.items()}, "price": self.prices, "wants": [[w[0].get(), w[1].get()] for w in self.wants]}

    def update(self):
        cube, part = self.vars["cube"].get(), self.vars["part"].get()
        if cube != self.last_cube:  # 換方塊時，價格也換成那種方塊的
            self.last_cube = cube
            self.price_note.config(text="")
            self.price.set(self.prices.get(cube, ""))  # 會再進來這裡一次
            return
        self.prices[cube] = self.price.get()
        try:
            level = int(self.vars["level"].get())
        except ValueError:
            self.say("裝備等級要填數字。")
            return
        if not self.cubes.allows(cube, part):
            self.say(f"{cube}不能用在{part}上。")
            return
        kinds = self.cubes.kinds(cube, part, level)
        wants = []
        for kind, least, box, most in self.wants:
            box["values"] = ["", *kinds]
            top = kinds.get(kind.get())
            most.config(text="" if not kind.get() else f"最多 {top}" if top else "這個部位洗不到")
            if kind.get():
                n = least.get().strip().rstrip("%")
                wants.append(Want(kind.get(), int(n) if n.isdigit() and int(n) > 0 else 1))
        if not wants and self.vars["least"].get() == "不限":
            self.say("選一種想要的潛能。")
            return
        least = self.vars["least"].get()
        plan = self.cubes.plan(cube, part, level, self.vars["now"].get(), wants, "特殊" if least == "不限" else least)
        self.report(cube, plan)

    def say(self, text):
        self.out.config(text=text)
        self.small.config(text="")

    def report(self, cube, plan):
        if plan.mean == float("inf"):
            self.say("這樣的組合洗不到，把數字調低一點。")
            return
        try:
            price = float(self.price.get().replace(",", "")) * 10_000
        except ValueError:
            price = 0

        def cost(n):
            total = round(n * price)
            return f"，約 {money(total) or f'{total:,}'} 楓幣" if price > 0 else ""

        self.out.config(text=f"平均要 {plan.mean:,.0f} 顆{cost(plan.mean)}\n一半的人 {plan.half:,} 顆以內洗到{cost(plan.half)}\n九成的人 {plan.most:,} 顆以內洗到{cost(plan.most)}")
        each = "　".join(f"{g} {self.percent(p)}" for g, p in plan.chance.items())
        note = f"每洗一次就中的機率：{each}"
        if cube == "奇幻方塊":
            packs = -(-round(plan.mean) // UP_PRICE[2])
            note += f"\n用 UP 買的話，平均約 {packs * UP_PRICE[1]:,} UP（{UP_PRICE[2]} 顆一組 {UP_PRICE[1]:,}）。"
        if plan.chance.keys() != {"罕見"}:
            note += "\n洗的時候會升等：特殊 → 稀有 6%，稀有 → 罕見 1.8%，已經算進去了。"
        self.small.config(text=note)

    @staticmethod
    def percent(p):
        if p <= 0:
            return "0"
        return f"{p:.2%}" if p >= 0.001 else f"約 {1 / p:,.0f} 分之 1"

    def fetch_price(self):
        """到官網交易所查這種方塊現在的最低價。"""
        item = next((i for i in (self.app.names.items if self.app.names else []) if i.zh == self.vars["cube"].get()), None)
        if item:
            self.waiting = item
            self.price_note.config(text="查詢中…")
            self.app.listen(None)
            self.app.market.ask(item)

    def on_price(self, result):
        if result.item != self.waiting or (result.listed is None and not result.error):
            return
        self.waiting = None
        if result.low:
            self.price.set(f"{result.low / 10_000:g}")
            self.price_note.config(text=f"官網交易所現在最低 {result.low:,}，上架 {result.listed:,} 件。")
        else:
            self.price_note.config(text=result.error or "官網交易所現在沒有人賣，請自己填。")


if __name__ == "__main__":
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    # 同一個資料夾只能開一個（測試時會指定別的資料夾）
    mutex = kernel32.CreateMutexW(None, False, "maple-price-check" + os.environ.get("PRICE_CHECK_HOME", "").replace("\\", "/"))
    if ctypes.get_last_error() == 183:
        tk.Tk().withdraw()
        messagebox.showinfo(TITLE, f"{TITLE}已經開著了。")
    else:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("maple-price-check")
        app = App()
        app.root.mainloop()
        if app.next:
            kernel32.CloseHandle(mutex)  # 不先放掉，新版會以為已經開著了
            updater.launch(app.next)

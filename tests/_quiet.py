"""測試視窗時不打擾正在玩遊戲的人：視窗開在另一個看不見的 Windows 桌面上，不會蓋住畫面，也不會搶走鍵盤。"""
import ctypes
import importlib.machinery
import importlib.util
import os
import tempfile
from ctypes import wintypes

import numpy as np
from _path import ROOT

u = ctypes.WinDLL("user32", use_last_error=True)
g = ctypes.WinDLL("gdi32")
u.CreateDesktopW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
u.CreateDesktopW.restype = wintypes.HANDLE
u.SetThreadDesktop.argtypes = [wintypes.HANDLE]
u.GetWindowDC.argtypes, u.GetWindowDC.restype = [wintypes.HWND], wintypes.HDC
u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
u.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
g.CreateCompatibleDC.argtypes, g.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
g.CreateCompatibleBitmap.argtypes, g.CreateCompatibleBitmap.restype = [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.HBITMAP
g.SelectObject.argtypes, g.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
g.DeleteDC.argtypes = [wintypes.HDC]
g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

FOLDER = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
_desktop = None


def hide():
    """這個執行緒之後開的視窗都放到看不見的桌面。要在開任何視窗之前呼叫。"""
    global _desktop
    if _desktop is None:
        _desktop = u.CreateDesktopW(f"price-check-test-{os.getpid()}", None, None, 0, 0x10000000, None)  # GENERIC_ALL
        if not _desktop or not u.SetThreadDesktop(_desktop):
            raise RuntimeError(f"開不了測試用的桌面（{ctypes.get_last_error()}）")


def load():
    """載入主程式，但不真的等快捷鍵、不開瀏覽器。"""
    os.environ["PRICE_CHECK_HOME"] = FOLDER.name
    loader = importlib.machinery.SourceFileLoader("price_check", str(ROOT / "price_check.pyw"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("price_check", loader))
    loader.exec_module(module)
    hide()
    return module


def picture(window):
    """把 Tk 視窗畫成 RGB 圖。"""
    window.update_idletasks()
    window.update()
    hwnd = int(window.wm_frame(), 16)
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    dc = u.GetWindowDC(hwnd)
    mem, bmp = g.CreateCompatibleDC(dc), g.CreateCompatibleBitmap(dc, w, h)
    old = g.SelectObject(mem, bmp)
    u.PrintWindow(hwnd, mem, 0)
    g.SelectObject(mem, old)
    head = (ctypes.c_uint32 * 10)(40, w, ctypes.c_uint32(-h).value, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mem, bmp, 0, h, buf, head, 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(hwnd, dc)
    return np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, 2::-1].copy()

"""更新：看 GitHub 上有沒有新版，下載後換掉目前這個 exe。

只會檢查和提示，使用者按下去才下載。
"""
import functools
import hashlib
import json
import os
import ssl
import subprocess
import sys
import urllib.request
import webbrowser

import certifi

VERSION = "0.2.0"
REPO = "FrankLi-0601/maple-price-check"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"


def frozen():
    """用打包好的 exe 執行時為 True，直接執行 .pyw 時為 False。"""
    return getattr(sys, "frozen", False)


def as_tuple(version):
    return tuple(int(x) for x in version.lstrip("vV").split("."))


@functools.cache
def _trust():
    """Windows 的憑證清單是用到才下載的，比較新的電腦可能還認不得 GitHub，所以另外帶一份通用的。"""
    trust = ssl.create_default_context()
    trust.load_verify_locations(certifi.where())
    return trust


def _open(url, timeout):
    ask = urllib.request.Request(url, headers={"User-Agent": f"maple-price-check/{VERSION}"})
    return urllib.request.urlopen(ask, timeout=timeout, context=_trust())


def check(api=API):
    """有新版時回傳 {version, url, size, sha256}，沒有就回傳 None。連不上網時會丟出例外。"""
    with _open(api, 10) as r:
        latest = json.load(r)
    tag = latest["tag_name"]
    if as_tuple(tag) <= as_tuple(VERSION):
        return None
    for asset in latest["assets"]:
        kind, _, digest = (asset.get("digest") or "").partition(":")
        if asset["name"].lower().endswith(".exe") and kind == "sha256":
            return {"version": tag.lstrip("vV"), "url": asset["browser_download_url"], "size": asset["size"], "sha256": digest}
    return None  # 新版還沒附上檔案，下次再看


def remove_old(exe=None):
    """刪掉更新時留下的檔案：舊版，和下載到一半的。舊程式可能還沒完全結束，刪不掉時回傳 False，等一下再試。"""
    gone = True
    for tail in (".old", ".new"):
        try:
            os.remove((exe or sys.executable) + tail)
        except FileNotFoundError:
            pass
        except OSError:
            gone = False
    return gone


def install(info, on_progress, exe=None):
    """下載新版並換掉 exe，回傳 exe 的路徑。內容和 GitHub 上的不一樣就不換。

    執行中的 exe 不能覆蓋但可以改名：舊檔改成 .old，新檔放到原位，下次啟動時再刪 .old。
    """
    exe = exe or sys.executable
    new, old = exe + ".new", exe + ".old"
    try:
        done, digest = 0, hashlib.sha256()
        with _open(info["url"], 30) as r, open(new, "wb") as f:
            while chunk := r.read(256 * 1024):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                on_progress(min(done / info["size"], 1))
        if digest.hexdigest() != info["sha256"]:
            raise OSError("下載的檔案不完整")
        os.replace(exe, old)  # 有更早的 .old 就直接蓋掉
        try:
            os.replace(new, exe)
        except OSError:
            os.replace(old, exe)  # 換不過去就把舊版放回原位
            raise
    except BaseException:
        try:
            os.remove(new)
        except OSError:
            pass
        raise
    return exe


def launch(exe):
    """另外開一個新版，不沿用這個 exe 解壓縮出來的暫存資料夾。開不起來（例如被防毒擋掉）就打開下載頁。"""
    try:
        subprocess.Popen([exe], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), close_fds=True)
    except OSError:
        webbrowser.open(PAGE)

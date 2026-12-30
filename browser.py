"""在背景開一個看不見的 Edge，讓工具可以像人一樣打開網頁。只用 Windows 內建的東西。

不改瀏覽器的身分，也不繞過任何阻擋：網站說不給看，就是不給看。
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path


class BrowserError(Exception):
    """給使用者看的錯誤，內容直接是中文說明。"""


def find_edge():
    for name in ("msedge.exe", "chrome.exe"):
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}")
            except OSError:
                continue
            if path and os.path.exists(path.strip('"')):
                return path.strip('"')
    raise BrowserError("這台電腦找不到 Edge 或 Chrome，沒辦法查價。")


# ---------------------------------------------------------------- 主程式結束時，瀏覽器跟著結束

class _Limits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
                ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _tie_to_us(process):
    """放進「我們一結束就全部關掉」的工作群組，工具當掉也不會留下看不見的瀏覽器。"""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k.CreateJobObjectW(None, None)
    limits = _Limits(LimitFlags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    k.AssignProcessToJobObject(job, wintypes.HANDLE(int(process._handle)))
    return job


# ---------------------------------------------------------------- 跟瀏覽器講話用的連線

class Socket:
    """最小的 WebSocket 用戶端：只連自己電腦上的瀏覽器，只收發文字。"""

    def __init__(self, port, path, timeout):
        s = self.s = socket.create_connection(("127.0.0.1", port), timeout)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            more = s.recv(4096)
            if not more:
                raise ConnectionError("瀏覽器拒絕連線")
            head += more
        head, self.rest = head.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.split(b"\r\n")[0].decode("latin-1"))
        s.settimeout(None)
        self.lock = threading.Lock()

    def _frame(self, opcode, data):
        n = len(data)
        size = bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n) if n < 65536 else b"\xff" + struct.pack(">Q", n)
        mask = secrets.token_bytes(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        with self.lock:
            self.s.sendall(bytes([0x80 | opcode]) + size + mask + body)

    def send(self, text):
        self._frame(1, text.encode())

    def _take(self, n):
        while len(self.rest) < n:
            more = self.s.recv(65536)
            if not more:
                raise ConnectionError("瀏覽器關掉了")
            self.rest += more
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def receive(self):
        """一則完整的訊息。"""
        whole = b""
        while True:
            a, b = self._take(2)
            n = b & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            data = self._take(n)
            op = a & 0x0F
            if op == 8:
                raise ConnectionError("瀏覽器關掉了")
            if op == 9:
                self._frame(10, data)
            elif op in (0, 1):
                whole += data
                if a & 0x80:
                    return whole.decode("utf-8")

    def close(self):
        try:
            self.s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.s.close()


class Browser:
    """一個看不見的瀏覽器分頁。所有方法都要在同一個執行緒呼叫。"""

    def __init__(self, folder: Path, size=(1200, 1600)):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        note = folder / "DevToolsActivePort"
        note.unlink(missing_ok=True)
        # 點兩下打開的程式，Windows 會加上 __COMPAT_LAYER。Edge 看到它就換一個新的自己重開，所以先拿掉
        env = {k: v for k, v in os.environ.items() if k.upper() != "__COMPAT_LAYER"}
        self.process = subprocess.Popen(
            [find_edge(), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={folder}",
             "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
             "--disable-background-networking", "--disable-component-update", "--mute-audio", "--lang=zh-TW",
             f"--window-size={size[0]},{size[1]}", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        self.job = _tie_to_us(self.process)
        self.socket = None
        try:
            port, path = self._wait_ready(note)
            self.socket = Socket(port, path, 10)
            self.answers, self.count, self.gone = {}, 0, threading.Event()
            self.refused = None  # 這一頁最後一次被拒絕：(狀態碼, 網站要我們等幾秒, 網址)
            self.arrived = threading.Condition()
            threading.Thread(target=self._listen, daemon=True).start()
            target = next(t for t in self.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
            self.session = None
            self.session = self.call("Target.attachToTarget", targetId=target["targetId"], flatten=True)["sessionId"]
            self.call("Page.enable")
            self.call("Network.enable", maxTotalBufferSize=0, maxResourceBufferSize=0)
        except Exception:
            self.close()
            raise

    def _wait_ready(self, note):
        end, ended = time.monotonic() + 20, False
        while time.monotonic() < end:
            try:
                port, path = note.read_text().split("\n")[:2]
                return int(port), path
            except (OSError, ValueError):
                time.sleep(0.03)
            if not ended and self.process.poll() is not None:
                # 不一定是壞了，也可能是 Edge 換一個新的自己重開，再等一下
                ended, end = True, time.monotonic() + 6
        raise BrowserError("背景的瀏覽器打不開，請再試一次。" if ended else "背景的瀏覽器太久沒反應，請再試一次。")

    def _listen(self):
        try:
            while True:
                m = json.loads(self.socket.receive())
                if "id" in m:
                    with self.arrived:
                        self.answers[m["id"]] = m
                        self.arrived.notify_all()
                elif m.get("method") == "Network.responseReceived":
                    r = m["params"]["response"]
                    if r["status"] >= 400:  # 網站拒絕了網頁自己的要求，記下來才知道是查太快還是壞掉
                        wait = next((v for k, v in r["headers"].items() if k.lower() == "retry-after"), "")
                        self.refused = (r["status"], wait, r["url"])
        except (OSError, ValueError):
            self.gone.set()
            with self.arrived:
                self.arrived.notify_all()

    def alive(self):
        return not self.gone.is_set()

    def call(self, method, timeout=20, **params):
        self.count += 1
        n = self.count
        message = {"id": n, "method": method, "params": params}
        if getattr(self, "session", None):
            message["sessionId"] = self.session
        try:
            self.socket.send(json.dumps(message))
        except OSError as e:
            self.gone.set()
            raise BrowserError("背景的瀏覽器關掉了，請再試一次。") from e
        with self.arrived:
            if not self.arrived.wait_for(lambda: n in self.answers or self.gone.is_set(), timeout) or n not in self.answers:
                raise BrowserError("背景的瀏覽器沒有回應，請再試一次。")
            answer = self.answers.pop(n)
        if "error" in answer:
            raise BrowserError(f"背景的瀏覽器出錯：{answer['error'].get('message')}")
        return answer["result"]

    def open(self, url):
        self.refused = None
        result = self.call("Page.navigate", timeout=30, url=url)
        if result.get("errorText"):
            raise BrowserError("連不上官網，請檢查網路。")

    def run(self, script, *args):
        """在網頁裡執行一個函式，回傳它的結果。"""
        code = f"({script})({','.join(json.dumps(a, ensure_ascii=False) for a in args)})"
        r = self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "script error"))
        return r["result"].get("value")

    def close(self):
        if self.socket:
            try:
                self.session = None
                self.socket.send(json.dumps({"id": 0, "method": "Browser.close"}))
                self.gone.wait(3)
            except OSError:
                pass
        try:
            self.process.wait(3)
        except subprocess.TimeoutExpired:
            self.process.kill()
        if self.socket:
            self.socket.close()
        ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(self.job))

    @staticmethod
    def forget(folder: Path):
        """清掉暫存的網頁資料。"""
        shutil.rmtree(folder, ignore_errors=True)

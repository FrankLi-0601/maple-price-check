"""更新流程。用這台電腦上的假伺服器測，不會連到 GitHub。"""
import hashlib
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import updater

NEW = b"new version" * 50000


class Server(http.server.BaseHTTPRequestHandler):
    tag, digest, files, sends = "", "", True, None

    def do_GET(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        assets = [{"name": "a.exe", "browser_download_url": base + "/new.exe", "size": len(NEW), "digest": self.digest}] if self.files else []
        body = NEW if self.path == "/new.exe" else json.dumps({"tag_name": self.tag, "assets": assets}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[:self.sends] if self.path == "/new.exe" else body)

    def log_message(self, *_):
        pass


class Update(unittest.TestCase):
    def setUp(self):
        Server.tag, Server.digest, Server.files, Server.sends = "v9.0.0", "sha256:" + hashlib.sha256(NEW).hexdigest(), True, None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.api = f"http://127.0.0.1:{self.server.server_port}/latest"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.exe = self.folder / "tool.exe"
        self.exe.write_bytes(b"old")

    def install(self, on_progress=lambda share: None):
        return updater.install(updater.check(self.api), on_progress, str(self.exe))

    def assert_still_old(self):
        self.assertEqual({f.name: f.read_bytes() for f in self.folder.iterdir()}, {"tool.exe": b"old"})

    def test_replaces_the_exe(self):
        seen = []
        self.assertEqual(self.install(seen.append), str(self.exe))
        self.assertEqual({f.name: f.read_bytes() for f in self.folder.iterdir()}, {"tool.exe": NEW, "tool.exe.old": b"old"})
        self.assertEqual((seen, seen[-1]), (sorted(seen), 1))
        self.assertTrue(updater.remove_old(str(self.exe)))
        self.assertEqual([f.name for f in self.folder.iterdir()], ["tool.exe"])

    def test_older_leftovers_do_not_matter(self):
        for tail in (".old", ".new"):
            (self.folder / f"tool.exe{tail}").write_bytes(b"leftover")
        self.install()
        self.assertEqual({f.name: f.read_bytes() for f in self.folder.iterdir()}, {"tool.exe": NEW, "tool.exe.old": b"old"})

    def test_same_or_older_version_is_ignored(self):
        for tag in ("v" + updater.VERSION, "v0.0.9"):
            Server.tag = tag
            self.assertIsNone(updater.check(self.api))

    def test_versions_compare_as_numbers(self):
        self.assertGreater(updater.as_tuple("v1.10.0"), updater.as_tuple("1.9.0"))

    def test_release_without_the_file_yet(self):
        Server.files = False
        self.assertIsNone(updater.check(self.api))

    def test_wrong_or_broken_file_keeps_the_old_one(self):
        Server.digest = "sha256:" + "0" * 64
        with self.assertRaisesRegex(OSError, "不完整"):
            self.install()
        self.assert_still_old()

    def test_connection_lost_halfway_keeps_the_old_one(self):
        Server.sends = 300_000
        with self.assertRaises(Exception):
            self.install()
        self.assert_still_old()

    def test_new_file_blocked_puts_the_old_one_back(self):
        real = updater.os.replace

        def replace(a, b):
            if a.endswith(".new"):
                raise PermissionError("blocked")
            real(a, b)

        with mock.patch.object(updater.os, "replace", replace), self.assertRaisesRegex(OSError, "blocked"):
            self.install()
        self.assert_still_old()

    def test_old_one_still_closing(self):
        old = self.folder / "tool.exe.old"
        with open(old, "wb"):
            self.assertFalse(updater.remove_old(str(self.exe)))
        self.assertTrue(updater.remove_old(str(self.exe)))
        self.assertFalse(old.exists())

    def test_new_one_cannot_start(self):
        with mock.patch.object(updater.webbrowser, "open") as page:
            updater.launch(str(self.folder / "gone.exe"))
        page.assert_called_once_with(updater.PAGE)


if __name__ == "__main__":
    unittest.main()

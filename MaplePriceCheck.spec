# 打包：py -m PyInstaller MaplePriceCheck.spec --noconfirm
a = Analysis(
    ["price_check.pyw"],
    datas=[("assets", "assets")],
    excludes=["cv2", "matplotlib", "scipy", "pandas", "IPython", "pytest", "playwright", "torch", "onnx", "sympy", "psutil"],
)
# 微軟的執行階段檔案要用新的：PyInstaller 照 PATH 找，可能拿到 JDK 附的舊版（14.29），認字的 onnxruntime 一載入就當掉。
# ucrtbase 和 api-ms-win-* 是 Windows 10 以後內建的，不用帶。
RUNTIME = ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll")
a.binaries = [b for b in a.binaries if not b[0].lower().startswith((*RUNTIME, "ucrtbase", "api-ms-win-"))]
a.binaries += [(n, rf"C:\Windows\System32\{n}", "BINARY") for n in RUNTIME]

exe = EXE(
    PYZ(a.pure), a.scripts, a.binaries, a.datas,
    name="MaplePriceCheck",
    icon="assets/icon.ico",
    console=False,
    upx=False,
)
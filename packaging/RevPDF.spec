# PyInstaller spec for RevPDF (onedir). Build: python -m PyInstaller --noconfirm --clean packaging/RevPDF.spec
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [(os.path.join(ROOT, "revpdf", "resources"), os.path.join("revpdf", "resources"))]
binaries = []
# feature modules are imported by name (revpdf.ui.features.register_all), so list them explicitly
hiddenimports = ["win32com.client", "pythoncom", "pywintypes"] + collect_submodules("revpdf")
for pkg in ("pymupdf", "pyhanko", "pyhanko_certvalidator", "pdf2docx", "docx", "tzlocal"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [os.path.join(ROOT, "revpdf", "__main__.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # onnxruntime/pymupdf4llm/pymupdf_layout/networkx are PyMuPDF extras for layout analysis that
    # RevPDF never imports; collect_all("pymupdf") would otherwise sweep them in (~60 MB).
    excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore", "pytest", "pytestqt",
              "onnxruntime", "pymupdf4llm", "pymupdf_layout", "pymupdf.layout", "networkx"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RevPDF",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=os.path.join(ROOT, "revpdf", "resources", "app.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="RevPDF")

# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from importlib.metadata import distribution
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs


src = Path(SPECPATH)
assets = src / "assets"
data_files = [(str(src/"prism"),"prism"),(str(assets), "assets"), (str(src / "THIRD_PARTY.md"), "licenses"),
              (str(src / "使用说明.md"), "docs")]

# Keep notices shipped by the image processing libraries with the portable app.
for name in (
    "mediapipe", "rawpy", "opencv-contrib-python", "numpy", "pillow",
    "matplotlib", "absl-py", "sounddevice", "flatbuffers", "contourpy",
    "cycler", "fonttools", "kiwisolver", "packaging", "python-dateutil",
    "pyparsing", "cffi", "pycparser", "pillow-heif", "tifffile", "onnxruntime-directml",
    "cryptography","qrcode","PySide6-Essentials","PySide6-Addons","shiboken6","protobuf","imagecodecs",
):
    wheel = distribution(name)
    for item in wheel.files or []:
        if item.name.upper().startswith(("LICENSE", "COPYING", "NOTICE","THIRDPARTYNOTICES")) and (
            ".dist-info/" in str(item) or name in ("onnxruntime-directml","imagecodecs")
        ):
            data_files.append((str(wheel.locate_file(item)), "licenses/" + name))
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.exists():
    data_files.append((str(python_license), "licenses/python"))

# MediaPipe opens libmediapipe.dll using importlib.resources.files on a
# string package name. Include both the package and its nested native DLL.
native = collect_dynamic_libs("mediapipe")+collect_dynamic_libs("rawpy")+collect_dynamic_libs("onnxruntime")
for file in distribution("pillow-heif").files or ():
    if file.name.lower().endswith(".dll"):
        native.append((str(distribution("pillow-heif").locate_file(file)), "."))
a = Analysis(
    [str(src / "app.py")],
    pathex=[str(src)],
    binaries=native,
    datas=data_files,
    hiddenimports=[
        "PySide6.QtWebChannel","PySide6.QtWebEngineWidgets","PySide6.QtWebEngineCore",
        "mediapipe.tasks.c", "rawpy._rawpy", "PySide6.QtWidgets", "PySide6.QtSvg",
        "cv2", "PIL.ImageCms", "PIL.ImageOps", "_pillow_heif", "onnxruntime.capi",
        "imagecodecs._cms","imagecodecs._shared","imagecodecs._shared_cython","imagecodecs._imcd",
        "imagecodecs._jpeg","imagecodecs._jpeg2k","imagecodecs._jpegsof3","imagecodecs._deflate",
        "imagecodecs._zlib","imagecodecs._zlibng","imagecodecs._zstd","imagecodecs._tiff",
    ],
    # MediaPipe's drawing_utils imports pyplot even for headless detection.
    hooksconfig={"matplotlib": {"backends": ["Agg"]}},
    excludes=["tkinter", "IPython", "pytest", "PyQt5", "PyQt6", "PySide2","sympy","onnxruntime.tools","onnxruntime.quantization",
              "onnxruntime.transformers","onnxruntime.backend","onnxruntime.datasets"],
)

# This still-image editor uses QWidget raster painting and no video I/O.
a.binaries = [
    entry for entry in a.binaries
    if not Path(entry[0]).name.lower().startswith(("opencv_videoio_ffmpeg",))
]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    name="Luma",
    icon=str(assets / "logo.ico"),
    exclude_binaries=True,
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Luma4.0.3", upx=False)

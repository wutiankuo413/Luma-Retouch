"""Populate the local checkout from a trusted Luma distribution. No network access."""
from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
MODELS = """depth.onnx erase.onnx lama_fast.onnx look.onnx looks.npy magic_touch.tflite
modnet.onnx parsing.onnx portrait_blend.onnx pose.task scenery.onnx selfie.tflite
skyseg.onnx spot_fill.onnx spot_map.onnx upscale.onnx vitmatte.onnx yunet.onnx
depth-license.txt face-license.txt lama-license.txt lut-LICENSE.txt MI-GAN-LICENSE.txt
Sky-LICENSE.txt sr-LICENSE.txt vitmatte-license.txt YuNet-LICENSE.txt""".split()
PROFILES = "adobergb.icc displayp3.icc prophoto.icc rec2020.icc srgb.icc".split()
VENDOR = """inpaint/LICENSE.txt inpaint/migan.onnx matting/LICENSE.txt matting/modnet.onnx
ort/LICENSE.txt ort/ort.wasm.min.js ort/runtime.js ort/runtime.wasm vision/bundle.js
vision/face.task vision/LICENSE.txt vision/mesh.js vision/person.tflite vision/pose.task
vision/vision_wasm_internal.js vision/vision_wasm_internal.wasm
vision/vision_wasm_nosimd_internal.js vision/vision_wasm_nosimd_internal.wasm""".split()


def resources(target):
    # Keys are fixed relative paths, never supplied by the archive.
    if target != "android":
        names = ["face_landmarker.task", "comparison.html"]
        names += ["models/" + name for name in MODELS]
        names += ["profiles/" + name for name in PROFILES]
        for name in names:
            yield "Luma/assets/" + name, "assets/" + name, None
    if target != "desktop":
        yield "LumaMobile/web/scenery.onnx", "assets/models/scenery.onnx", "assets/scenery.onnx"
    for name in VENDOR:
        src, apk = "prism/vendor/" + name, "assets/vendor/" + name
        if target != "android":
            yield "Luma/" + src, src, apk
        if target != "desktop":
            yield "LumaMobile/web/vendor/" + name, src, apk


def usable(path):
    return path.is_file() and path.stat().st_size > 0


def install(stream, path, length):
    if not 0 < length <= 512 * 1024 * 1024:
        raise ValueError(f"资源大小异常：{path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staging = Path(tmp.name)
    try:
        with staging.open("wb") as out:
            shutil.copyfileobj(stream, out, 1024 * 1024)
        if staging.stat().st_size != length:
            raise ValueError(f"资源长度不符：{path.name}")
        # Linking on the same volume is atomic and refuses an existing filename.
        try:
            os.link(staging, path)
        except FileExistsError:
            pass
        except OSError:
            # FAT and some mounted filesystems do not support hard links.
            with path.open("xb") as out, staging.open("rb") as src:
                shutil.copyfileobj(src, out, 1024 * 1024)
    finally:
        staging.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="准备拾光的离线资源，已有文件不会覆盖")
    parser.add_argument("--from-desktop", type=Path, metavar="DIR")
    parser.add_argument("--from-apk", type=Path, metavar="FILE")
    parser.add_argument("--target", choices=["both", "android", "desktop"], default="both")
    parser.add_argument("--check", action="store_true", help="仅检查目录，不写入")
    args = parser.parse_args()
    if not args.check and not (args.from_desktop or args.from_apk):
        parser.error("请选择 --from-desktop、--from-apk 或 --check")
    desktop = args.from_desktop
    if desktop is not None:
        if (desktop / "_internal").is_dir():
            desktop = desktop / "_internal"
        if not (desktop / "assets/models").is_dir():
            parser.error("请选择含有 _internal 的拾光桌面版目录，或直接指定 _internal")
    missing, copied, kept = [], 0, 0
    archive = ZipFile(args.from_apk) if args.from_apk and not args.check else None
    try:
        for rel, src, mobile in resources(args.target):
            dest = ROOT / rel
            if not dest.resolve().is_relative_to(ROOT):
                raise ValueError(f"目标超出仓库：{rel}")
            if usable(dest):
                kept += 1
                continue
            if not args.check and not dest.exists() and not dest.is_symlink():
                if desktop and usable(desktop / src):
                    origin = desktop / src
                    with origin.open("rb") as stream:
                        install(stream, dest, origin.stat().st_size)
                elif archive and mobile and mobile in archive.NameToInfo:
                    entry = archive.getinfo(mobile)
                    with archive.open(entry) as stream:
                        install(stream, dest, entry.file_size)
            if usable(dest):
                copied += 1
            else:
                missing.append(rel)
    finally:
        if archive:
            archive.close()
    print(f"新增 {copied} 个，保留 {kept} 个，缺失或为空 {len(missing)} 个。")
    if missing:
        print("\n".join(missing))
        raise SystemExit(1)


if __name__ == "__main__":
    main()

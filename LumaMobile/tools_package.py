"""Assemble a local Windows + Android bundle from completed application builds."""
from hashlib import file_digest
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

dist=Path(__file__).resolve().parents[1]/"dist"
version="4.0.3"
pc=dist/f"Luma{version}"
apk=dist/f"拾光-Android-{version}.apk"
compare=dist/f"拾光-{version}-人像修复对比.html"
archive=dist/f"拾光-{version}-Windows和安卓.zip"
required=[pc/"Luma.exe",pc/"使用说明.md",pc/"_internal"/"assets"/"models"/"portrait_blend.onnx",
          pc/"_internal"/"PySide6"/"QtWebEngineProcess.exe",pc/"_internal"/"prism"/"skin.js",apk]
if not all(p.is_file() for p in required):
    raise RuntimeError("先构建 Windows 与安卓端，并准备模型。")
inputs=[apk,pc/"Luma.exe",pc/"使用说明.md",pc/"样片室.html"]
if compare.is_file():inputs.append(compare)
inputs.extend(p for p in sorted((pc/"_internal").rglob("*")) if p.is_file())
print("Creating local archive",len(inputs),flush=True)
with ZipFile(archive,"x",ZIP_DEFLATED,compresslevel=1,allowZip64=True) as out:
    for p in inputs:
        out.write(p,p.relative_to(dist).as_posix(),compress_type=ZIP_STORED if p==apk else ZIP_DEFLATED)
with ZipFile(archive) as z:
    assert all(z.getinfo(p.relative_to(dist).as_posix()).file_size==p.stat().st_size for p in required)
with archive.with_suffix(".sha256").open("w",encoding="utf-8") as checksum:
    for file in (archive,apk):
        with file.open("rb") as obj:
            digest=file_digest(obj,"sha256").hexdigest()
        print(digest+"  "+file.name,file=checksum)
        print(file.name,file.stat().st_size,flush=True)

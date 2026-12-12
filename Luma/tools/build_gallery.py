"""Build the read-only offline demo from the fixed set of generated test exports."""

import base64
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("build/v4/proofs")
assets = base.parent / "assets"
files = (
    "lake",
    "blue",
    "sunset",
    "forest",
    "original",
    "complete",
    "removed",
    "skin",
    "lens",
    "matte",
    "mono",
)
photos = {
    name: "data:image/jpeg;base64,"
    + base64.b64encode((source / (name + ".jpg")).read_bytes()).decode("ascii")
    for name in files
}
template = (base / "gallery_template.html").read_text(encoding="utf-8")
html = template.replace("{{ICON}}", (assets / "logo.svg").read_text("utf8")).replace(
    "{{IMAGES}}", json.dumps(photos)
)
(assets / "comparison.html").write_text(html, encoding="utf-8")

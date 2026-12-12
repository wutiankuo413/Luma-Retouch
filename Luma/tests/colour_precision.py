"""ICC and bit-depth regressions, using synthetic samples and known D50 tristimuli."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engine
import numpy as np
from icc import PROFILES, SRGB, Proof, convert, read_profile, title
from photoio import Output, native, save
from PIL import Image
from recipe import Recipe


def check(d):
    w = 2048
    rgb = np.empty((48, w, 3), np.uint16)
    rgb[:] = np.uint16(np.linspace(0, 65535, w)).reshape(1, w, 1)
    rgb[0:10] = [0, 65535, 0]
    rgb[10:20] = [65535, 0, 0]
    rgb[20:30] = [13501, 35506, 48607]
    p3 = PROFILES["displayp3"]
    src = save(rgb, None, "样本.tif", d, Output("tif"), profile=p3)
    frame_rgb, _ = native(src)
    assert np.array_equal(frame_rgb.data, rgb) and frame_rgb.profile == p3
    clipped = convert(convert(rgb, p3, SRGB), SRGB, p3)
    assert abs(int(clipped[0, 0, 0])) > 12000
    recipe = Recipe()
    for opt in (Output("tif", space="source"), Output("png", space="displayp3", png16=True)):
        dest = engine.export(src, d, opt, recipe, engine.Scene())
        returned, _ = native(dest)
        assert returned.profile == p3 and returned.bits == 16
        assert np.array_equal(returned.data, rgb)
        assert len(np.unique(returned.data[-1, :, 1])) == w
        print(dest.name, title(returned.profile), len(np.unique(returned.data[-1, :, 1])), flush=True)
    for profile in ("prophoto", "adobergb", "rec2020", "srgb"):
        dest = engine.export(src, d, Output("tif", space=profile), recipe, engine.Scene())
        returned, _ = native(dest)
        assert returned.profile == PROFILES[profile]
        expected = convert(rgb, p3, PROFILES[profile])
        assert np.array_equal(expected, returned.data)
        print(profile, returned.data[0, 0], returned.data[26, 0])
    proof = Proof(SRGB, warn=True)
    display, pct = proof.view(rgb, p3)
    assert 40 < pct < 43 and np.array_equal(display[0, 0], [255, 36, 161])
    recipe.working = "prophoto"
    recipe.params.update(exposure=-5, sat=7)
    out = engine.export(src, d, Output("tif", space="prophoto"), recipe, engine.Scene())
    modified, _ = native(out)
    assert len(np.unique(modified.data[-1, :, 0])) > 1800
    print("prophoto working edits", len(np.unique(modified.data[-1, :, 0])), "proof", pct)
    dest = engine.export(src, d, Output("jpg", space="adobergb"), recipe, engine.Scene())
    assert Image.open(dest).info["icc_profile"] == PROFILES["adobergb"]
    profile_path = Path("C:/Windows/System32/spool/drivers/color/CoatedFOGRA39.icc")
    if profile_path.exists():
        p = Proof(read_profile(profile_path), warn=True)
        print("CMYK proof", p.view(rgb, p3)[1], flush=True)
    print("colour management OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))

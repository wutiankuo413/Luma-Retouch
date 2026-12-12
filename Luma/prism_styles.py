"""Translate a selected Prism 0.8 recipe into non-destructive native settings."""

from recipe import BANDS, Recipe

FILMS = {
    "海盐": {"sat": -13, "temp": -22, "shadow": 25, "light": 9, "tint": -8},
    "日落": {"temp": 36, "sat": 20, "contrast": 12, "tint": 13, "light": 5},
    "胶片": {"temp": 13, "contrast": 31, "fade": 32, "sat": -9, "high": -20, "vignette": 30},
    "青橙": {"shadow": 12, "split": 48, "contrast": 22, "sat": 14},
    "晴空": {"light": 12, "temp": -8, "sat": 25, "contrast": 9, "high": -18},
    "薄雾": {"fade": 23, "sat": -20, "tint": 14, "light": 10, "contrast": -8},
    "夜幕": {"temp": -26, "sat": -18, "contrast": 18, "light": -15, "vignette": 46},
    "银盐": {"sat": -100, "contrast": 25, "fade": 12, "vignette": 22},
    "杏桃": {"temp": 16, "light": 8, "tint": 9, "shadow": 18, "sat": -8},
    "白茶": {"temp": 7, "light": 16, "high": -9, "sat": -16, "fade": 6},
    "奶油": {"temp": 24, "sat": -11, "light": 10, "fade": 14, "contrast": -6},
    "松木": {"temp": -10, "tint": -20, "shadow": 20, "contrast": 23, "sat": -14},
    "冷白": {"temp": -17, "tint": 3, "light": 12, "sat": -12, "contrast": 11},
    "暖阳": {"temp": 26, "high": -13, "shadow": 15, "contrast": 15},
    "黑金": {"sat": -45, "temp": 23, "contrast": 29, "vignette": 21, "split": 19},
    "纪实": {"sat": -100, "contrast": 16, "shadow": -18, "grain": 20},
}
COLOR = dict(
    light="exposure",
    shadow="low",
    temp="warm",
    structure="clarity",
    sharp="sharp",
    tint="tint",
    vibrance="vibrance",
    sat="sat",
    contrast="contrast",
    high="high",
    grain="grain",
    fade="fade",
    vignette="vignette",
)
FACE = dict(
    beauty="ai",
    even="uniform",
    smooth="smooth",
    texture="texture",
    white="light",
    rosy="pink",
    bright="eyes",
    teeth="teeth",
    blemish="blemish",
    shadowEye="under",
    nasolabial="folds",
    tone="skinTemp",
    matte="shine",
    blush="blush",
    lipTone="lip",
    sculpt="contour",
    fillKey="fill",
    sideKey="sideLight",
    topKey="topLight",
    slim="slim",
    small="small",
    narrow="narrow",
    jaw="jaw",
    cheek="cheek",
    chin="chin",
    forehead="forehead",
    eyes="bigger",
    eyeGap="spacing",
    tilt="eyeTilt",
    noseW="nose",
    mouth="lipSize",
    smile="smile",
)
BODY = dict(waist="waist", longLeg="legLength", leg="legs", arm="arms", shoulder="shoulder", hip="hips")


def translate(entry):
    s = entry["style"]
    film = FILMS.get(s.get("film"), {})
    mix = max(0, min(1, float(s.get("amount", 100)) * 0.01))
    p = {v: round(float(s.get(k, 0)) + mix * film.get(k, 0)) for k, v in COLOR.items()}
    p["exposure"] += round(float(s.get("lux", 0)) * 0.45)
    if "split" in film:
        p.update(shadowsHue=-round(film["split"] * mix), lightsHue=round(film["split"] * 0.62 * mix))
    for src, keys in (("face", FACE), ("body", BODY)):
        part = entry.get(src, {})
        for k, v in keys.items():
            if k in part:
                p[v] = round(float(part[k]))
    for color, (key, _) in zip(("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink"), BANDS):
        for channel, val in s.get("hsl", {}).get(color, {}).items():
            if channel in ("h", "s", "l"):
                p[channel + "_" + key] = round(float(val))
    curves = {}
    for name, key in zip(("all", "red", "green", "blue"), ("rgb", "r", "g", "b")):
        a = s.get("curves", {}).get(name, [])
        if not a:
            continue
        if not (
            2 <= len(a) <= 16
            and all(len(t) == 2 and all(isinstance(v, int) and 0 <= v <= 255 for v in t) for t in a)
            and a[0][0] == 0
            and a[-1][0] == 255
            and all(i[0] < j[0] for i, j in zip(a, a[1:]))
        ):
            raise ValueError("曲线控制点无效")
        curves[key] = a
    return Recipe.restore(dict(params=p, curves=curves)).preset()

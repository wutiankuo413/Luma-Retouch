"""Run the real editor with the bundled examples in an isolated Qt profile."""

import sys, base64, time, tempfile, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prism_host import register, WebTools
from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import QApplication
from theme import ASSETS, install_style

register()
app = QApplication([])
install_style(app)
folder = Path("build/portrait403")
out = folder / ("web" if len(sys.argv) < 2 else sys.argv[1])
out.mkdir(exist_ok=True)


def wait(check, limit=190):
    t = time.monotonic()
    while time.monotonic() - t < limit:
        app.processEvents()
        if check():
            return
        time.sleep(0.02)
    raise TimeoutError("Qt editor timeout")


def js(code):
    done = []
    host.page.runJavaScript(code, done.append)
    wait(lambda: len(done) > 0)
    return done[0]


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    host = WebTools(Path(tmp), lambda *args: None, lambda item: item.cancel())
    host.setAttribute(Qt.WA_DontShowOnScreen)
    host.resize(1260, 760)
    host.show()
    events = []
    host.state.connect(lambda key, val: events.append(key))
    try:
        host.load(ASSETS / "courtyard.png", "test.png")
        wait(lambda: "loaded" in events)
        baseline = folder if (folder / "geometry.js").is_file() else Path("Luma/prism")
        old = (baseline / "geometry.js").read_text("utf8") + "\n" + (baseline / "skin.js").read_text("utf8")
        cases = Path("Luma/tests/skin_cases.js").read_text("utf8")
        js(
            "window.incomingExample=analysis.original.source;window.checkImages={};window.checkDone='';\n"
            + cases
            + "\ncheckPortrait((()=>{"
            + old
            + "\nreturn {faceRetouch,deform}})()).then(ans=>window.checkDone=JSON.stringify(ans)).catch(e=>window.checkDone=JSON.stringify({error:String(e.stack)}));"
        )
        wait(lambda: bool(js("!!window.checkDone")))
        data = json.loads(js("window.checkDone"))
        (out / "stats.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        if "error" in data:
            raise RuntimeError(data["error"])
        for k, v in data.items():
            if v.get("skipped"):
                print("skipped", k)
                continue
            pic = js("window.checkImages[" + json.dumps(k) + "]")
            (out / (k + ".png")).write_bytes(base64.b64decode(pic))
            print(
                k,
                v["width"],
                v["flat"],
                v["mindet"],
                v["inactive"],
                v["stats"]["nasolabial"],
                v["stats"]["shadowEye"],
                flush=True,
            )
        for k, v in data.items():
            if not v.get("skipped"):
                assert v["flat"][1] <= 1 and v["mindet"] > 0 and v["maxshift"] < 0.13 and not v["inactive"], k
        assert not data["glasses"].get("skipped")
    finally:
        host.shutdown()
        host.close()
        host.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()

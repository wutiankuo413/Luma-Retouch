"""Offline Qt integration of the bundled Prism workspace and PNG handoff."""

import os, sys, tempfile, time, json
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "windows")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prism_host import register, WebTools
from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import QApplication
from theme import install_style, ASSETS
from PIL import Image
import numpy as np

register()
app = QApplication([])
install_style(app)
temp = tempfile.TemporaryDirectory()
root = Path(temp.name)
ws = WebTools(root, lambda kind, name: root / (name + ".png"), lambda item: item.cancel())
ws.setAttribute(Qt.WA_DontShowOnScreen)
ws.resize(1330, 864)
ws.show()
log = []


def observe(k, v):
    print(k, str(v)[:250], flush=True)
    log.append((k, v))


ws.state.connect(observe)


def until(kind, limit=70):
    t = time.monotonic()
    while time.monotonic() - t < limit:
        app.processEvents()
        if any(k == "error" for k, _ in log):
            raise RuntimeError(log[-1])
        if any(k == kind for k, _ in log):
            return
        time.sleep(0.02)
    raise TimeoutError(kind)


try:
    ws.load(ASSETS / "courtyard.png", "试用.png", "面部重塑")
    until("loaded")
    info = json.loads(next(v for k, v in log if k == "loaded"))
    assert info["faces"] == 1 and info["failed"] is False
    ws.link.command.emit("send")
    until("returned")
    assert ws.link.output.exists()
    assert Image.open(ws.link.output).size == (1536, 1024)
    a = np.asarray(Image.open(ASSETS / "courtyard.png").convert("RGB"))
    b = np.asarray(Image.open(ws.link.output).convert("RGB"))
    print("roundtrip difference", abs(a.astype(float) - b).mean())
    assert abs(a.astype(float) - b).mean() < 1
finally:
    ws.shutdown()
    ws.close()
    ws.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    for i in range(20):
        app.processEvents()
        time.sleep(0.01)
    temp.cleanup()

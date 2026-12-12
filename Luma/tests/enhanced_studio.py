"""End-to-end interaction test of v3 panels, project compatibility and real demo edits."""

import os
import sys
import time
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from accelerator import runtime
from app import DEMO, Studio, install_style
from dialogs import ExportDialog
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from recipe import Recipe
from softproof import ColorDialog
from workspace import validate

app = QApplication([])
for f in ("msyh.ttc", "msyhbd.ttc", "segoeuib.ttf", "consola.ttf", "seguisym.ttf"):
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)
install_style(app)
temp = TemporaryDirectory()
root = Path(temp.name)
out = Path("build/v3/ui")
out.mkdir(parents=True, exist_ok=True)
errors = []


def event_error(kind, exc, tb):
    traceback.print_exception(kind, exc, tb)
    errors.append(str(exc))


sys.excepthook = event_error
s = Studio([DEMO],settings=QSettings(str(root / "prefs.ini"), QSettings.IniFormat))
s.warn = errors.append


def wait(predicate=None):
    t = time.time()
    while True:
        app.processEvents()
        if errors:
            raise ValueError(str(errors))
        if not (s.pool.activeThreadCount() or s.delay.isActive() or s.running or s.busy or s.thumb_active):
            time.sleep(0.015)
            app.processEvents()
            if (not predicate or predicate()) and not (
                s.pool.activeThreadCount() or s.delay.isActive() or s.running or s.busy
            ):
                return
        if time.time() - t > 120:
            raise TimeoutError(s.status_text.text())
        time.sleep(0.02)


def snap(name, ui=s):
    s.hide_toast()
    app.processEvents()
    ui.grab().save(str(out / (name + ".png")))


def run():
    wait()
    print("startup", s.size(), s.minimumSizeHint(), s.doc.path, s.status_text.text(), flush=True)
    assert not s.frame.scene.notes and len(s.frame.scene.faces) == 1
    snap("studio")
    ins = s.inspector
    ins.switch_bg(0)
    ins.smart_bg.click()
    wait()
    snap("background")
    print("auto bg", s.doc.recipe.background, flush=True)
    ins.use_styles["人物留彩"].click()
    wait()
    snap("mono")
    ins.switch_bg(2)
    ins.set_quality(2)
    wait()
    snap("cutout")
    ins.switch_bg(1)
    ins.show_depth.click()
    wait()
    snap("depth")
    s.reset()
    wait()
    ins.switch(6)
    s.use_tool("erasePick")
    photo = s.canvas._photo()
    QTest.mouseClick(
        s.canvas,
        Qt.LeftButton,
        pos=QPoint(int(photo.left() + 0.2 * photo.width()), int(photo.top() + 0.65 * photo.height())),
    )
    wait()
    assert s.doc.recipe.strokes[-1]["kind"] == "erasePick"
    snap("selection")
    ins.fix_rows["shadow"].slider.setValue(55)
    ins.direction.setCurrentText("左下")
    ins.fix("direction", "投影方向", "左下")
    ins.erase_go.click()
    wait()
    assert s.doc.recipe.repair["active"]
    snap("erase")
    saved = validate(Recipe.restore(s.doc.recipe.to_dict()))
    assert saved.repair["active"] and saved.repair["shadow"] == 55
    print("studio erase ok", flush=True)
    s.history(False)
    wait()
    assert not s.doc.recipe.repair["active"]
    ins.switch(3)
    dlg = ColorDialog(s)
    dlg.show()
    wait(lambda: dlg.go.isEnabled())
    dlg.output.setCurrentIndex(3)
    dlg.work.setCurrentIndex(4)
    dlg.gamut.setChecked(True)
    wait(lambda: dlg.go.isEnabled())
    snap("proof", dlg)
    print("proof", dlg.status.text(), flush=True)
    dlg.accept()
    wait()
    assert s.doc.recipe.working == "prophoto"
    dlg = ExportDialog(s, {"测试": [s.doc]}, str(root))
    dlg.show()
    dlg.fmt.setCurrentIndex(4)
    dlg.space.setCurrentIndex(4)
    app.processEvents()
    snap("export", dlg)
    dlg.accept()
    assert dlg.opts.png16 and dlg.opts.space == "displayp3"
    s.resize(1070, 690)
    ins.switch_bg(0)
    snap("compact")
    print(runtime.status(), runtime.providers, flush=True)
    print("enhanced UI OK", flush=True)


if __name__ == "__main__":
    try:
        run()
    finally:
        s.dirty = False
        s.close()
        temp.cleanup()

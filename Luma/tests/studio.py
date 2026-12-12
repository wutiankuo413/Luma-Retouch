"""Offline Qt integration exercise using the bundled portrait and a temporary project."""

import json
import os
import sys
import time
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import shutil

import dialogs
from app import DEMO, Studio, install_style, runtime
from photoio import Output
from PIL import Image
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from workspace import read_project

app = QApplication([])
for font in ("msyh.ttc", "msyhbd.ttc", "segoeuib.ttf", "consola.ttf", "seguisym.ttf", "seguiemj.ttf"):
    if Path("C:/Windows/Fonts/" + font).is_file():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + font)
install_style(app)
temp = TemporaryDirectory()
root = Path(temp.name)
out_folder = Path("build/v4/general-ui")
out_folder.mkdir(parents=True, exist_ok=True)
errors = []


def error(t, v, tb):
    traceback.print_exception(t, v, tb)
    errors.append(str(v))


sys.excepthook = error
s = Studio([DEMO],settings=QSettings(str(root / "prefs.ini"), QSettings.IniFormat))
s.warn = errors.append


def wait(check=None):
    start = time.monotonic()
    while True:
        app.processEvents()
        if errors:
            raise RuntimeError(str(errors))
        if check is None:
            if (
                not s.pool.activeThreadCount()
                and not s.running
                and not s.delay.isActive()
                and not s.busy
                and not s.thumb_active
            ):
                QTest.qWait(30)
                if not s.running and not s.delay.isActive() and not s.pool.activeThreadCount():
                    break
        elif check():
            break
        time.sleep(0.015)
        if time.monotonic() - start > 80:
            raise TimeoutError(f"{s.status_text.text()} {s.running} {s.busy}")
    app.processEvents()


def snap(name):
    QTest.qWait(80)
    s.grab().save(str(out_folder / (name + ".png")))


def test():
    wait()
    print(
        "startup", s.status_text.text(), s.frame.auto.scene, runtime.status(), s.minimumSizeHint(), flush=True
    )
    assert len(s.frame.scene.faces) == 1
    assert s.doc.recipe.params["ai"] > 0 and not s.sidebar.presets["自然精修"].icon().isNull()
    snap("studio")
    s.compare.click()
    s.inspector.switch(3)
    s.resize(1090, 680)
    snap("color")
    s.compare.click()
    s.resize(1450, 900)
    s.inspector.switch(4)
    s.inspector.set_background("蓝底")
    wait()
    snap("backdrop")
    s.inspector.switch(5)
    s.inspector.id_photo()
    wait()
    snap("id")
    s.history()
    s.history()
    wait()
    s.inspector.switch(0)
    q = s.inspector.rows["smooth"]
    ext = q.number.value()
    q.slider.setValue(70)
    assert s.doc.recipe.params["smooth"] == 70
    s.history()
    assert s.doc.recipe.params["smooth"] == ext
    s.history(True)
    assert s.doc.recipe.params["smooth"] == 70
    s.use_tool("heal")
    QTest.mouseClick(s.canvas, Qt.LeftButton, pos=s.canvas.rect().center())
    assert s.doc.recipe.strokes
    s.use_tool("")
    s.sidebar.query.setText("背景虚化 45，磨皮 36")
    s.sidebar.run_command()
    assert s.doc.recipe.params["smooth"] == 36 and s.doc.recipe.params["backBlur"] == 45
    wait()
    print("history, brush, command OK", flush=True)
    paths = [root / f"示例片 {i}.png" for i in (1, 2)]
    for f in paths:
        shutil.copyfile(DEMO, f)
    s.import_paths(paths)
    wait()
    assert len(s.photos) == 2 and s.doc.recipe and s.doc.path == paths[0]
    s.sidebar.use("清冷写真")
    s.doc.recipe.background.update(style="通透绿意", focus=[0.24, 0.42])
    s.doc.recipe.working = "prophoto"
    s.doc.recipe.delivery = "displayp3"
    s.mark(dict(kind="heal", points=[[0.27, 0.51]], radius=0.005, power=0.7))
    wait()
    s.begin("同步", s.photos[1:], source=s.doc.recipe.clone(), parts={"face", "color", "body", "back"})
    wait()
    assert s.photos[1].recipe.params["warm"] == s.doc.recipe.params["warm"]
    assert s.photos[1].recipe.background["style"] == "通透绿意"
    assert s.photos[1].recipe.background["focus"] is None and not s.photos[1].recipe.strokes
    assert s.photos[1].recipe.delivery == "displayp3"
    s.switch_page(1)
    s.analyse_set()
    wait()
    assert sum(d.duplicate for d in s.photos) == 1
    snap("grid")
    s.switch_page(0)
    wait()
    s.begin("智修", s.photos, profile="轻柔保真")
    wait()
    assert all(d.profile == "轻柔保真" for d in s.photos)
    s.project = root / "人像.luma"
    assert s.save_project()
    before = s.doc.recipe.to_dict()
    s.open_project(s.project)
    wait()
    assert s.doc.recipe.to_dict() == before
    old = json.loads(s.project.read_text("utf8"))
    old["version"] = 2
    for item in old["photos"]:
        for k in ("working", "background", "delivery", "intent", "bpc", "repair"):
            item["edit"].pop(k, None)
    old_path = root / "旧版.luma"
    old_path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf8")
    prior, _ = read_project(old_path)
    assert prior[0].recipe.delivery == "srgb" and prior[0].recipe.strokes == s.photos[0].recipe.strokes
    assert prior[1].recipe.background["style"] == "原色" and not prior[1].recipe.strokes
    print("v2 migration, sync, pick best, adaptive batch and project OK", flush=True)

    def close_message():
        dlg = app.activeModalWidget()
        if isinstance(dlg, QMessageBox):
            print("result", dlg.text(), flush=True)
            dlg.reject()

    timer = QTimer()
    timer.timeout.connect(close_message)
    timer.start(60)
    s.begin("导出", s.photos, opts=Output("png", png16=True, space="recipe"), folder=root)
    wait()
    timer.stop()
    assert len(s.outputs) == 2 and not s.errors
    assert all(Image.open(p).size == Image.open(DEMO).size for p in s.outputs)
    assert all(f.read_bytes() == DEMO.read_bytes() for f in paths)
    for path in s.outputs:
        from icc import PROFILES
        from photoio import native

        check, _ = native(path, 304)
        assert check.bits == 16 and check.profile == PROFILES["displayp3"]
    for dlg in [
        dialogs.ExportDialog(s, {"全部": s.photos}, str(root)),
        dialogs.CropDialog(s, s.frame, s.doc.recipe, s.frame.base),
        dialogs.SyncDialog(s, {"全部": s.photos}),
    ]:
        dlg.show()
        app.processEvents()
        dlg.grab().save(str(out_folder / (type(dlg).__name__ + ".png")))
        dlg.reject()
    print("export, dialogs OK", flush=True)


if __name__ == "__main__":
    try:
        test()
    finally:
        s.dirty = False
        s.busy = False
        s.close()
        temp.cleanup()

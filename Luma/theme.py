import numpy as np
from engine import ASSETS
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

ACC = "#b6a3ff"
STYLE = """
QWidget {color:#e8e8ee;font:13px 'Microsoft YaHei UI';}
QMainWindow,QDialog {background:#202125}
QWidget#pane {background:#202125}
QWidget#tools {background:#1b1c20}
QWidget#bar {background:#232429}
QWidget#well {background:#141518}
QWidget#line {background:#33343b}
QLabel#muted {color:#9a9daa;font-size:12px}
QLabel#caption {color:#c0c1cd;font-size:12px}
QLabel#heading {font-size:14px;font-weight:600}
QLabel#word {font:700 20px 'Segoe UI';letter-spacing:1px}
QLabel#accent {color:#c0b3ff;font-size:12px}
QLabel#value {color:#d8d8e4;background:#2b2d33;border-radius:4px;font:12px 'Consolas'}
QPushButton {border:1px solid transparent;border-radius:6px;background:transparent;padding:5px 8px;color:#d6d8e0}
QPushButton:hover {background:#33353c;color:white}
QPushButton:pressed {background:#41424b}
QPushButton:disabled {color:#777985}
QPushButton:checked {background:#3b354f;color:#c8baff}
QPushButton:focus {border-color:#736696}
QPushButton#primary {background:#b6a3ff;color:#201832;font-weight:600;padding:6px 17px}
QPushButton#primary:hover {background:#c9bcff}
QPushButton#primary:disabled {background:#524b68;color:#a79ebe}
QPushButton#secondary {background:#303138;border-color:#41434c;padding:6px 12px}
QPushButton#secondary:hover {background:#3a3b46}
QPushButton#small {padding:3px}
QPushButton#tab {padding:8px 3px;border:0;border-bottom:2px solid transparent;border-radius:0;color:#a6a7b4}
QPushButton#tab:checked {color:#c1afff;border-bottom:2px solid #b6a3ff;background:transparent;font-weight:600}
QPushButton#tile {padding:0;border:2px solid transparent;border-radius:7px;background:#2b2c31}
QPushButton#tile:checked {border-color:#b6a3ff}
QPushButton#tile:hover {border-color:#e1ddff}
QScrollArea,QScrollArea>QWidget>QWidget {background:transparent;border:none}
QScrollBar {background:transparent;border:none}
QScrollBar:vertical {width:7px}
QScrollBar:horizontal {height:7px}
QScrollBar::handle {background:#41434c;border-radius:3px;min-height:30px;min-width:25px}
QScrollBar::handle:hover {background:#60626a}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent}
QToolTip {color:#ecebf6;background:#373843;padding:5px;border:1px solid #4b4b55}
QLineEdit,QComboBox {background:#303138;color:#eeeeef;padding:7px;border:1px solid #4b4b55;border-radius:4px}
QComboBox QAbstractItemView,QMenu {background:#28292e;color:#eee;selection-background-color:#514768}
QProgressBar {background:#34353d;border:0;border-radius:4px}
QProgressBar::chunk {background:#b6a3ff;border-radius:4px}
"""


def image(a):
    a = np.ascontiguousarray(a)
    return QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format_RGB888).copy()


def icon(name, color="#d0d1dc", size=17):
    svg = (
        (ASSETS / "icons" / (name + ".svg"))
        .read_text()
        .replace("currentColor", color)
        .replace('width="2"', 'width="1.75"')
    )
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def button(title="", symbol="", tip="", style="", on=None):
    b = QPushButton(title)
    if symbol:
        b.setIcon(icon(symbol, "#211934" if style == "primary" else "#d0d1dc"))
        b.setIconSize(QSize(17, 17))
        if not title:
            b.setFixedSize(30, 30)
            style = style or "small"
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.setToolTip(tip)
    b.setAccessibleName(title or tip)
    if on:
        b.clicked.connect(lambda checked=False: on())
    return b


def label(text, style=""):
    t = QLabel(text)
    t.setTextFormat(Qt.PlainText)
    t.setObjectName(style)
    return t


def box(vertical=False, style="", margin=(0, 0, 0, 0), gap=0):
    a = QWidget()
    a.setObjectName(style)
    layout = (QVBoxLayout if vertical else QHBoxLayout)(a)
    layout.setContentsMargins(*margin)
    layout.setSpacing(gap)
    return a, layout


def line(vertical=False):
    a = QFrame()
    a.setObjectName("line")
    (a.setFixedWidth if vertical else a.setFixedHeight)(1)
    return a


def scroll(content, horizontal=False):
    a = QScrollArea()
    a.setWidgetResizable(True)
    a.setWidget(content)
    if horizontal:
        a.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    else:
        a.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return a


def tile(b, img, w, h):
    w, h = w - 6, h - 6
    pm = QPixmap(w * 2, h * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(0, 0, w * 2, h * 2, 9, 9)
    p.setClipPath(path)
    scale = max(2 * w / img.width(), 2 * h / img.height())
    rw, rh = img.width() * scale, img.height() * scale
    p.drawImage(QRectF(w - rw / 2, (2 * h - rh) * 0.41, rw, rh), img)
    p.end()
    pm.setDevicePixelRatio(2)
    b.setIcon(QIcon(pm))
    b.setIconSize(QSize(w, h))


class Slider(QSlider):
    def __init__(self, signed=False):
        super().__init__(Qt.Horizontal)
        self.setRange(-100 if signed else 0, 100)
        self.setFixedHeight(20)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        e.ignore()

    def move_to(self, e):
        ratio = (e.position().x() - 6) / max(self.width() - 12, 1)
        self.setValue(round(self.minimum() + ratio * (self.maximum() - self.minimum())))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.move_to(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self.move_to(e)

    def mouseDoubleClickEvent(self, e):
        self.setValue(getattr(self, "default", max(0, self.minimum())))

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.isEnabled():
            p.setOpacity(0.32)
        p.setRenderHint(QPainter.Antialiasing)
        x = 6 + (self.width() - 12) * (self.value() - self.minimum()) / (self.maximum() - self.minimum())
        start = self.width() / 2 if self.minimum() < 0 else 6
        p.setPen(QPen(QColor("#474954"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(6, 10, self.width() - 6, 10)
        p.setPen(QPen(QColor(ACC), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(start, 10), QPointF(x, 10))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACC if self.hasFocus() or self.underMouse() else "#e6e4ee"))
        p.drawEllipse(QPointF(x, 10), 5.2, 5.2)
        p.end()


class Histogram(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(72)
        self.bins = []

    def set_rgb(self, a):
        rgb = a[::4, ::4]
        self.bins = [
            np.convolve(np.bincount(c.ravel(), minlength=256), [1, 2, 3, 2, 1], mode="same")
            for c in np.moveaxis(rgb, 2, 0)
        ]
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#191a1e"))
        p.setPen(QColor("#303138"))
        for i in range(1, 4):
            p.drawLine(i * w // 4, 0, i * w // 4, h)
        if self.bins:
            p.setRenderHint(QPainter.Antialiasing)
            p.setCompositionMode(QPainter.CompositionMode_Plus)
            v = max(1, np.percentile(self.bins, 99.5))
            for data, c in zip(self.bins, ["#c84054", "#45a566", "#455fc6"]):
                path = QPainterPath(QPointF(0, h))
                for i, b in enumerate(data):
                    path.lineTo(i * w / 255, h - 1 - (h - 4) * min(1, b / v) ** 0.65)
                path.lineTo(w, h)
                p.fillPath(path, QColor(c))
        p.end()


from colors import curve_table
from PySide6.QtCore import Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QComboBox, QMenu, QSpinBox

STYLE += """
QWidget#side {background:#242529}
QWidget#strip {background:#191a1f;border-radius:7px}
QWidget#smart {background:#2a2933;border:1px solid #3b3849;border-radius:10px}
QLabel#subtitle {color:#aaa6bd;font-size:11px}
QLabel#explain {color:#c4bfd3;font-size:12px}
QLabel#large {font-weight:600;font-size:16px;color:#f0eff7}
QLabel#pill {color:#d1c4ff;background:#423b5a;border-radius:4px;padding:2px 5px;font-size:11px}
QLabel#value:disabled {color:#797b86}
QPushButton#hint {font-size:12px;color:#bcbcc8;padding:4px}
QPushButton#note {font-size:12px;color:#c3b3ff;background:#38324c;padding:4px 8px}
QPushButton#note:hover {background:#47405f;color:#efeaff}
QPushButton#selected {background:#514968;color:#eee7ff}
QPushButton#left {text-align:left;padding:6px;color:#dbdbe5}
QPushButton#section {text-align:left;color:#e7e7ef;font-weight:600;padding:5px 0;font-size:13px}
QPushButton#section:hover {background:transparent;color:#c3b5f6}
QPushButton#flat {padding:5px 7px;font-size:12px}
QPushButton#flat:checked {background:#373640;color:#e6e1fe}
QPushButton#slim {padding:4px 5px;color:#d0d1d7;font-size:12px;background:#303137}
QPushButton#slim:hover {background:#3a3b44}
QPushButton#slim:checked {background:#403655;border:1px solid #9d87e9;color:#dfd6ff}
QPushButton#tag {color:#b0b2c1;padding:3px 6px;border-radius:4px;font-size:12px}
QPushButton#tag:checked {color:#e2d8ff;background:#443d5e}
QToolButton {border:0;border-bottom:2px solid transparent;padding:6px 1px;background:transparent;color:#a6a7b5;font-size:12px}
QToolButton:hover {background:#2d2f36;color:#ffffff}
QToolButton:checked {color:#c8b6ff;border-bottom-color:#b6a3ff}
QPushButton::menu-indicator {image:none;width:0}
QPushButton#assist {padding:3px 6px}
QPushButton#device {color:#aaaebe;font-size:11px;padding:5px 1px}
QPushButton#device:hover {color:#dfd6ff}
QLineEdit {padding:6px;background:#191a20;border:1px solid #383940}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus {border:1px solid #a294db}
QComboBox {padding:6px 8px;background:#2e3036;border:1px solid #41434d;min-height:17px}
QComboBox::drop-down {border:0;width:20px}
QComboBox::down-arrow {width:12px;height:12px;image:url(DOWN_ICON)}
QComboBox QAbstractItemView {border:1px solid #494952;outline:0;padding:4px;selection-color:#f0eafa}
QComboBox:disabled {color:#777a8c}
QComboBox#quiet {background:#25262d;border:1px solid #3b3d48;font-size:12px}
QMenu {background:#2a2b31;color:#efeff3;border:1px solid #41434d;padding:5px}
QMenu::item {padding:7px 23px 7px 12px;border-radius:5px}
QMenu::item:selected {background:#48415e;color:white}
QMenu::item:disabled {color:#797a82}
QMenu::separator {height:1px;background:#3c3d45;margin:4px}
QSpinBox {font:12px 'Consolas';padding:4px;color:#d8d8e4;background:#2d2e34;border:1px solid transparent;border-radius:4px}
QSpinBox:disabled {color:#696974}
QCheckBox {spacing:7px;color:#d7d7e1;font-size:12px}
QCheckBox::indicator {width:14px;height:14px;border-radius:4px;background:#282930;border:1px solid #51535e}
QCheckBox::indicator:checked {background:#b8a6ff;image:url(CHECK_ICON);border-color:#b8a6ff}
QCheckBox:disabled {color:#888a94}
QListWidget {border:none;outline:0;background:#17181b;selection-background-color:#383347}
QListWidget::item {padding:6px;border:1px solid transparent;border-radius:7px;color:#cacbd6}
QListWidget::item:selected {border:1px solid #b7a2ff;background:#373344;color:#efeaff}
QListWidget::item:hover {background:#2a2b32}
""".replace("DOWN_ICON", (ASSETS / "icons/chevron-down.svg").as_posix()).replace(
    "CHECK_ICON", (ASSETS / "icons/check.svg").as_posix()
)


def install_style(app):
    app.setStyle("Fusion")
    dark = app.palette()
    for role, c in [
        (QPalette.Window, "#202125"),
        (QPalette.Button, "#303138"),
        (QPalette.Base, "#24252b"),
        (QPalette.Text, "#ececf1"),
        (QPalette.ButtonText, "#ebebf0"),
        (QPalette.WindowText, "#ebebf0"),
        (QPalette.Highlight, "#635398"),
        (QPalette.HighlightedText, "#ffffff"),
        (QPalette.PlaceholderText, "#858795"),
    ]:
        dark.setColor(role, QColor(c))
    app.setPalette(dark)
    app.setStyleSheet(STYLE)


def clear(l):
    while l.count():
        item = l.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


def menu(owner, items):
    m = QMenu(owner)
    for row in items:
        if not row:
            m.addSeparator()
            continue
        name, fn, *more = row
        act = m.addAction(name)
        if more and more[0]:
            act.setIcon(icon(more[0]))
        if fn is None:
            act.setEnabled(False)
        else:
            act.triggered.connect(lambda checked=False, f=fn: f())
    return m


def menu_button(name, symbol, items, tip="", style=""):
    b = button(name, symbol, tip, style)
    b.setMenu(menu(b, items))
    return b


def option_label(text):
    a = label(text, "muted")
    a.setWordWrap(True)
    return a


class Choice(QComboBox):
    def __init__(self, names=(), fn=None):
        super().__init__()
        self.addItems(list(names))
        self.setMaxVisibleItems(18)
        self.setCursor(Qt.PointingHandCursor)
        if fn:
            self.activated.connect(lambda i: fn(i))

    def wheelEvent(self, event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


class Number(QSpinBox):
    def __init__(self, lo, hi):
        super().__init__()
        self.setRange(lo, hi)
        self.setButtonSymbols(QSpinBox.NoButtons)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignCenter)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class Row(QWidget):
    changed = Signal(int)

    def __init__(self, name, lo=0, hi=100, default=0, tip="", width=86):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.setFixedHeight(34)
        self.title = label(name, "caption")
        self.title.setFixedWidth(width)
        self.slider = Slider(lo < 0)
        self.slider.setRange(lo, hi)
        self.slider.setAccessibleName(name)
        self.slider.default = default
        self.number = Number(lo, hi)
        self.number.setAccessibleName(name + " 数值")
        self.number.setFixedSize(40, 24)
        self.slider.valueChanged.connect(self._change)
        self.number.valueChanged.connect(self.slider.setValue)
        self.set(default)
        layout.addWidget(self.title)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.number)
        if tip:
            self.setToolTip(tip)

    def _change(self, value):
        self.number.setValue(value)
        self.changed.emit(value)

    def set(self, value):
        self.blockSignals(True)
        self.slider.setValue(int(value))
        self.number.setValue(int(value))
        self.blockSignals(False)


class Curve(QWidget):
    edited = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(148)
        self.channel = "rgb"
        self.points = [(0, 0), (255, 255)]
        self.picked = -1
        self.setCursor(Qt.CrossCursor)
        self.setToolTip("单击添加控制点，拖动调整，右击删除。双击恢复直线。")

    def change(self, channel, points):
        self.channel = channel
        self.points = sorted((int(x), int(y)) for x, y in points)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 16, self.height() - 16
        p.fillRect(self.rect(), QColor("#191a1e"))
        p.translate(8, 8)
        p.setPen(QColor("#35363d"))
        for i in range(5):
            p.drawLine(QPointF(w * i / 4, 0), QPointF(w * i / 4, h))
            p.drawLine(QPointF(0, h * i / 4), QPointF(w, h * i / 4))
        p.drawLine(0, h, w, 0)
        points = curve_table(self.points, 256)
        s = QPainterPath(QPointF(0, h * (1 - points[0])))
        for i, v in enumerate(points):
            s.lineTo(w * i / 255, h * (1 - v))
        c = QColor({"rgb": ACC, "r": "#fa8582", "g": "#8bddad", "b": "#87adff"}[self.channel])
        p.setPen(QPen(c, 2))
        p.drawPath(s)
        p.setBrush(QColor("#ecebf1"))
        for x, y in self.points:
            p.drawEllipse(QPointF(x * w / 255, (1 - y / 255) * h), 4, 4)
        p.end()

    def xy(self, e):
        return (
            max(0, min(255, round((e.position().x() - 8) * 255 / (self.width() - 16)))),
            max(0, min(255, round((1 - (e.position().y() - 8) / (self.height() - 16)) * 255))),
        )

    def mousePressEvent(self, e):
        x, y = self.xy(e)
        idx = min(range(len(self.points)), key=lambda i: abs(x - self.points[i][0]))
        close = abs(self.points[idx][0] - x) < 10
        if e.button() == Qt.RightButton:
            if close and 0 < idx < len(self.points) - 1:
                self.points.pop(idx)
                self.emit()
            return
        if not close and len(self.points) < 14:
            self.points.append((x, y))
            self.points.sort()
            self.picked = self.points.index((x, y))
            self.emit()
        else:
            self.picked = idx

    def emit(self):
        self.update()
        self.edited.emit([list(item) for item in self.points])

    def mouseMoveEvent(self, e):
        if self.picked < 0:
            return
        x, y = self.xy(e)
        i = self.picked
        if i in (0, len(self.points) - 1):
            x = self.points[i][0]
        else:
            x = max(self.points[i - 1][0] + 1, min(self.points[i + 1][0] - 1, x))
        self.points[i] = (x, y)
        self.emit()

    def mouseReleaseEvent(self, e):
        self.picked = -1

    def mouseDoubleClickEvent(self, e):
        self.points = [(0, 0), (255, 255)]
        self.picked = -1
        self.emit()

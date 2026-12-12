"""Photo viewport with a movable original/retouched comparison boundary."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


class Canvas(QWidget):
    zoomChanged = Signal(int)
    stroke = Signal(object)
    pointPicked = Signal(float, float)
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._before = QImage()
        self._after = QImage()
        self._compare = self._original = self._heal = False
        self._radius = 12
        self._tool = ""
        self._points = []
        self.captions = ("原图", "效果")
        self._source = None
        self.power = 0.9
        self._split = 0.5
        self._scale = 1.0
        self._fitting = True
        self._offset = QPointF()
        self._drag = None
        self._pointer = None

    def set_images(self, original: QImage, edited: QImage, reset: bool = False):
        changed = self._before.size() != original.size()
        self._before = original
        self._after = edited if not edited.isNull() else original
        if reset or changed:
            self._drag = None
            self._points = []
            self._source = None
            self._split = 0.5
            self.fit()
        else:
            self.update()

    def set_preview(self, img):
        if img.size() == self._before.size():
            self._after = img
            self.update()

    def set_compare(self, enabled: bool):
        self._compare = enabled
        if not enabled and self._drag == "split":
            self._drag = None
        self._refresh()

    def set_original(self, enabled: bool):
        self._original = enabled
        self._refresh()

    def set_tool(self, tool):
        self._heal = bool(tool)
        if tool != self._tool:
            self._source = None
            self._points = []
            self._drag = None
        self._tool = tool
        self._refresh()

    def _uv(self, pos):
        r = self._photo()
        return [
            max(0.0, min(1.0, (pos.x() - r.left()) / r.width())),
            max(0.0, min(1.0, (pos.y() - r.top()) / r.height())),
        ]

    def set_radius(self, px: int):
        self._radius = max(1, px)
        self.update()

    def _center(self):
        return QPointF(self.width() / 2, self.height() / 2)

    def _photo(self):
        c = self._center() + self._offset
        w = self._before.width() * self._scale
        h = self._before.height() * self._scale
        return QRectF(c.x() - w / 2, c.y() - h / 2, w, h)

    def _visible(self):
        return self._photo().intersected(QRectF(self.rect()))

    def _fit_scale(self):
        if self._before.isNull():
            return 1.0
        return min(
            max(1, self.width() - 40) / self._before.width(),
            max(1, self.height() - 40) / self._before.height(),
            1.0,
        )

    def fit(self):
        self._fitting = True
        self._scale = self._fit_scale()
        self._offset = QPointF()
        self._refresh(zoom=True)

    def _clamp(self):
        # Keep a portion of the image within reach, including during manual pans.
        r = self._photo()
        dx = max(0.0, (r.width() + self.width()) / 2 - min(100, r.width(), self.width()))
        dy = max(0.0, (r.height() + self.height()) / 2 - min(100, r.height(), self.height()))
        self._offset = QPointF(max(-dx, min(dx, self._offset.x())), max(-dy, min(dy, self._offset.y())))

    def zoom_by(self, factor: float):
        self._zoom_at(factor, self._center())

    def native(self, u=0.5, v=0.5):
        if self._before.isNull():
            return
        self._scale = 1.0 / self.devicePixelRatioF()
        self._fitting = False
        self._offset = QPointF(
            (0.5 - u) * self._before.width() * self._scale, (0.5 - v) * self._before.height() * self._scale
        )
        self._clamp()
        self._refresh(zoom=True)

    def _zoom_at(self, factor, anchor):
        if self._before.isNull() or factor <= 0:
            return
        scale = max(min(0.05, self._fit_scale()), min(12.0, self._scale * factor))
        rel = anchor - self._center()
        # The same image pixel stays under the pointer after scaling.
        self._offset = rel + (self._offset - rel) * (scale / self._scale)
        self._scale = scale
        self._fitting = False
        self._clamp()
        self._refresh(zoom=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fitting:
            self.fit()
        else:
            self._clamp()
            self._refresh()

    def _split_x(self, visible):
        return visible.left() + self._split * visible.width()

    def _on_divider(self):
        if self._pointer is None or not self._compare or self._original:
            return False
        r = self._visible()
        dx = abs(self._pointer.x() - self._split_x(r))
        dy = abs(self._pointer.y() - r.center().y())
        return r.contains(self._pointer) and (dx < 7 or dx * dx + dy * dy <= 17 * 17)

    def _healing(self):
        return (
            self._heal
            and not self._original
            and self._pointer is not None
            and self._visible().contains(self._pointer)
            and (not self._compare or self._pointer.x() > self._split_x(self._visible()))
        )

    def _refresh(self, zoom=False):
        if zoom:
            self.zoomChanged.emit(round(self._scale * 100) if not self._before.isNull() else 0)
        if self._drag == "pan":
            cursor = Qt.ClosedHandCursor
        elif self._drag == "split" or self._on_divider():
            cursor = Qt.SplitHCursor
        elif self._healing():
            cursor = Qt.BlankCursor
        elif self._pointer is not None and self._photo().contains(self._pointer):
            cursor = Qt.OpenHandCursor
        else:
            cursor = Qt.ArrowCursor
        if self.cursor().shape() != cursor:
            self.setCursor(cursor)
        self.update()

    def wheelEvent(self, event):
        if self._drag == "stroke":
            return
        if self._before.isNull():
            event.ignore()
            return
        self._pointer = event.position()
        step = event.angleDelta().y() / 120 or event.pixelDelta().y() / 80
        if step:
            self._zoom_at(1.2**step, self._pointer)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton or self._before.isNull():
            return
        self._pointer = event.position()
        self._drag = None
        if self._on_divider():
            self._split = 0.5
            self._refresh()
        elif not self._healing():
            if self._fitting:
                self._zoom_at(1 / self._scale if self._scale < 0.85 else 2, self._pointer)
            else:
                self.fit()

    def mousePressEvent(self, event):
        if self._before.isNull():
            return
        self._pointer = event.position()
        if event.button() == Qt.MiddleButton:
            self._drag = "pan"
        elif event.button() == Qt.LeftButton:
            if self._on_divider():
                self._drag = "split"
            elif self._healing():
                if self._tool == "clone" and (self._source is None or event.modifiers() & Qt.AltModifier):
                    self._source = self._uv(self._pointer)
                    self.status.emit("已取样，涂抹目标位置")
                else:
                    self._drag = "stroke"
                    self._points = [self._uv(self._pointer)]
            elif self._photo().contains(self._pointer) and event.modifiers() & Qt.ControlModifier:
                self.pointPicked.emit(*self._uv(self._pointer))
            else:
                self._drag = "pan"
        self._refresh()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._drag == "pan" and self._pointer is not None:
            self._fitting = False
            self._offset += pos - self._pointer
            self._clamp()
        elif self._drag == "split":
            r = self._visible()
            self._split = max(0.025, min(0.975, (pos.x() - r.left()) / max(1, r.width())))
        elif self._drag == "stroke" and len(self._points) < 3998:
            p = self._uv(pos)
            if p != self._points[-1]:
                self._points.append(p)
        self._pointer = pos
        self._refresh()

    def mouseReleaseEvent(self, event):
        if self._drag == "stroke" and self._points:
            pos = self._uv(event.position())
            if pos != self._points[-1]:
                self._points.append(pos)
            radius = self._radius / max(self._before.width(), self._before.height())
            if self._tool != "push" or len(self._points) > 1:
                mark = dict(kind=self._tool, points=self._points, radius=min(0.45, radius), power=self.power)
                if self._tool == "clone":
                    mark["source"] = self._source
                self.stroke.emit(mark)
            self._points = []
        self._drag = None
        self._pointer = event.position() if QRectF(self.rect()).contains(event.position()) else None
        self._refresh()

    def leaveEvent(self, event):
        if not self._drag:
            self._pointer = None
            self._refresh()
        super().leaveEvent(event)

    @staticmethod
    def _badge(painter, left, top, text):
        box = QRectF(left, top, 46, 24)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(20, 21, 24, 178))
        painter.drawRoundedRect(box, 5, 5)
        painter.setFont(QFont("Microsoft YaHei UI", 9))
        painter.setPen(Qt.white)
        painter.drawText(box, Qt.AlignCenter, text)

    def _divider(self, painter, r, x):
        painter.save()
        painter.setClipRect(r)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(0, 0, 0, 55), 3))
        painter.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        painter.setPen(QPen(Qt.white, 1.5))
        painter.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        if r.height() > 104:
            if x - r.left() > 67:
                self._badge(painter, r.left() + 11, r.top() + 11, self.captions[0])
            if r.right() - x > 67:
                self._badge(painter, r.right() - 57, r.top() + 11, self.captions[1])
        painter.translate(x, r.center().y())
        painter.setPen(QPen(QColor(0, 0, 0, 50), 1))
        painter.setBrush(Qt.white)
        painter.drawEllipse(QPointF(), 14, 14)
        painter.setPen(QPen(QColor("#34303e"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for sign in (-1, 1):
            painter.drawPolyline(
                QPolygonF([QPointF(sign * 3, -3.5), QPointF(sign * 6.5, 0), QPointF(sign * 3, 3.5)])
            )
        painter.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#141518"))
        if self._before.isNull():
            p.end()
            return
        target = self._photo()
        visible = self._visible()
        p.setRenderHint(QPainter.SmoothPixmapTransform, self._scale < 2)
        p.drawImage(target, self._before if self._original else self._after)
        if self._compare and not self._original:
            x = self._split_x(visible)
            p.save()
            p.setClipRect(QRectF(visible.left(), visible.top(), x - visible.left(), visible.height()))
            p.drawImage(target, self._before)
            p.restore()
            self._divider(p, visible, x)
        if self._tool == "clone" and self._source and not self._original:
            x = target.left() + target.width() * self._source[0]
            y = target.top() + target.height() * self._source[1]
            p.setPen(QPen(Qt.white, 1.5))
            p.drawLine(QPointF(x - 9, y), QPointF(x + 9, y))
            p.drawLine(QPointF(x, y - 9), QPointF(x, y + 9))
        if self._points and self._drag == "stroke":
            p.save()
            p.setClipRect(visible)
            p.setRenderHint(QPainter.Antialiasing)
            points = QPolygonF(
                [
                    QPointF(target.left() + u * target.width(), target.top() + v * target.height())
                    for u, v in self._points
                ]
            )
            positive = self._tool in ("paint", "foreground", "protect")
            color = QColor(88, 220, 206, 105) if positive else QColor(243, 106, 145, 110)
            p.setPen(
                QPen(color, max(1, 2 * self._radius * self._scale), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            )
            if self._tool in ("linear", "radial"):
                p.setPen(QPen(Qt.white, 2, Qt.DashLine))
                p.drawLine(points[0], points[-1])
                if self._tool == "radial":
                    radius = (
                        (points[0].x() - points[-1].x()) ** 2 + (points[0].y() - points[-1].y()) ** 2
                    ) ** 0.5
                    p.drawEllipse(points[0], radius, radius)
            elif len(points) == 1:
                p.drawPoint(points[0])
            else:
                p.drawPolyline(points)
            p.restore()
        if self._healing() and self._drag in (None, "stroke") and not self._on_divider():
            p.setRenderHint(QPainter.Antialiasing)
            radius = max(1.5, self._radius * self._scale)
            p.setBrush(QColor(182, 163, 255, 36))
            p.setPen(QPen(QColor(0, 0, 0, 145), 3))
            p.drawEllipse(self._pointer, radius, radius)
            p.setPen(QPen(Qt.white, 1.4))
            p.drawEllipse(self._pointer, radius, radius)
            p.drawPoint(self._pointer)
        p.end()

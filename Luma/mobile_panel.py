"""Qt controls for a temporary phone pairing, never started automatically."""

import time
import queue
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QVBoxLayout, QApplication, QLabel
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtNetwork import QNetworkInterface
from theme import label, button, box, Choice, option_label
from accelerator import runtime


def endpoints():
    from phone_link import address_type

    choices = {}
    for interface in QNetworkInterface.allInterfaces():
        if not interface.flags() & QNetworkInterface.IsRunning:
            continue
        for entry in interface.addressEntries():
            ip = entry.ip().toString()
            kind = address_type(ip)
            if kind in (None, 4):
                continue
            title = interface.humanReadableName()
            preferred = kind == 0 and "tailscale" in title.lower()
            kindname = "异地 · Tailscale" if preferred else "同一网络 · " + title[:16]
            choices[ip] = (
                0 if preferred else 2 if "vEthernet" in title or "VMware" in title else 1,
                kindname + "    " + ip,
            )
    return sorted(choices, key=lambda ip: choices[ip]), choices


def make_qr(ticket):
    import qrcode
    import io

    qr = qrcode.QRCode(box_size=8, border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(ticket, optimize=0)
    buf = io.BytesIO()
    qr.make_image(fill_color="#171422", back_color="#ffffff").save(buf, format="PNG")
    pix = QPixmap.fromImage(QImage.fromData(buf.getvalue()))
    return pix.scaledToWidth(256, Qt.FastTransformation)


class MobilePanel(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.setWindowTitle("拾光 · 手机连接")
        self.setFixedWidth(456)
        self.ui = studio
        self.pending = queue.SimpleQueue()
        self.link = None
        self.timer = QTimer(self, interval=450)
        self.timer.timeout.connect(self.poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23, 19, 23, 20)
        layout.setSpacing(11)
        header, row = box(False)
        row.addWidget(label("用这台电脑修手机照片", "large"))
        row.addStretch()
        self.live = label("未开启", "pill")
        row.addWidget(self.live)
        layout.addWidget(header)
        layout.addWidget(
            option_label("同一 Wi-Fi 选无线网卡。外出时，两台设备先接入同一个 Tailscale 私网，再选异地连接。")
        )
        self.address = Choice()
        self.address.setMinimumHeight(35)
        layout.addWidget(self.address)
        self.duration = Choice(["开放 8 小时", "开放 1 小时", "开放 24 小时"])
        layout.addWidget(self.duration)
        self.code = QLabel()
        self.code.setAlignment(Qt.AlignCenter)
        self.code.setFixedHeight(265)
        self.code.setVisible(False)
        layout.addWidget(self.code)
        self.instructions = option_label(
            "开启后，用手机拾光里的「连接电脑」扫码。二维码相当于临时密码，请勿分享。仅接收主动提交的单张照片，不写入图库。"
        )
        layout.addWidget(self.instructions)
        self.status = option_label("当前关闭 · 退出拾光会自动断开")
        layout.addWidget(self.status)
        bottom, b = box(False, "", (0, 4, 0, 0), 8)
        self.switch = button("开启连接", "monitor-up", style="primary", on=self.toggle)
        self.copy = button("复制配对信息", style="secondary", on=self.copy_ticket)
        self.copy.setVisible(False)
        b.addWidget(self.switch, 1)
        b.addWidget(self.copy)
        b.addWidget(button("收起", style="flat", on=self.hide))
        layout.addWidget(bottom)
        self.refresh()

    def refresh(self):
        if not self.link:
            self.ips, names = endpoints()
            self.address.clear()
            for ip in self.ips:
                self.address.addItem(names[ip][1])
            if not self.ips:
                self.address.addItem("未找到可用的 Wi-Fi、有线或私网地址")
            self.switch.setEnabled(bool(self.ips))
        self.adjustSize()

    def copy_ticket(self):
        if not self.link or self.link.closed():
            return
        QApplication.clipboard().setText(self.link.ticket)
        self.status.setText("已复制一次会话的配对信息，请勿发给他人。断开后失效。")

    def poll(self):
        if not self.link:
            return
        if self.link.closed() and not self.link.working.is_set():
            self.stop()
            return
        remaining = max(0, int(self.link.expires - time.monotonic()))
        self.live.setText(f"已开启 · 剩余 {remaining // 3600}:{(remaining // 60) % 60:02d}")
        while not self.pending.empty():
            self.status.setText(self.pending.get_nowait() + "  ·  " + runtime.status())

    def stop(self):
        if self.link:
            self.link.close()
            if self.link.working.is_set():
                self.status.setText("已拒绝新任务 · 正在结束处理并丢弃结果")
                self.code.clear()
                self.copy.hide()
                return
            self.link = None
        self.timer.stop()
        self.status.setText("已关闭 · 原配对信息已失效")
        self.switch.setText("开启连接")
        self.address.setEnabled(True)
        self.duration.setEnabled(True)
        self.code.clear()
        self.code.hide()
        self.copy.hide()
        self.live.setText("未开启")
        self.ui.mobile_btn.setText(" 手机连接")
        self.refresh()
        QTimer.singleShot(0, self, self.adjustSize)

    def toggle(self):
        if self.link:
            return self.stop()
        if not self.ips:
            return self.refresh()
        from phone_link import PhoneLink

        host = self.ips[self.address.currentIndex()]
        self.pending = queue.SimpleQueue()
        try:
            link = PhoneLink(
                host,
                self.pending.put,
                self.ui.taste.snapshot(),
                hours=(8, 1, 24)[self.duration.currentIndex()],
            )
            self.link = link
            self.code.setPixmap(make_qr(link.ticket))
        except Exception as exc:
            self.stop()
            self.status.setText("无法开启连接 · " + str(exc)[:80])
            return
        self.copy.show()
        self.code.show()
        self.switch.setText("断开并关闭")
        self.address.setEnabled(False)
        self.duration.setEnabled(False)
        self.ui.mobile_btn.setText(" 手机已开启")
        self.status.setText("等待扫码 · " + host + " 端口 " + str(link.port))
        self.timer.start()
        self.poll()
        self.adjustSize()

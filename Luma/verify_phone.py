"""Development integration check. Only ever binds loopback and uses built-in pictures."""

import http.client
import io
import ssl
from pathlib import Path
import tempfile
from PIL import Image
from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import QMainWindow
import traceback


def run(app, root):
    from mobile_panel import MobilePanel
    from integration import Taste
    from theme import button, ASSETS
    from accelerator import runtime
    from engine import close
    from phone_link import PhoneLink
    from unittest.mock import patch

    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)

    def report(*s):
        with (root / "checks.txt").open("a", encoding="utf8") as f:
            print(*s, file=f)

    with tempfile.TemporaryDirectory() as tmp:
        parent = QMainWindow()
        parent.setAttribute(Qt.WA_DontShowOnScreen)
        parent.mobile_btn = button("手机连接")
        parent.taste = Taste(QSettings(str(Path(tmp) / "p.ini"), QSettings.IniFormat))
        with patch(
            "mobile_panel.endpoints", return_value=(["127.0.0.1"], {"127.0.0.1": (0, "测试 · 仅限本机")})
        ):
            panel = MobilePanel(parent)
            panel.setAttribute(Qt.WA_DontShowOnScreen)
            try:
                panel.show()
                app.processEvents()
                panel.grab().save(str(root / "connection.png"))
                panel.toggle()
                link = panel.link
                assert isinstance(link, PhoneLink) and not panel.code.pixmap().isNull(), panel.status.text()

                def request(mode=None, token=link.secret, photo=None):
                    import base64, hashlib, hmac

                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                    conn = http.client.HTTPSConnection("127.0.0.1", link.port, context=ctx, timeout=120)
                    conn.connect()
                    fp = (
                        base64.urlsafe_b64encode(
                            hashlib.sha256(conn.sock.getpeercert(binary_form=True)).digest()
                        )
                        .decode()
                        .rstrip("=")
                    )
                    assert hmac.compare_digest(link.pin, fp)
                    conn.request(
                        "POST" if mode else "GET",
                        "/v1/edit/" + mode if mode else "/v1/ready",
                        body=photo,
                        headers={"Authorization": "Bearer " + token, "Content-Type": "image/png"},
                    )
                    r = conn.getresponse()
                    body = r.read()
                    conn.close()
                    return r.status, body

                assert request(token="unpaired")[0] == 403
                assert request() == (200, b"LUMA4")
                assert request("missing", photo=b"broken")[0] == 404
                assert request("auto", photo=b"broken")[0] == 422
                report("pin, unauthorized, ready, unsupported / invalid inputs OK")
                for mode, name in (("auto", "lake"), ("portrait", "courtyard"), ("cut", "courtyard")):
                    status, result = request(mode, photo=(ASSETS / (name + ".png")).read_bytes())
                    assert status == 200, (mode, status, result[:42])
                    im = Image.open(io.BytesIO(result))
                    im.load()
                    assert im.size == (1536, 1024) and ("A" in im.mode) == (mode == "cut")
                    report(mode, im.size, im.mode, runtime.status())
                    (root / (mode + (".png" if mode == "cut" else ".jpg"))).write_bytes(result)
                panel.stop()
                assert link.closed() and not link.thread.is_alive()
                report("closed correctly")
                return 0
            except Exception:
                report(traceback.format_exc())
                return 1
            finally:
                if panel.link:
                    panel.stop()
                panel.close()
                close()

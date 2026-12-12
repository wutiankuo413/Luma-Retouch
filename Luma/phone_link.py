"""On-demand photo processing on a single, explicitly selected private address."""

from __future__ import annotations
import base64
import datetime as dt
import hmac
import io
import ipaddress
import os
import secrets
import socket
import ssl
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

MODES = {
    "auto": "自动推荐",
    "portrait": "精致人像",
    "natural": "轻柔保真",
    "lake": "晴空湖蓝",
    "warm": "金色日落",
    "mist": "山野胶片",
    "night": "城市夜景",
    "blur": "人像景深",
    "cut": "透明抠图",
    "detail": "AI 放大两倍",
}
NETWORKS = tuple(
    map(
        ipaddress.ip_network,
        ("100.64.0.0/10", "192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12", "127.0.0.0/8"),
    )
)
MAX_BYTES = 24 * 1024 * 1024
LIMIT = 16_000_000


def address_type(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return next((i for i, n in enumerate(NETWORKS) if addr in n), None)


def tls_identity(host):
    now = dt.datetime.now(dt.timezone.utc)
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=15))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]), critical=False
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private, hashes.SHA256())
    )
    key = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(prefix="LumaLink-") as tmp:
        path = Path(tmp) / "tls.pem"
        with path.open("xb") as f:
            f.write(key + cert.public_bytes(serialization.Encoding.PEM))
        context.load_cert_chain(str(path))
    digest = cert.fingerprint(hashes.SHA256())
    return context, base64.urlsafe_b64encode(digest).decode().rstrip("=")


class PictureIssue(Exception):
    pass


def render_photo(raw, mode, preferences):
    import numpy as np
    from PIL import Image, ImageOps, UnidentifiedImageError
    import engine
    from recipe import Recipe
    from pixels import fit
    from vision import PREVIEW, scan
    from automatic import assess
    from enhance import upscale

    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG"]) as im:
            w, h = im.size
            if min(w, h) < 32 or max(w, h) > 8192 or w * h > LIMIT:
                raise PictureIssue("size")
            im = ImageOps.exif_transpose(im)
            photo = np.array(im.convert("RGB"))
    except (OSError, ValueError, Image.DecompressionBombError, UnidentifiedImageError) as exc:
        raise PictureIssue("format") from exc
    small = fit(photo, PREVIEW)
    scene = scan(small)
    if mode in ("natural", "portrait", "blur", "cut") and not scene.faces and mode != "cut":
        raise PictureIssue("face")
    if mode == "detail":
        if w * h > 8_000_000:
            raise PictureIssue("detail_size")
        out = upscale(photo, 2, 0.66)
        alpha = None
    else:
        if mode == "cut":
            recipe = Recipe()
            recipe.background["matte"] = "复杂遮挡"
            recipe.backdrop["kind"] = "透明抠图"
            recipe.params["decontaminate"] = 40
        else:
            auto = assess(small, scene, preferences)
            recipe = auto.recipe("智能自然" if mode == "blur" else MODES[mode])
            if mode == "blur":
                recipe.background.update(matte="精细", style="奶油柔焦", strength=35, depth=62, flare=42)
        if any(x.startswith("人脸识别失败") for x in scene.notes):
            raise PictureIssue("model")
        try:
            out, alpha = engine._pipeline(
                photo, scene, recipe, alpha=mode == "cut", proxy=photo, full_quality=True
            )
        except ValueError as exc:
            if mode == "cut":
                raise PictureIssue("subject") from exc
            raise
    buf = io.BytesIO()
    if alpha is not None:
        output = Image.fromarray(out)
        output.putalpha(Image.fromarray(alpha))
        output.save(buf, format="PNG", compress_level=3)
        mime = "image/png"
    else:
        Image.fromarray(out).save(buf, format="JPEG", quality=96, subsampling=0)
        mime = "image/jpeg"
    if buf.tell() > 64 * 1024 * 1024:
        raise PictureIssue("output")
    return buf.getvalue(), mime, bool(scene.notes)


class LocalServer(HTTPServer):
    allow_reuse_address = False
    request_queue_size = 3

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socket.socket.bind(self.socket, self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address[:2]

    def verify_request(self, request, addr):
        return address_type(addr[0]) is not None and not self.link.closed()

    def finish_request(self, sock, addr):
        sock.settimeout(6)
        with self.link.context.wrap_socket(sock, server_side=True) as channel:
            channel.settimeout(12)
            super().finish_request(channel, addr)

    def handle_error(self, request, client_address):
        pass


class PhotoHandler(BaseHTTPRequestHandler):
    server_version = "Luma"
    sys_version = ""

    def log_message(self, *a):
        pass

    def reply(self, code, message=b"", mime="text/plain", warning=False):
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(message)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        if warning:
            self.send_header("X-Luma-Review", "1")
        self.end_headers()
        self.wfile.write(message)

    def send_error(self, code, *args):
        self.reply(code)

    def permitted(self):
        link = self.server.link
        return not link.closed() and hmac.compare_digest(
            self.headers.get("Authorization", "").encode("latin-1"), ("Bearer " + link.secret).encode("ascii")
        )

    def do_GET(self):
        if self.path != "/v1/ready" or not self.permitted():
            return self.reply(403)
        self.server.link.signal("已验证手机连接 · 等待修图")
        self.reply(200, b"LUMA4")

    def do_POST(self):
        link = self.server.link
        if not self.permitted():
            return self.reply(403)
        mode = self.path.removeprefix("/v1/edit/")
        if mode not in MODES or self.path != "/v1/edit/" + mode:
            return self.reply(404)
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            return self.reply(400)
        if self.headers.get("Content-Type") not in ("image/jpeg", "image/png"):
            return self.reply(415)
        try:
            length = int(self.headers["Content-Length"])
        except ValueError:
            return self.reply(400)
        if not 0 < length <= MAX_BYTES:
            return self.reply(413, b"size")
        self.connection.settimeout(65)
        raw = self.rfile.read(length)
        if len(raw) != length or link.closed():
            return self.reply(400)
        link.working.set()
        link.signal("正在处理 · " + MODES[mode])
        try:
            image, mime, notes = render_photo(raw, mode, link.preferences)
            if link.closed():
                return self.reply(403)
            self.reply(200, image, mime, notes)
            link.count += 1
            link.signal(
                "已回传 " + str(link.count) + " 张 · " + MODES[mode] + (" · 请复核效果" if notes else "")
            )
        except PictureIssue as err:
            link.signal("照片未处理 · 请查看手机提示")
            self.reply(422, str(err).encode("ascii"))
        except (ConnectionError, TimeoutError, ssl.SSLError):
            link.signal("连接中断 · 已丢弃本次结果")
        except Exception:
            link.signal("处理失败 · 请检查模型或内存")
            self.reply(500, b"engine")
        finally:
            link.working.clear()


class PhoneLink:
    def __init__(self, host, signal, preferences=None, hours=8, *, port=0):
        if address_type(host) is None:
            raise ValueError("只能选择本机的私网地址")
        self.stop_event = threading.Event()
        self.working = threading.Event()
        self.preferences = preferences or {}
        self.count = 0
        self.signal = signal
        self.host = host
        self.context, self.pin = tls_identity(host)
        self.secret = secrets.token_urlsafe(32)
        self.expires = time.monotonic() + 3600 * hours
        self.server = LocalServer((host, port), PhotoHandler)
        self.server.link = self
        self.server.timeout = 0.28
        self.port = self.server.server_port
        self.ticket = f"LUMA4:{host}:{self.port}:{self.pin}:{self.secret}"
        self.thread = threading.Thread(target=self.run, name="Luma mobile", daemon=True)
        self.thread.start()

    def closed(self):
        return self.stop_event.is_set() or time.monotonic() >= self.expires

    def run(self):
        try:
            while not self.closed():
                self.server.handle_request()
        finally:
            self.server.server_close()
            self.stop_event.set()

    def close(self):
        self.stop_event.set()
        self.thread.join(0.45)

"""Test using only the Android emulator's reserved alias for PC loopback.
The QR is sent to the disposable emulator. It contains a short-lived test secret."""
import sys
import time
from pathlib import Path
import subprocess
from unittest.mock import patch
import qrcode
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"Luma"))
from phone_link import PhoneLink,tls_identity
from accelerator import runtime
from engine import close
dir=Path("build/handset")
qr=dir/"QA-Luma.png"
end=dir/"finish-qa"
assert not end.exists()
desktop=tls_identity("10.0.2.2")
with patch("phone_link.tls_identity",return_value=desktop):
    server=PhoneLink("127.0.0.1",lambda s:print(s,runtime.status(),flush=True),hours=.5)
try:
    ticket=server.ticket.replace("127.0.0.1","10.0.2.2")
    qrcode.make(ticket).save(qr)
    adb=["adb","-s","emulator-5584"]
    subprocess.run(adb+["push",str(qr),"/sdcard/Download/QA-Luma.png"],check=True)
    subprocess.run(adb+["shell","am","broadcast","-a","android.intent.action.MEDIA_SCANNER_SCAN_FILE","-d","file:///sdcard/Download/QA-Luma.png"],check=True)
    qr.unlink(missing_ok=True)
    print("QA ready",flush=True)
    while not server.closed() and not end.exists():time.sleep(.6)
finally:
    server.close()
    close()

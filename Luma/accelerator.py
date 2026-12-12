"""Small, serial DirectML sessions for the portrait networks. No remote providers."""

from __future__ import annotations

import ctypes as ct
import os
import sys
import threading
import uuid
from functools import lru_cache
from pathlib import Path

import numpy as np

ASSETS = Path(__file__).resolve().parent / "assets"
MODELS = ASSETS / "models"


def available():
    """Return physical and commit headroom in MiB, for cache sizing only."""
    if sys.platform == "win32":

        class Memory(ct.Structure):
            _fields_ = [("length", ct.c_uint32), ("load", ct.c_uint32)] + [
                (k, ct.c_uint64)
                for k in ("physical", "free", "commit", "remaining", "virtual", "virtual_free", "extra")
            ]

        data = Memory()
        data.length = ct.sizeof(data)
        if ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(data)):
            return data.free // 1048576, data.remaining // 1048576
    return 65536, 65536


@lru_cache(maxsize=1)
def adapters():
    """DXGI adapter ordinals, as used by ORT's DML device_id option."""
    if sys.platform != "win32":
        return []

    class Desc(ct.Structure):
        _fields_ = [
            ("name", ct.c_wchar * 128),
            ("vendor", ct.c_uint32),
            ("device", ct.c_uint32),
            ("subsystem", ct.c_uint32),
            ("revision", ct.c_uint32),
            ("vram", ct.c_size_t),
            ("system", ct.c_size_t),
            ("shared", ct.c_size_t),
            ("luid", ct.c_int64),
            ("flags", ct.c_uint32),
        ]

    ptr = ct.c_void_p
    dll = ct.WinDLL("dxgi.dll")
    create = dll.CreateDXGIFactory1
    create.restype = ct.c_int32
    create.argtypes = (ptr, ct.POINTER(ptr))
    iid = uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le
    factory = ptr()
    if create(iid, ct.byref(factory)) < 0:
        return []

    def invoke(obj, slot, signature, *args):
        vtable = ct.cast(obj, ct.POINTER(ct.POINTER(ptr)))[0]
        method = ct.WINFUNCTYPE(ct.c_int32, ptr, *signature)(vtable[slot])
        return method(obj, *args)

    found = []
    try:
        for index in range(32):
            item = ptr()
            if invoke(factory, 12, (ct.c_uint, ct.POINTER(ptr)), index, ct.byref(item)) < 0:
                break
            try:
                desc = Desc()
                if invoke(item, 10, (ct.POINTER(Desc),), ct.byref(desc)) >= 0 and not desc.flags & 2:
                    if desc.vendor in (0x10DE, 0x1002, 0x8086, 0x5143):
                        found.append((index, desc.name, int(desc.vram / 1048576), desc.vendor))
            finally:
                invoke(item, 2, ())
    finally:
        invoke(factory, 2, ())
    return found


class Runtime:
    """A single queue bounds VRAM use and complies with DirectML session constraints."""

    def __init__(self):
        self.lock = threading.RLock()
        self.sessions = {}
        self.providers = {}
        self.errors = {}
        self.profile_dir = None
        self.mode = "auto"
        self.device = None
        self.configure(os.environ.get("LUMA_DEVICE", "auto"))

    def configure(self, mode):
        with self.lock:
            self.mode = mode
            self.sessions.clear()
            self.providers.clear()
            self.errors.clear()
            self.device = None
            if mode == "cpu":
                return
            try:
                devices = adapters()
                if mode == "auto":
                    self.device = max(devices, key=lambda d: (d[2], d[3] == 0x10DE), default=None)
                else:
                    self.device = next((d for d in devices if str(d[0]) == mode), None)
            except Exception as ex:
                self.errors["DXGI"] = str(ex)

    def status(self):
        gpu = [k for k, v in self.providers.copy().items() if v == "DmlExecutionProvider"]
        cpu = [k for k, v in self.providers.copy().items() if v == "CPUExecutionProvider"]
        if self.device is not None and (gpu or not cpu):
            label = self.device[1].replace("NVIDIA GeForce ", "").replace(" Laptop GPU", "")
            if not gpu:
                label += " · 就绪"
            elif cpu:
                label += " + CPU"
        else:
            label = "CPU"
        return label

    def session(self, name, use_gpu):
        import onnxruntime as ort

        if hasattr(ort, "disable_telemetry_events"):
            ort.disable_telemetry_events()
        # Limit cached workspaces on 4 GB laptop GPUs. Results in Scene remain
        # available after a session is evicted and models reload on demand.
        estimates = {
            "lama_fast": 670,
            "depth": 360,
            "scenery": 105,
            "vitmatte": 390,
            "parsing": 165,
            "skyseg": 290,
            "spot_fill": 235,
            "spot_map": 315,
            "portrait_blend": 380,
            "modnet": 174,
            "upscale": 159,
            "erase": 174,
            "look": 20,
        }
        budget = max(1050, min(3600, int(self.device[2] * 0.54))) if self.device else 2100
        physical, remaining = available()
        if physical < 2100 or remaining < 4096:
            budget = min(budget, 1430)
        if physical < 1000 or remaining < 2200:
            budget = min(budget, 880)
        while (
            self.sessions
            and sum(estimates.get(k, 180) for k in self.sessions) + estimates.get(name, 180) > budget
        ):
            self.sessions.pop(next(iter(self.sessions)))
        options = ort.SessionOptions()
        options.enable_mem_pattern = False
        options.enable_cpu_mem_arena = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.add_session_config_entry("session.inter_op.allow_spinning", "0")
        options.log_severity_level = 3
        if self.profile_dir:
            options.enable_profiling = True
            options.profile_file_prefix = str(self.profile_dir / name)
        providers = ["CPUExecutionProvider"]
        if use_gpu and self.device and "DmlExecutionProvider" in ort.get_available_providers():
            providers.insert(0, ("DmlExecutionProvider", {"device_id": self.device[0]}))
        session = ort.InferenceSession(
            str(MODELS / (name + ".onnx")), sess_options=options, providers=providers
        )
        session.disable_fallback()
        self.providers[name] = session.get_providers()[0]
        self.sessions[name] = session
        return session

    def run(self, name, *arrays):
        with self.lock:
            try:
                session = self.sessions.pop(name, None) or self.session(name, True)
                self.sessions[name] = session
                return self._predict(session, arrays)
            except Exception as exc:
                if self.device is None or self.providers.get(name) == "CPUExecutionProvider":
                    self.errors[name] = str(exc)
                    raise
                self.errors[name] = f"DirectML 回退到 CPU · {exc}"
                self.sessions.pop(name, None)
                return self._predict(self.session(name, False), arrays)

    @staticmethod
    def _predict(session, arrays):
        feed = {}
        for spec, data in zip(session.get_inputs(), arrays):
            dtype = {"tensor(float16)": np.float16, "tensor(uint8)": np.uint8}.get(spec.type, np.float32)
            feed[spec.name] = np.ascontiguousarray(data, dtype=dtype)
        result = session.run([session.get_outputs()[0].name], feed)[0].astype(np.float32, copy=False)
        if not np.isfinite(result).all():
            raise ValueError("模型返回非有限值")
        return result

    def close(self):
        with self.lock:
            self.sessions.clear()


runtime = Runtime()

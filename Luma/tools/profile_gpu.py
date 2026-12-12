"""Verify the actual execution provider of model nodes. Only uses synthetic tensors."""

import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from accelerator import adapters, runtime

print(adapters(), runtime.device, flush=True)
with tempfile.TemporaryDirectory(dir=".") as folder:
    runtime.profile_dir = Path(folder)
    rng = np.random.default_rng(26)
    for name, side in [("modnet", 640), ("portrait_blend", 512), ("spot_map", 768), ("spot_fill", 512)]:
        start = time.perf_counter()
        arrays = [rng.uniform(-1, 1, (1, 3, side, side)).astype(np.float32)]
        if name == "spot_fill":
            arrays.append(np.ones((1, 1, side, side), np.float32))
        out = runtime.run(name, *arrays)
        t = time.perf_counter()
        runtime.run(name, *arrays)
        second = time.perf_counter() - t
        path = Path(runtime.sessions[name].end_profiling())
        data = json.loads(path.read_text("utf8"))
        stats = Counter(row.get("args", {}).get("provider") for row in data if row["cat"] == "Node")
        print(name, stats, round(t - start, 3), round(second, 3), out.shape, out.min(), out.max(), flush=True)
        if runtime.errors:
            print(runtime.errors, flush=True)
runtime.close()

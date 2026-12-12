"""Convert fixed-shape LaMa constant Fourier bases and 2D dot products for DirectML."""

import sys
from collections import Counter
from pathlib import Path

import onnx
import onnxruntime as ort
from onnx import numpy_helper

origin, work, dst = map(Path, sys.argv[1:])
if not work.exists():
    opt = ort.SessionOptions()
    opt.optimized_model_filepath = str(work)
    opt.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    opt.intra_op_num_threads = 3
    ort.InferenceSession(str(origin), sess_options=opt, providers=["CPUExecutionProvider"])
m = onnx.load(work)
weights = {w.name: w for w in m.graph.initializer}
bypass = {}
filtered = []
for n in m.graph.node:
    for i, k in enumerate(n.input):
        if k in bypass:
            n.input[i] = bypass[k]
    if n.op_type == "Einsum" and n.attribute[0].s == b"ij,jk->ik":
        n.op_type = "MatMul"
        del n.attribute[:]
    if n.op_type == "Pad" and n.input[1] in weights and not numpy_helper.to_array(weights[n.input[1]]).any():
        bypass[n.output[0]] = n.input[0]
        continue
    filtered.append(n)
del m.graph.node[:]
m.graph.node.extend(filtered)
print(Counter(n.op_type for n in m.graph.node), flush=True)
onnx.checker.check_model(m)
onnx.save(m, dst)

"""FP16 convolution weights for the fixed 320 px sky model; output the primary mask only."""

import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, numpy_helper

src, dest = map(Path, sys.argv[1:])
model = onnx.load(src)
graph = model.graph
assert [i.dim_value for i in graph.input[0].type.tensor_type.shape.dim] == [1, 3, 320, 320]
del graph.output[1:]
for arg in list(graph.input) + list(graph.output):
    arg.type.tensor_type.elem_type = TensorProto.FLOAT16
for w in graph.initializer:
    if w.data_type == TensorProto.FLOAT:
        w.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(w).astype(np.float16), w.name))
onnx.checker.check_model(model)
onnx.save(model, dest)
print(dest, dest.stat().st_size)

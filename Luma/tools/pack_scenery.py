"""Export raw 64x64 class scores without the redundant 150-channel final upsampling."""

import sys
import onnx
from onnx import TensorProto, helper

m = onnx.load(sys.argv[1])
assert m.graph.node[-1].op_type == "Resize"
key = m.graph.node[-1].input[0]
needed = {key}
kept = []
for node in reversed(m.graph.node):
    if any(n in needed for n in node.output):
        kept.append(node)
        needed.update(node.input)
del m.graph.node[:]
m.graph.node.extend(reversed(kept))
del m.graph.output[:]
m.graph.output.append(helper.make_tensor_value_info(key, TensorProto.FLOAT, [1, 150, 64, 64]))
onnx.checker.check_model(m)
onnx.save(m, sys.argv[2])

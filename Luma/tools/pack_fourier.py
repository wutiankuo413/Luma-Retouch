"""Equivalent low-rank representation of the static LaMa Fourier branch for DirectML."""

import sys

import numpy as np
import onnx
from onnx import helper as oh
from onnx import numpy_helper as nh

model = onnx.load(sys.argv[1])
g = model.graph
constants = {w.name: w for w in g.initializer}
parents = {k: n for n in g.node for k in n.output}


def array(key):
    return nh.to_array(constants[key])


def make(name, values):
    if name not in constants:
        v = nh.from_array(np.ascontiguousarray(values), name)
        constants[name] = v
        g.initializer.append(v)
    return name


nodes = []
for i, n in enumerate(g.node):
    if (
        n.op_type == "MatMul"
        and n.input[0] in constants
        and n.input[1] in parents
        and parents[n.input[1]].op_type == "Unsqueeze"
    ):
        basis = array(n.input[0])
        assert basis.shape == (64, 64)
        v = parents[n.input[1]]
        assert array(v.input[1]).item() in (4, -1)
        W = make(n.input[0] + "_T", basis.T)
        nodes.append(oh.make_node("MatMul", [v.input[0], W], [n.output[0] + ".4d"], name="Product." + str(i)))
        nodes.append(
            oh.make_node("Unsqueeze", [n.output[0] + ".4d", v.input[1]], list(n.output), name=n.name)
        )
    elif n.op_type == "Slice" and array(n.input[4]).item() == -1:
        assert (
            array(n.input[3]).item() == 3
            and array(n.input[1]).item() == -1
            and array(n.input[2]).item() < -30
        )
        reverse = make("reverse.31", np.arange(30, -1, -1, dtype=np.int32))
        nodes.append(oh.make_node("Gather", [n.input[0], reverse], list(n.output), axis=3, name=n.name))
    else:
        nodes.append(n)
used = {i.name for i in g.output}
final = []
for n in reversed(nodes):
    if any(o in used for o in n.output):
        used.update(n.input)
        final.append(n)
del g.node[:]
g.node.extend(reversed(final))
weights = [w for w in g.initializer if w.name in used]
del g.initializer[:]
g.initializer.extend(weights)
del g.value_info[:]
onnx.checker.check_model(model)
onnx.save(model, sys.argv[2])

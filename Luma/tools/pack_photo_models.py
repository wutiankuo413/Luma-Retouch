"""Offline import of local ONNX assets, bounded batch and input sizes for DirectML."""

import sys
from pathlib import Path

import onnx

specs = {
    "parsing": ([(1, 3, 512, 512)], (1, 19, 512, 512)),
    "vitmatte": ([(1, 4, 512, 512)], (1, 1, 512, 512)),
    "lama": ([(1, 3, 512, 512), (1, 1, 512, 512)], (1, 3, 512, 512)),
    "depth": ([(1, 3, 518, 518)], (1, 518, 518)),
}


def freeze(node, shape):
    dims = node.type.tensor_type.shape.dim
    if len(dims) != len(shape):
        raise ValueError(node)
    for d, n in zip(dims, shape):
        if d.dim_value not in (0, n):
            raise ValueError((node.name, d.dim_value, n))
        d.dim_value = n


def pack(name, src, dst):
    path = src / (name + ".onnx")
    m = onnx.load(path)
    ins, out = specs[name]
    graph = m.graph
    if len(ins) != len(graph.input):
        raise ValueError(name)
    for spec, dims in zip(graph.input, ins):
        freeze(spec, dims)
    del graph.output[1:]
    freeze(graph.output[0], out)
    onnx.checker.check_model(m)
    onnx.save(m, dst / path.name)
    print(name, graph.input[0].type.tensor_type.elem_type, path.stat().st_size, flush=True)


if __name__ == "__main__":
    src, dst = map(Path, sys.argv[1:3])
    for k in sys.argv[3:] or list(specs):
        pack(k, src, dst)

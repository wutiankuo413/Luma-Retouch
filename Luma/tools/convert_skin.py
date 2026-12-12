"""Offline build helper only. Takes the ModelScope wheel directory (unpacked)
and the two official cv_unet_skin_retouching_torch weights. No runtime downloads.
"""

import argparse
import hashlib
import sys
import types
from pathlib import Path

import numpy as np
import onnx
import torch


def parameters(source, name, expected):
    path = source / name
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected upstream file: {name}")
    return torch.load(path, map_location="cpu", weights_only=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("weights", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fp32", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(4)
    # Import just the layer definitions without starting a provider's online pipeline.
    for name in ("modelscope", "modelscope.models", "modelscope.models.cv"):
        mod = types.ModuleType(name)
        mod.__path__ = [str(args.wheel.resolve().joinpath(*name.split(".")))]
        sys.modules[name] = mod
    from modelscope.models.cv.skin_retouching.detection_model.detection_unet_in import (
        DetectionUNet,
    )
    from modelscope.models.cv.skin_retouching.inpainting_model.inpainting_unet import (
        RetouchingNet,
    )
    from modelscope.models.cv.skin_retouching.unet_deploy import UNet

    smooth = parameters(
        args.weights, "pytorch_model.pt", "760d0c0b95c4e0a692165677fe2b82dbdf8fbbd4a3780ca966599c627b082993"
    )
    local = parameters(
        args.weights, "joint_20210926.pth", "c9e1388b19d9334c90db08308c86de208f535920ee381ae8a9cb63484a78351a"
    )
    dtype = torch.float32
    args.output.mkdir(parents=True, exist_ok=True)
    for name, model, state, size, channels in (
        ("portrait_blend", UNet(3, 3, init_weights=False), smooth["generator"], 512, (3,)),
        ("spot_map", DetectionUNet(3, 1, init_weights=False), local["detection_net"], 768, (3,)),
        ("spot_fill", RetouchingNet(4, 3, init_weights=False), local["inpainting_net"], 512, (3, 1)),
    ):
        model.load_state_dict(state)
        model.eval()
        model.to(dtype=dtype)
        path = args.output / (name + ".onnx")
        test = tuple(torch.zeros((1, c, size, size), dtype=dtype) for c in channels)
        with torch.no_grad():
            torch.onnx.export(
                model,
                test,
                str(path),
                opset_version=17,
                dynamo=False,
                input_names=["rgb", "valid"][: len(channels)],
                output_names=["output"],
            )
        if not args.fp32:
            net = onnx.load(path)
            for spec in list(net.graph.input) + list(net.graph.output):
                spec.type.tensor_type.elem_type = onnx.TensorProto.FLOAT16
            for weight in net.graph.initializer:
                if weight.data_type == onnx.TensorProto.FLOAT:
                    a = onnx.numpy_helper.to_array(weight).astype(np.float16)
                    weight.CopyFrom(onnx.numpy_helper.from_array(a, weight.name))
            onnx.save(net, path)
        onnx.checker.check_model(str(path))
        print(path.name, path.stat().st_size, flush=True)


if __name__ == "__main__":
    main()

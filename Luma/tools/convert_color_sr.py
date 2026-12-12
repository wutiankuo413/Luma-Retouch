"""Convert the original sRGB adaptive LUT and compact SR checkpoints into local-only assets.
See THIRD_PARTY.md for attribution. Requires PyTorch/ONNX, not used at runtime.
"""

import sys
from pathlib import Path

import numpy as np
import onnx
import torch
from torch import nn


class ColorClassifier(nn.Module):
    def __init__(self):
        super().__init__()
        layers = [nn.Identity()]
        ch = 3
        for i, k in enumerate((16, 32, 64, 128, 128)):
            layers.extend([nn.Conv2d(ch, k, 3, stride=2, padding=1), nn.LeakyReLU(0.2)])
            if i < 4:
                layers.append(nn.InstanceNorm2d(k, affine=True))
            ch = k
        layers.extend([nn.Identity(), nn.Conv2d(128, 3, 8)])
        self.model = nn.Sequential(*layers)

    def forward(self, x):
        return self.model(x)


class CompactSR(nn.Module):
    def __init__(self):
        super().__init__()
        sequence = []
        for layer in range(33):
            sequence.extend([nn.Conv2d(3 if not layer else 64, 64, 3, padding=1), nn.PReLU(64)])
        sequence.extend([nn.Conv2d(64, 48, 3, padding=1)])
        self.body = nn.Sequential(*sequence)

    def forward(self, x):
        high = nn.functional.pixel_shuffle(self.body(x), 4)
        return high + nn.functional.interpolate(x, scale_factor=4.0, mode="nearest")


def read(name):
    return torch.load(src / name, map_location="cpu", weights_only=True)


def export(model, size, out):
    x = torch.zeros(1, 3, size, size)
    with torch.no_grad():
        torch.onnx.export(
            model.eval(),
            x,
            str(out),
            opset_version=17,
            dynamo=False,
            input_names=["rgb"],
            output_names=["result"],
        )
    onnx.checker.check_model(str(out))


if __name__ == "__main__":
    src, dst = map(Path, sys.argv[1:])
    torch.set_num_threads(4)
    color = ColorClassifier()
    color.load_state_dict(read("classifier.pth"))
    export(color, 256, dst / "look.onnx")
    tables = read("LUTs.pth")
    a = np.stack([tables[str(i)]["LUT"].numpy().transpose(1, 2, 3, 0) for i in range(3)])
    np.save(dst / "looks.npy", a.astype(np.float32), allow_pickle=False)
    strong = read("sr.pth")["params"]
    weak = read("sr-weak.pth")["params"]
    sr = CompactSR()
    sr.load_state_dict({k: 0.6 * strong[k] + 0.4 * weak[k] for k in strong})
    export(sr, 192, dst / "upscale.onnx")
    print("converted both networks")

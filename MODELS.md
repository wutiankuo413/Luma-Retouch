# 模型与离线资源

源码、第三方模型和运行时分别管理。本文对应拾光 4.0.3。若已拥有可信的拾光便携版或 APK，可离线补齐运行资源。请保留各上游许可，并在自行分发前核对使用范围。下列命令在仓库根目录运行，建议使用 Python 3.12。

## 使用已有的拾光安装文件

解压 Windows 便携包，将含有 `_internal` 的目录传入脚本。示例中把便携版放在仓库旁边。

```powershell
python prepare_assets.py --from-desktop "../Luma4.0.3"
python prepare_assets.py --check
```

这会从 `_internal/assets` 补齐 Windows 模型、ICC 和离线样片页，从 `_internal/prism/vendor` 补齐两个编辑器的运行时，同时把风景模型复制到安卓端。若只开发 Windows，使用 `--target desktop`。只开发 Android 可直接读取本人已有的拾光 APK，无需安装或解压。

```powershell
python prepare_assets.py --from-apk "../拾光-Android-4.0.3.apk" --target android
python prepare_assets.py --check --target android
```

脚本按清单逐个读取，已有文件不覆盖，不联网，不执行安装包，不读取密钥和用户项目。检查只确认文件存在且非空，不能验证模型版本和内容。若文件损坏，请将旧文件另行备份、移出对应位置，重新运行。只有 APK 时无法补齐桌面原生算法所需的全部模型。

## 从上游准备 Windows 资源

人脸关键点 [face_landmarker.task](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task) 放到 `Luma/assets/`。其余模型放到 `Luma/assets/models/`。不同精度的同名 ONNX 文件不一定兼容，替换后请验证实际预览和导出。

| 目标文件 | 上游与处理方式 |
| --- | --- |
| `yunet.onnx` | [OpenCV Zoo YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) 的 `face_detection_yunet_2023mar.onnx` |
| `pose.task`、`selfie.tflite`、`magic_touch.tflite` | [Pose Landmarker Lite](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task)、[SelfieMulticlass](https://developers.google.com/edge/mediapipe/solutions/vision/image_segmenter)、[MagicTouch](https://developers.google.com/edge/mediapipe/solutions/vision/interactive_segmenter) |
| `modnet.onnx`、`erase.onnx` | [Xenova MODNet](https://huggingface.co/Xenova/modnet) 的 `onnx/model.onnx` 和 [MI-GAN](https://huggingface.co/andraniksargsyan/migan) 的 `migan.onnx` |
| `portrait_blend.onnx`、`spot_map.onnx`、`spot_fill.onnx` | [ModelScope 皮肤精修](https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch/summary) 的 `pytorch_model.pt`、`joint_20210926.pth`，配合解压后的 ModelScope wheel |
| `look.onnx`、`looks.npy`、`upscale.onnx` | [Image-Adaptive 3D LUT](https://github.com/HuiZeng/Image-Adaptive-3DLUT) 的 sRGB 版 `classifier.pth`、`LUTs.pth` 和 [Real-ESRGAN v0.2.5.0](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) 的通用、弱降噪模型，分别命名为 `sr.pth`、`sr-weak.pth` |
| `skyseg.onnx`、`scenery.onnx` | [SkySeg](https://huggingface.co/JianyuanWang/skyseg) 320 像素输入与 [PP-MobileSeg Base ADE20K](https://huggingface.co/srom5/pp-mobileseg-base-ade20k-onnx) 512 像素输入。后者保留 64 × 64 的 150 类输出 |
| `parsing.onnx`、`vitmatte.onnx`、`depth.onnx` | [BiSeNet ResNet-18](https://huggingface.co/PayamFard123/dermaintel-face-parsing)、[ViTMatte Small](https://huggingface.co/Xenova/vitmatte-small-distinctions-646)、[Depth Anything V2 Small FP16](https://huggingface.co/onnx-community/depth-anything-v2-small) |
| `lama_fast.onnx` | [Carve LaMa](https://huggingface.co/Carve/LaMa-ONNX) 的 `lama_fp32.onnx`，需要固定尺寸并转换傅里叶分支 |

若仓库带有 `Luma/tools` 中的转换工具，可在独立开发环境安装 NumPy、ONNX、ONNX Runtime、PyTorch 后使用。先建好输入、输出和临时目录，将上表对应文件放入 `input`，确保使用可信权重。以下是转换示例，脚本会校验部分权重和图结构，使用不同上游版本时可能需要适配。

```powershell
$dst = "Luma/assets/models"
New-Item -ItemType Directory -Force -Path $dst,work
python Luma/tools/convert_skin.py input/modelscope-wheel input $dst
python Luma/tools/convert_color_sr.py input $dst
python Luma/tools/pack_sky.py input/skyseg.onnx "$dst/skyseg.onnx"
python Luma/tools/pack_scenery.py input/scenery.onnx "$dst/scenery.onnx"
Copy-Item -LiteralPath "$dst/scenery.onnx" -Destination LumaMobile/web/scenery.onnx
python Luma/tools/pack_photo_models.py input $dst parsing vitmatte depth
Copy-Item -LiteralPath input/lama_fp32.onnx -Destination input/lama.onnx
python Luma/tools/pack_photo_models.py input work lama
python Luma/tools/optimize_lama.py work/lama.onnx work/fold.onnx work/optimized.onnx
python Luma/tools/pack_fourier.py work/optimized.onnx "$dst/lama_fast.onnx"
```

`work/fold.onnx` 已存在时转换器会复用，换权重请使用新目录。ICC 目录为 `Luma/assets/profiles/`，需要 `srgb.icc`、`adobergb.icc`、`displayp3.icc`、`prophoto.icc`、`rec2020.icc`。样片页为 `Luma/assets/comparison.html`。具体来源见 [组件说明](Luma/THIRD_PARTY.md)。没有已转换的资源时，上游手工转换未必能逐字节复现已发布文件。

## 安卓与内置棱光

`Luma/prism/vendor/` 和 `LumaMobile/web/vendor/` 使用同一组文件，具体清单见 [prepare_assets.py](prepare_assets.py) 中的 VENDOR。

- `vision/` 取自 [MediaPipe Tasks Vision 0.10.21](https://www.npmjs.com/package/@mediapipe/tasks-vision/v/0.10.21)，将 vision_bundle.mjs 保存为 bundle.js，保留含 SIMD 和不含 SIMD 的两对 `vision_wasm*_internal.js` 与 `.wasm` 文件。人脸、姿态和 [Selfie Segmenter](https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite) 分别保存为 `face.task`、`pose.task`、`person.tflite`。此处使用单类人像分割，与桌面原生多类模型不同。mesh.js 由 [MediaPipe 标准人脸网格](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/face_geometry/data/canonical_face_model.obj) 的顶点和零基三角索引转换得到。
- `ort/` 使用 [ONNX Runtime Web 1.22.0](https://www.npmjs.com/package/onnxruntime-web/v/1.22.0)，加载文件名为 `ort.wasm.min.js`、`runtime.js`、`runtime.wasm`。
- `inpaint/migan.onnx` 与 `matting/modnet.onnx` 分别使用 MI-GAN 和 MODNet 量化版。四个子目录均保留各自的 `LICENSE.txt`。
- 安卓端还需要 `LumaMobile/web/scenery.onnx`，采用桌面端同一份已转换的风景模型。

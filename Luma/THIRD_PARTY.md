# 拾光 4.0.3 组件与模型来源

双端版使用 [cryptography](https://cryptography.io/) 生成临时证书，通过 [qrcode](https://github.com/lincolnloop/python-qrcode) 创建本次连接的配对码。依赖包许可在 licenses 对应目录。Tailscale 是可选的第三方私网工具，不随应用分发。

本版本为个人离线修图工作室。程序和预设独立实现，没有使用像素蛋糕安装包内的代码、预设、图片或模型。下列来源用于说明随应用提供的模型、运行库、图标和示例。模型许可及数据集适用范围以各自上游说明为准。请在对外分发或商用前自行核对用途与许可。

## 人像调整参考

- 主界面的皮肤处理参考 [ModelScope 的公开推理流程](https://github.com/modelscope/modelscope/blob/master/modelscope/pipelines/cv/skin_retouching_pipeline.py)。先估计瑕疵与局部修补，再预测明暗图。仅对受影响的区域融合，保留细节。
- 轮廓调整参考 [公开面部定位与形变专利](https://patents.google.com/patent/CN110837332A/zh) 中的部位定位概念，以已有面部网格、独立位移场和内部约束实现。没有使用商业软件的代码或模型。
- 功能参考 [像素蛋糕瑕疵修饰说明](https://wiki.pixcakeai.com/guide/9403.html) 和 [皮肤调整说明](https://wiki.pixcakeai.com/guide/9404.html)。没有证据能将公开专利或上述开源模型等同于任何特定商用版本的实现。

## 本地推理

| 用途 | 上游及处理方式 |
|---|---|
| 人脸关键点 | [Google MediaPipe Face Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker)，使用 [float16 v1 模型](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task)。 |
| 补充小脸定位 | [OpenCV Zoo · YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) 的 face_detection_yunet_2023mar.onnx，许可见 assets/models/YuNet-LICENSE.txt。 |
| 皮肤精修 | [阿里 ModelScope · iic/cv_unet_skin_retouching_torch](https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch/summary)，皮肤光影、瑕疵检测与局部修复三个网络由官方 PyTorch 权重导出为半精度 ONNX。推理端独立实现蒙版保护、明暗与纹理融合。上游 [ModelScope](https://github.com/modelscope/modelscope) 模型卡标注 Apache License 2.0。相关论文为 Lei 等人的 [ABPN，CVPR 2022](https://openaccess.thecvf.com/content/CVPR2022/html/Lei_ABPN_Adaptive_Blend_Pyramid_Network_for_Real-Time_Local_Retouching_of_Ultra_CVPR_2022_paper.html)。 |
| 人像抠图 | [MODNet](https://github.com/ZHKKKe/MODNet)，使用 [Xenova/modnet ONNX](https://huggingface.co/Xenova/modnet) 的 model.onnx。 |
| 语义分区与姿态 | [MediaPipe SelfieMulticlass](https://developers.google.com/edge/mediapipe/solutions/vision/image_segmenter) 及 [Pose Landmarker Lite](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker)。 |
| 交互点选 | Google [MediaPipe Interactive Segmenter](https://developers.google.com/edge/mediapipe/solutions/vision/interactive_segmenter)，MagicTouch TFLite 版本。 |
| 选区与笔刷消除 | [Picsart AI Research · MI-GAN](https://github.com/Picsart-AI-Research/MI-GAN)，使用作者提供的 [migan.onnx](https://huggingface.co/andraniksargsyan/migan)，许可见 assets/models/MI-GAN-LICENSE.txt。 |
| 自适应颜色 | [Hui Zeng 等 · Image-Adaptive 3D LUT](https://github.com/HuiZeng/Image-Adaptive-3DLUT)，公开的 sRGB 配对版分类器与三组 33 阶查找表，转为 ONNX 和 NPY，附 assets/models/lut-LICENSE.txt。 |
| 超分辨率 | [Xintao Wang 等 · Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) 的 [v0.2.5.0](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) 通用与弱降噪版 SRVGGNetCompact，参数按 0.6 和 0.4 融合，转为固定输入 ONNX，按重叠分块导出。许可见 assets/models/sr-LICENSE.txt。 |
| 天空分割 | [xiongzhu666 · Sky Segmentation](https://github.com/xiongzhu666/Sky-Segmentation-and-Post-processing) 的 [ONNX 版本](https://huggingface.co/JianyuanWang/skyseg)，卷积权重转换到半精度，仅保留主输出。许可见 assets/models/Sky-LICENSE.txt。 |

| 大范围消除 | [LaMa](https://github.com/advimman/lama)，[Carve / LaMa-ONNX](https://huggingface.co/Carve/LaMa-ONNX) 的 lama_fp32.onnx。通过固定输入、折叠常量，以及对等变换傅里叶矩阵分支适配 DirectML。详见 assets/models/lama-license.txt。 |
| 细致抠图 | [ViTMatte](https://github.com/hustvl/ViTMatte)，采用 [Xenova 导出的 Distinctions-646 small 模型](https://huggingface.co/Xenova/vitmatte-small-distinctions-646)。固定 512 像素输入，按重叠窗口处理边界。见 vitmatte-license.txt。 |
| 单图相对深度 | [Depth Anything V2 Small](https://github.com/DepthAnything/Depth-Anything-V2)，使用 [ONNX Community 的 FP16 版本](https://huggingface.co/onnx-community/depth-anything-v2-small)，固定 518 像素输入。见 depth-license.txt。 |
| 眼镜与遮挡物 | [yakhyo / face-parsing](https://github.com/yakhyo/face-parsing) 的 [BiSeNet ResNet-18 ONNX 权重](https://huggingface.co/PayamFard123/dermaintel-face-parsing)，仅保留主要输出。见 face-license.txt。 |

## 软件和素材

- [Microsoft ONNX Runtime](https://onnxruntime.ai/) 和 [DirectML](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html) 提供 Windows 显卡推理。仅使用本地 DirectML 与 CPU 后端。
- 桌面界面使用 [Qt for Python](https://www.qt.io/qt-for-python) 的 PySide6 Essentials 和 Shiboken6 6.9.3。动态库随程序提供。可查看 [Qt for Python 源码](https://code.qt.io/cgit/pyside/pyside-setup.git/) 与 [Qt 6.9.3 源码](https://download.qt.io/archive/qt/6.9/6.9.3/)。
- 图像处理与编码使用 [OpenCV](https://opencv.org/)、[NumPy](https://numpy.org/)、[Pillow](https://python-pillow.org/)、[pillow-heif](https://github.com/bigcat88/pillow_heif)、[tifffile](https://github.com/cgohlke/tifffile)、[rawpy](https://github.com/letmaik/rawpy) 和 [LibRaw](https://www.libraw.org/)。
- Python 3.12 与 PyInstaller 用于便携版打包。依赖包内的许可文件位于 `_internal/licenses` 和对应组件的目录中。
- 界面图标来自 [Lucide](https://lucide.dev/) 0.468.0，部分颜色和描边已调整。许可见 `assets/Lucide-LICENSE.txt`。品牌图形为本项目绘制。
- [imagecodecs](https://github.com/cgohlke/imagecodecs) 与 [Little CMS](https://www.littlecms.com/) 执行 ICC 转换。assets/profiles 内含由 Qt QColorSpace 标准色彩空间生成的配置。ProPhoto RGB 工作编码参考 [ICC ROMM RGB 注册信息](https://registry.color.org/rgb-registry/rommrgb)。程序不捆绑测试用的第三方显示器或印刷设备配置。

拾光扩展组件

- 风景分区采用 [PP-MobileSeg Base ADE20K 的 ONNX 导出](https://huggingface.co/srom5/pp-mobileseg-base-ade20k-onnx)。上游标记 Apache-2.0，源项目为 [PaddleSeg](https://github.com/PaddlePaddle/PaddleSeg)。本地转换删去输出端大尺寸插值，保留低分辨率类别分数，掩膜由拾光单独细化。转换脚本为 tools/pack_scenery.py。
- 棱光来自用户本机 PrismLab 0.8 工程的副本，增加离线地址处理、文件传递和配方转换。详见 _internal/prism/PRISM_CREDITS.md 和对应 vendor 许可文件。桌面端同时使用 PySide6 Addons 6.9.3、Qt WebChannel 与 Qt WebEngine。相关源码和说明见 [Qt WebEngine](https://doc.qt.io/qt-6/qtwebengine-index.html)。
- 内置人物样片 portrait.png、courtyard.png 、湖景 lake.png 和晴空图 clouds.png 由 OpenAI 图像生成工具生成。样片室的结果由拾光 4.0 使用 courtyard.png 和 lake.png 处理。测试时使用的公开样片没有打包进程序。


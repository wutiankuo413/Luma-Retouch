# 棱光人像版 · 第三方组件与素材来源

## 识别组件

- [Google MediaPipe Tasks Vision 0.10.21](https://www.npmjs.com/package/@mediapipe/tasks-vision/v/0.10.21) 的 JavaScript 模块与 WebAssembly 运行文件随程序提供。原文件 vision_bundle.mjs 以 bundle.js 文件名存放，便于原生宿主指定模块类型。SDK 的 [Apache 2.0 许可证](https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE) 随附在 web/vendor/vision/LICENSE.txt。
- Google 发布的本地模型分别为 [Face Landmarker float16 v1](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task)、[Pose Landmarker Lite float16 v1](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task) 和 [Selfie Segmenter float16 v1](https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite)。程序内文件名为 face.task、pose.task、person.tflite，均在本机加载。
- [人脸识别技术说明](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker)、[人体姿势说明](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker)、[图像分割说明](https://ai.google.dev/edge/mediapipe/solutions/vision/image_segmenter)提供模型的输入输出信息。应用只用位置点和区域蒙版处理照片，没有建立人脸身份数据库。
- 编辑器页面只允许从应用自身加载代码和模型，当前安卓版本仅为原生的可选电脑配对使用网络权限，网页资源仅从应用内读取。关于组件自身的通用隐私说明，请见 [MediaPipe 项目页](https://github.com/google-ai-edge/mediapipe#privacy-notice)。如要公开分发，请另行核对模型、运行时、签名和上架条款。

## 宿主

桌面版本采用 Qt WebEngine 和 Qt WebChannel。安卓使用系统 WebView。

## 视觉素材

示例近景 portrait.png 和示例全身照 full.png 为本项目通过 OpenAI 图像生成工具生成的虚构成人照片。湖畔插画 shore.svg 与工具图标为项目内自绘矢量。照片编辑器的交互参考用户提供的应用资源和公开操作示例，未嵌入原应用二进制文件、着色器、脚本、模型、商标或图片素材。

## 0.4 智能修图

- 运行时使用 [Microsoft ONNX Runtime Web 1.22.0](https://www.npmjs.com/package/onnxruntime-web/v/1.22.0)。选择单线程 CPU / WebAssembly 路径，文件位于 web/vendor/ort，附 MIT 许可。本机加载器仅引用同一应用内的文件。
- 人像透明度来自 [Xenova 转换的 MODNet 量化模型](https://huggingface.co/Xenova/modnet)，随附 web/vendor/matting/LICENSE.txt。
- 智能消除采用 [MI-GAN](https://github.com/Picsart-AI-Research/MI-GAN) 的离线 ONNX 权重及本项目的纹理重建逻辑，随附 web/vendor/inpaint/LICENSE.txt。
- 旅行箱 case.png 与近景人像、全身照一样为本项目专门生成的示例图，放入安装包的是未消除的照片，处理结果由本地模型和编辑器实时计算。


## 0.6 人像

web/vendor/vision/mesh.js 由 [MediaPipe canonical_face_model.obj](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/face_geometry/data/canonical_face_model.obj) 的顶点和三角形数据转换而成，保留五位小数并改为从零计数。原项目许可证见 web/vendor/vision/LICENSE.txt。side.png 为本项目通过 OpenAI 图像生成工具生成的虚构成人侧脸样片。

## 0.8 导出与加速

按 [PNG 规范](https://www.w3.org/TR/png-3/) 和 [ZIP 格式说明](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT) 实现分区写出和批量打包。拍摄参数依据 [EXIF 标签表](https://exiftool.org/TagNames/EXIF.html) 采用允许列表重新封装。本机使用 WebGL 2、Canvas、IndexedDB 和系统文件选择器，不需要另行提供 AI 服务密钥。

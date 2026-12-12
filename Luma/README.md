# 拾光 4.0.3 · Windows 人像与风景工作室

本版在默认关闭手机连接的基础上加入离线光比修复。light_recovery.py 与 LumaMobile/web/light.js 分别实现桌面和安卓端处理。可用 tests/exposure402.py 验证修复曲线、原始黑白端点、预警、项目保存及 16 位导出。

这是独立实现的本地照片编辑器。便携版双击 `dist/Luma4.0.3/Luma.exe`。请保留同目录下的 `_internal`，无需额外安装驱动工具包、Python 或推理服务。[使用说明](使用说明.md)介绍了智修、图库和导出。[组件来源](THIRD_PARTY.md)列出模型及依赖的出处。

请先参阅[模型与资源](../MODELS.md)准备本地文件。

## 从源码启动

从本目录的上一级目录，在 PowerShell 中运行以下命令。已准备好环境的电脑只需要最后一行。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\Luma\requirements.txt
.\.venv\Scripts\python.exe .\Luma\app.py
```

重新打包前请关闭运行中的 **拾光 4.0**，并将个人照片和项目保存在生成目录以外。打包脚本会重建 `dist/Luma4.0.3`。

```powershell
& .\Luma\build.ps1
```

## 模块边界

- `app.py`、`sidebar.py`、`inspector.py`、`canvas.py`、`library.py` 与 `dialogs.py` 负责 Qt 工作台。
- `workspace.py` 处理项目和历史记录，`recipe.py` 定义参数、画笔、每张人脸的覆盖值及序列化。`commands.py` 把内置中文词汇转成可逆参数操作。
- `automatic.py` 评估明暗、偏色、脸部状态与拍摄质量。`vision.py` 供给面部、姿态和区域蒙版。`accelerator.py` 集中管理 DirectML 和 CPU 推理，不会从网络拉取权重。
- `engine.py` 是不依赖 Qt 的处理入口。`portrait.py`、`effects.py`、`colors.py`、`geometry.py`、`skies.py`、`enhance.py` 分别处理人像、分区、调色、几何、天空、内容自适应颜色与放大。
- `batch.py` 管理批量选片、同步和导出。显卡推理串行，导出逐张执行，发送给后台任务的参数使用独立快照。
- `photoio.py` 处理照片读取、ICC、RAW 解码、水印、证件排版及重名保护。

## 模型与升级

`assets/models` 内已包括运行所需的模型，`assets/face_landmarker.task` 是面部关键点模型。源码运行和重新打包不需要执行转换脚本。`tools` 下的转换工具只供更换模型时使用，另需开发环境中的 PyTorch 与 ONNX，不随便携版分发。

高级处理模块包括 `matting.py` 的人像解析、局部透明度估计和深度，`background.py` 的背景分区调色，`removal.py` 的大范围修补，以及 `icc.py` 和 `softproof.py` 的色彩管理和打样。工作区格式为版本 4，兼容读取 2 和 3。风景处理由 scenery.py 和 land_panel.py 负责，推荐与恢复由 automatic.py 和 integration.py 负责。prism_host.py 通过 Qt WebEngine 本地协议承载棱光 0.8，内嵌副本见 prism。样片室用 gallery.py 离线展示，无需启动 HTTP 服务。

重新生成样片时依次执行 tools/render_examples.py、tools/build_gallery.py 和 tools/project_examples.py，随后打包。仓库根目录中的 LumaMobile/tools_package.py 只在双端新发布时执行，默认会拒绝覆盖已有压缩包。

## 开发验证

- tests/revision4.py 验证透明通道与项目标志、保护、蒙版缓存、低力度消除和渐变等。运行 Luma.exe --check-local 测试输出目录 可使用内置原片检查两个工作区、样片室及恢复功能，使用独立临时配置。

- `tests/colour_precision.py` 检查色域外的原色、ICC 转换、16 位色阶保留及打样。
- `tests/enhanced_studio.py` 覆盖背景、智能消除、选区与打样界面。
- `tests/processing.py` 使用内置示例与临时文件检查处理、色深和导出。
- `tests/studio.py` 使用独立的临时设置和项目，覆盖 Qt 界面、批量操作、项目重开与导出。
- `tools/profile_gpu.py` 可用于排查核心模型的执行设备。使用生成的测试张量，不需要用户照片。

测试脚本请从项目根目录运行。测试用的输出放在 `build/v3` 和 `build/v4`，个人照片和成片请存到其他位置。

